"""Content readers, imported only in a disposable, resource-bounded process.

Uploaded text is data. No eval, SQL supplied by users, macros, or document
instructions are executed. Extension and declared MIME are never trusted.
"""

from __future__ import annotations

import bz2
import csv
import gzip
import io
import itertools
import json
import lzma
import math
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from datetime import date, datetime
from pathlib import Path

from .extractors import extract_workbench_bundle
from .inspection import decode_sample, reader
from .schemas import infer_schemas
from .topic_classification import classify_records

READER_VERSION = "4.0"
JSON_RECORD_KEYS = ("records", "rows", "data", "events", "items")


def safe_value(value, depth=0):
    if depth > 5:
        return "[depth limited]"
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, bytes):
        return {"bytes": len(value), "prefix_hex": value[:32].hex()}
    if isinstance(value, dict):
        return {str(k)[:256]: safe_value(v, depth + 1) for k, v in itertools.islice(value.items(), 512)}
    if isinstance(value, (list, tuple)):
        return [safe_value(v, depth + 1) for v in value[:200]]
    if isinstance(value, str):
        return value[:2048]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:2048]


def spread(items, budget):
    if len(items) <= budget:
        return items
    if budget == 1:
        return [items[len(items) // 2]]
    return [items[round(index * (len(items) - 1) / (budget - 1))] for index in range(budget)]


def windows(path, budget):
    size = path.stat().st_size
    if size <= budget:
        with path.open("rb") as stream:
            return [(0, stream.read(budget))]
    widths = [(budget + 1) // 2, budget // 4, budget - (budget + 1) // 2 - budget // 4]
    offsets = [0, max(0, size // 2 - widths[1] // 2), max(0, size - widths[2])]
    result = []
    with path.open("rb") as stream:
        for index, (offset, width) in enumerate(zip(offsets, widths)):
            if not width:
                continue
            # Align UTF-16/32 code units too; no significance for other encodings.
            offset = offset + (-offset) % 4 if index == 2 else offset - offset % 4
            stream.seek(offset)
            data = stream.read(width)
            if data:
                result.append((offset, data))
    return result


def whole_lines(text, leading_cut=False, trailing_cut=False):
    lines = text.splitlines(keepends=True)
    if lines and trailing_cut and not lines[-1].endswith(("\n", "\r")):
        lines.pop()
    return "".join(lines[1:] if leading_cut else lines)


def available_column(name, used):
    candidate, suffix = name, 2
    while candidate in used:
        candidate, suffix = f"{name}_{suffix}", suffix + 1
    return candidate


def unique_columns(header):
    originals = {name for name in header if name}
    columns, used, next_number = [], set(), {}
    for index, name in enumerate(header, 1):
        column = name
        if not name or name in used:
            base = name or f"column_{index}"
            column, number = base, next_number.get(base, 2)
            while column in originals or column in used:
                column, number = f"{base}_{number}", number + 1
            next_number[base] = number
        columns.append(column)
        used.add(column)
    return columns


def json_record(value):
    return safe_value(value) if isinstance(value, dict) else {"value": safe_value(value)}


def prefix_json_records(text, limit):
    import ijson

    source = io.BytesIO(text.encode("utf-8"))
    records = []
    if text.lstrip().startswith("["):
        values = ijson.items(source, "item", use_float=True)
    else:
        arrays = set()
        try:
            for prefix, event, _ in ijson.parse(source, use_float=True):
                if event == "start_array" and prefix in JSON_RECORD_KEYS:
                    arrays.add(prefix)
        except ijson.JSONError:
            pass  # The bounded prefix can end within a value.
        source.seek(0)
        key = next((key for key in JSON_RECORD_KEYS if key in arrays), None)
        if key is None:
            record = {}
            try:
                for name, value in itertools.islice(ijson.kvitems(source, "", use_float=True), min(limit, 512)):
                    record[name] = safe_value(value)
            except ijson.JSONError:
                pass
            return [record] if record else []
        values = ijson.items(source, key + ".item", use_float=True)
    try:
        for value in itertools.islice(values, limit):
            records.append(json_record(value))
    except ijson.JSONError:
        pass  # Keep the complete records parsed before the sample boundary.
    return records


def text_records(path, options, warnings):
    size = path.stat().st_size
    complete = size <= options["bytes"]
    parts = windows(path, options["bytes"])
    decoded = decode_sample(parts[0][1], complete=complete)
    if not decoded:
        return None
    first, encoding = decoded
    window_encoding = encoding
    if encoding == "utf-16":
        window_encoding = "utf-16-be" if parts[0][1].startswith(b"\xfe\xff") else "utf-16-le"
    elif encoding == "utf-32":
        window_encoding = "utf-32-be" if parts[0][1].startswith(b"\x00\x00\xfe\xff") else "utf-32-le"
    texts = [whole_lines(first, trailing_cut=not complete)]
    for offset, data in parts[1:]:
        text = data.decode(window_encoding, errors="replace")
        texts.append(whole_lines(text, leading_cut=True, trailing_cut=offset + len(data) < size))
    limit = options["rows"]
    stripped = first.lstrip()
    if stripped.startswith("{\\rtf"):
        from striprtf.striprtf import rtf_to_text
        return "rtf", "document", [{"text": rtf_to_text(first)[:2048]}], {"encoding": encoding}, parts
    if stripped.startswith(("{", "[")):
        lines = [line for line in first.splitlines() if line.strip()]
        try:
            jsonl = (len(lines) > 1 and (complete or lines[1].lstrip().startswith("{"))
                     and isinstance(json.loads(lines[0]), dict))
        except (ValueError, RecursionError):
            jsonl = False
        if jsonl:
            records = []
            failed = 0
            for text in texts:
                lines = [line for line in text.splitlines() if line.strip()]
                for line in spread(lines, max(1, limit // len(texts))):
                    try:
                        records.append(json_record(json.loads(line)))
                    except (ValueError, RecursionError):
                        failed += 1
            if failed:
                warnings.append(f"{failed} sampled JSONL lines could not be parsed")
            return "jsonl", "tabular", records[:limit], {"encoding": encoding}, parts
        metadata = {"encoding": encoding}
        if complete:
            try:
                value = json.loads(first)
            except (ValueError, RecursionError) as exc:
                warnings.append("JSON-like content has invalid sampled syntax: " + type(exc).__name__)
                return "json", "document", [{"text": first[:2048]}], {**metadata, "invalid_syntax": True}, parts
            values = value if isinstance(value, list) else next((value[key] for key in JSON_RECORD_KEYS
                     if isinstance(value.get(key), list)), [value])
            records = [json_record(item) for item in values[:limit]]
        else:
            records = prefix_json_records(first, limit)
            warnings.append("JSON records sampled from the prefix; the unsampled suffix was not validated")
            if not records:
                metadata["insufficient_sample"] = True
                warnings.append("No complete JSON record fit in the sampled prefix")
        return "json", "tabular", records, metadata, parts[:1]
    if stripped.startswith("<"):
        if re.match(r"(?is)^\s*(<!doctype\s+html|<html\b)", first):
            from html.parser import HTMLParser
            class TextParser(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.pieces, self.hidden = [], 0
                def handle_starttag(self, tag, attrs):
                    if tag in {"head", "script", "style", "template"}:
                        self.hidden += 1
                def handle_endtag(self, tag):
                    if tag in {"head", "script", "style", "template"}:
                        self.hidden = max(0, self.hidden - 1)
                def handle_data(self, data):
                    if not self.hidden:
                        self.pieces.append(data)
            parser = TextParser()
            parser.feed(first)
            return "html", "document", [{"text": " ".join(parser.pieces)[:2048]}], {"encoding": encoding}, parts
        if complete:
            from defusedxml import ElementTree
            root = ElementTree.fromstring(first, forbid_dtd=True)
            records = []
            for child in itertools.islice(root, limit):
                record = {"tag": child.tag, **child.attrib}
                record.update({node.tag: (node.text or "").strip() for node in itertools.islice(child, 512)})
                if not len(child):
                    record["text"] = child.text or ""
                records.append(safe_value(record))
            return "xml", "tabular", records or [{"text": " ".join(root.itertext())[:2048]}], {"encoding": encoding}, parts
        warnings.append("Large XML was sampled as text; structure needs a streaming domain-specific adapter")
        return "xml", "document", [{"text": t[:2048]} for t in texts], {"encoding": encoding}, parts
    try:
        dialect = csv.Sniffer().sniff(whole_lines(texts[0][:8192], trailing_cut=len(texts[0]) > 8192), delimiters=",\t;|")
    except csv.Error:
        dialect = None
        lines = texts[0].splitlines()[:20]
        if lines:
            choices = [delimiter for delimiter in ",\t;|" if lines[0].count(delimiter) and
                       sum(delimiter in line for line in lines) >= max(2, len(lines) // 2)]
            if choices:
                delimiter = max(choices, key=lines[0].count)
                dialect = type("SampleDialect", (csv.excel,), {"delimiter": delimiter})
                warnings.append("Delimiter inferred despite inconsistent row widths")
    numeric = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
    whitespace = not dialect and any(len(cells := line.split()) > 1 and all(numeric.fullmatch(cell) for cell in cells)
                                    for line in texts[0].splitlines()[:20])
    if dialect or whitespace:
        def rows_for(text):
            if whitespace:
                return [re.split(r"\s+", line.strip()) for line in text.splitlines() if line.strip()]
            return [row for row in csv.reader(io.StringIO(text, newline=""), dialect) if row]
        rows = rows_for(texts[0])
        if len(rows) > 1:
            is_header = any(not numeric.fullmatch(cell.strip()) for cell in rows[0])
            header = rows.pop(0) if is_header else [f"column_{i + 1}" for i in range(len(rows[0]))]
            unique = unique_columns([name.strip() for name in header])
            if unique != header:
                warnings.append("Blank or duplicate source headers were disambiguated; original headers are retained in metadata")
            extra_column = available_column("_extra_cells", set(unique))
            records, ragged = [], 0
            for index, text in enumerate(texts):
                selected = rows if index == 0 else rows_for(text)
                for row in spread(selected, max(1, limit // len(texts))):
                    if len(row) != len(unique):
                        ragged += 1
                    record = dict(zip(unique, row))
                    if len(row) > len(unique):
                        record[extra_column] = row[len(unique):]
                    records.append(safe_value(record))
            if ragged:
                warnings.append(f"{ragged} sampled rows have a different width from the header")
            return "table", "tabular", records[:limit], {"encoding": encoding, "source_headers": header,
                    "delimiter": "whitespace" if whitespace else dialect.delimiter, "header_inferred": is_header}, parts
    return "text", "document", [{"text": text[:2048], "sample_offset": offset}
            for (offset, _), text in zip(parts, [first, *texts[1:]])], {"encoding": encoding}, parts


def ocr_image(image, options, warnings):
    if not shutil.which("tesseract"):
        warnings.append("Tesseract is unavailable; image text needs OCR")
        return "", "needs_ocr", {}
    with tempfile.TemporaryDirectory() as temporary:
        target = Path(temporary) / "sample.png"
        (image if image.mode in {"1", "L", "RGB", "RGBA"} else image.convert("RGB")).save(target)
        process = subprocess.run(["tesseract", str(target), "stdout", "-l", options["ocr_languages"], "tsv"],
                                 capture_output=True, timeout=max(1, options.get("timeout", 60) - 5), check=False)
    if process.returncode:
        warnings.append("Tesseract could not extract text; check image integrity and configured language models")
        return "", "needs_ocr", {}
    words, confidences = [], []
    for row in csv.DictReader(io.StringIO(process.stdout.decode("utf-8", "replace")), delimiter="\t"):
        text = (row.get("text") or "").strip()
        try:
            confidence = float(row.get("conf", -1))
        except ValueError:
            continue
        if text and confidence >= 0:
            words.append(text)
            confidences.append(confidence)
        if len(words) >= 2000:
            warnings.append("OCR word sample capped at 2,000 words")
            break
    mean = round(sum(confidences) / len(confidences), 2) if confidences else None
    diagnostics = {"ocr_words_sampled": len(words), "ocr_mean_word_confidence": mean,
                   "ocr_confidence_scope": "engine score on sampled words, not a calibrated accuracy estimate"}
    if mean is not None and mean < 60:
        warnings.append("Low OCR engine confidence; content requires review or a stronger reader")
        status = "needs_review"
    else:
        status = "sampled"
    if not words:
        warnings.append("No recognizable text found; image semantics were not interpreted")
    return " ".join(words)[:20000], status, diagnostics


def office_records(path, fmt, options, warnings):
    from defusedxml import ElementTree
    records = []
    with zipfile.ZipFile(path) as archive:
        if fmt == "xlsx":
            import openpyxl
            with path.open("rb") as source:
                workbook = openpyxl.load_workbook(source, read_only=True, data_only=False, keep_links=False)
                try:
                    sheets = workbook.worksheets[:options["pages"]]
                    for index, sheet in enumerate(sheets):
                        remaining = options["rows"] - len(records)
                        if not remaining:
                            break
                        iterator = sheet.iter_rows(values_only=True)
                        header = [str(value) if value is not None else "" for value in next(iterator, ())]
                        columns = unique_columns(header)
                        if columns != header:
                            warnings.append(f"Blank or duplicate workbook headers were disambiguated in {sheet.title}")
                        sheet_column = available_column("_sheet", set(columns))
                        for row in itertools.islice(iterator, max(1, remaining // (len(sheets) - index))):
                            records.append(safe_value({sheet_column: sheet.title, **dict(zip(columns, row))}))
                finally:
                    workbook.close()
            warnings.append("Workbook formulas are preserved as strings and are never executed")
            return records
        names = (["word/document.xml"] if fmt == "docx" else
                 sorted(n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))[:options["pages"]]
                 if fmt == "pptx" else ["content.xml"])
        consumed = 0
        for name in names:
            with archive.open(name) as stream:
                for _, element in ElementTree.iterparse(stream, events=("end",), forbid_dtd=True):
                    text = (element.text or "").strip()
                    if text:
                        consumed += len(text.encode("utf-8"))
                        records.append({"section": name, "text": text[:2048]})
                    element.clear()
                    if consumed >= options["bytes"] or len(records) >= options["rows"]:
                        break
            if consumed >= options["bytes"] or len(records) >= options["rows"]:
                break
    return records


def extract(path: Path, options: dict, depth=0) -> dict:
    analysis = _extract_core(path, options, depth=depth)
    if depth == 0 and isinstance(analysis, dict) and "workbench" not in analysis:
        try:
            bundle = extract_workbench_bundle(path, options)
            analysis["workbench"] = bundle.to_dict()
        except Exception as exc:
            analysis["workbench"] = {
                "detected_type": analysis.get("format", "unknown"),
                "category": "binary",
                "sub_type": None,
                "reverse": {
                    "applied": False,
                    "status": "original",
                    "steps": [],
                    "cache_path": None,
                    "mime_type": "application/octet-stream",
                    "extension": "bin",
                },
                "metadata": {},
                "extracted_text": "",
                "structured_preview": {},
                "quality_flags": [f"workbench_error:{type(exc).__name__}"],
                "evidence": {"error": f"{type(exc).__name__}: {exc}"},
                "memory_items": [],
                "memory_items_truncated": False,
                "memory_items_total": 0,
            }
    return analysis


def _extract_core(path: Path, options: dict, depth=0) -> dict:
    warnings, records, metadata = [], [], {}
    size = path.stat().st_size
    with path.open("rb") as stream:
        prefix = stream.read(min(options["bytes"], 65536))
    signature = reader.detect_format(prefix)
    fmt, family, status = signature[0] if signature else "unknown", "opaque", "sampled"
    # Pillow's plugin registry covers many more image encodings than the small
    # legacy magic table, and does not trust the .dat extension.
    if prefix and not signature and not decode_sample(prefix, complete=size <= len(prefix)) and not prefix.startswith((b"PAR1", b"\x93NUMPY", b"\x89HDF\r\n\x1a\n")):
        from PIL import Image, UnidentifiedImageError
        try:
            with Image.open(path) as image:
                fmt = "pillow_image"
        except (UnidentifiedImageError, OSError, ValueError):
            pass
    if not signature and prefix.startswith(b"\x1aE\xdf\xa3"):
        fmt = "matroska"
    elif not signature and prefix.startswith(b"FLV"):
        fmt = "flv"
    elif not signature and prefix[:4] == b"RIFF" and prefix[8:12] == b"AVI ":
        fmt = "avi"
    sampling = {"method": "bounded prefix", "bytes_budget": options["bytes"],
                "rows_budget": options["rows"], "pages_budget": options["pages"],
                "file_size": size, "full_file_validation": False}
    if not prefix:
        status = "empty"
    elif fmt == "pdf":
        from pypdf import PdfReader
        with path.open("rb") as stream:
            document = PdfReader(stream, strict=False)
            if document.is_encrypted:
                return result("pdf", "document", "encrypted", {}, [], sampling, ["A password is required"], options)
            total = len(document.pages)
            pages = sorted({round(i * (total - 1) / max(1, min(options["pages"], total) - 1))
                            for i in range(min(options["pages"], total))})
            metadata["page_count"] = total
            sampling.update(method="first/middle/last pages", page_indices=pages)
            for index in pages:
                text = document.pages[index].extract_text() or ""
                if not text.strip():
                    try:
                        import pypdfium2
                        with pypdfium2.PdfDocument(path) as rendered:
                            page = rendered[index]
                            width, height = page.get_size()
                            scale = min(2.0, (20_000_000 / max(1, width * height)) ** .5)
                            bitmap = page.render(scale=scale)
                            try:
                                text, ocr_status, diagnostics = ocr_image(bitmap.to_pil(), options, warnings)
                                metadata.setdefault("ocr_pages", []).append({"page": index + 1, **diagnostics})
                                if ocr_status != "sampled":
                                    status = ocr_status
                            finally:
                                bitmap.close()
                                page.close()
                    except ImportError:
                        warnings.append("Scanned PDF requires pypdfium2 and Tesseract")
                        status = "needs_ocr"
                records.append({"page": index + 1, "text": text[:20000]})
            family = "document"
    elif fmt in {"png", "jpeg", "gif", "webp", "bmp", "pillow_image"}:
        from PIL import Image
        with Image.open(path) as checked:
            checked.verify()
        with Image.open(path) as image:
            fmt, family = image.format.lower(), "media_asset"
            metadata = {"width": image.width, "height": image.height, "mode": image.mode,
                        "frames": getattr(image, "n_frames", 1)}
            text, status, diagnostics = ocr_image(image, options, warnings)
            metadata.update(diagnostics)
            records = [{**metadata, "ocr_text": text}]
            sampling.update(method="first image frame and OCR", frames_sampled=1)
    elif fmt == "zip":
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            fmt = ("docx" if "word/document.xml" in names else "xlsx" if "xl/workbook.xml" in names else
                   "pptx" if "ppt/presentation.xml" in names else "odf" if "content.xml" in names else "zip")
            if fmt == "zip":
                records = [{"member": info.filename, "size_bytes": info.file_size,
                            "compressed_bytes": info.compress_size, "encrypted": bool(info.flag_bits & 1)}
                           for info in itertools.islice(archive.infolist(), options["rows"])]
                metadata["member_count"] = len(archive.infolist())
                family = "archive_inventory"
                warnings.append("Archive inventory sampled; members require explicit import --expand for content reading")
        if fmt != "zip":
            family = "tabular" if fmt == "xlsx" else "document"
            records = office_records(path, fmt, options, warnings)
    elif fmt in {"gzip", "bzip2", "xz", "zlib"}:
        if depth >= 3:
            return result(fmt, "opaque", "resource_limit", {}, [], sampling, ["Compression nesting limit reached"], options)
        opener = {"gzip": gzip.open, "bzip2": bz2.open, "xz": lzma.open}.get(fmt)
        with tempfile.TemporaryDirectory() as temporary:
            decoded = Path(temporary) / "decoded.dat"
            if opener:
                with opener(path, "rb") as source:
                    data = source.read(options["bytes"] + 1)
            else:
                import zlib
                data = zlib.decompressobj().decompress(prefix, options["bytes"] + 1)
            decoded.write_bytes(data[:options["bytes"]])
            inner = extract(decoded, options, depth + 1)
            inner["container_format"] = fmt
            inner["sampling"]["file_size"] = size
            inner["sampling"]["method"] = "bounded decompressed prefix"
            inner["warnings"].append("Compressed stream sampled within byte budget; unsampled integrity was not checked")
            return inner
    elif fmt == "sqlite":
        family = "tabular"
        with sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True) as connection:
            connection.execute("PRAGMA query_only=ON")
            connection.execute("PRAGMA trusted_schema=OFF")
            tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT ?",
                                        (options["pages"],)).fetchall()
            metadata["sampled_tables"] = [row[0] for row in tables]
            for (name,) in tables:
                quoted = '"' + name.replace('"', '""') + '"'
                cursor = connection.execute(f"SELECT * FROM {quoted} LIMIT ?", (max(1, options["rows"] // max(1, len(tables))),))
                header = [col[0] for col in cursor.description]
                records.extend(safe_value({"_table": name, **dict(zip(header, row))}) for row in cursor)
            warnings.append("SQLite tables sampled read-only; triggers and supplied queries are not executed")
    elif fmt in {"mp3", "mp4", "wav", "ogg", "flac", "matroska", "flv", "avi"}:
        family = "media_asset"
        if shutil.which("ffprobe"):
            process = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                                     capture_output=True, timeout=max(1, options.get("timeout", 60) - 5), check=False)
            if process.returncode:
                status = "corrupt"
            else:
                metadata = safe_value(json.loads(process.stdout))
                metadata.get("format", {}).pop("filename", None)
                records = metadata.get("streams", [])
                warnings.append("Media structure and technical metadata read; speech and video semantics require a transcription/vision adapter")
        else:
            status = "dependency_missing"
            warnings.append("ffprobe is required to inspect media")
    elif prefix.startswith(b"PAR1"):
        fmt, family = "parquet", "tabular"
        import pyarrow.parquet as parquet
        source = parquet.ParquetFile(path)
        metadata = {"total_rows": source.metadata.num_rows, "row_groups": source.num_row_groups}
        records = [safe_value(row) for batch in itertools.islice(source.iter_batches(batch_size=options["rows"]), 1)
                   for row in batch.to_pylist()]
    elif prefix.startswith(b"\x93NUMPY"):
        fmt, family = "npy", "array"
        import numpy as np
        array = np.load(path, mmap_mode="r", allow_pickle=False)
        metadata = {"shape": list(array.shape), "dtype": str(array.dtype)}
        records = [{"index": i, "value": safe_value(array.flat[i].item())}
                   for i in spread(range(array.size), options["rows"])]
        sampling.update(method="systematic positions across the array")
    elif prefix.startswith(b"\x89HDF\r\n\x1a\n"):
        fmt, family = "hdf5", "array"
        import h5py
        with h5py.File(path, "r") as source:
            def visit(name, obj):
                if isinstance(obj, h5py.Dataset) and len(records) < options["rows"]:
                    structure = {"dataset": name, "shape": list(obj.shape), "dtype": str(obj.dtype)}
                    if obj.size == 0:
                        records.append(structure)
                        return
                    count = min(16, obj.size, options["rows"] - len(records))
                    for flat in spread(range(obj.size), count):
                        import numpy as np
                        index = tuple(int(i) for i in np.unravel_index(flat, obj.shape)) if obj.shape else ()
                        value = obj[index]
                        if hasattr(value, "tolist"):
                            value = value.tolist()
                        records.append(safe_value({**structure, "index": list(index), "value": value}))
            source.visititems(visit)
        sampling.update(method="systematic positions across sampled datasets")
        warnings.append("HDF5 datasets and bounded scalar values sampled; unsampled datasets and values were not validated")
    else:
        text = text_records(path, options, warnings)
        if text:
            fmt, family, records, metadata, parts = text
            sampling.update(method="first/middle/last byte windows" if len(parts) > 1 else "bounded prefix",
                            byte_offsets=[offset for offset, _ in parts], bytes_read=sum(len(data) for _, data in parts))
            if metadata.get("invalid_syntax"):
                status = "corrupt"
            elif metadata.get("insufficient_sample"):
                status = "needs_review"
        elif fmt in {"7z", "rar"}:
            status = "dependency_missing"
            warnings.append("This archive requires an optional format-specific reader")
        else:
            # Restore the existing reader's single-byte XOR images in bounded memory.
            with path.open("rb") as stream:
                stream.seek(max(0, size - 2))
                ending = stream.read(2)
            xor = reader.find_image_xor(prefix if size <= len(prefix) else prefix + ending)
            if xor:
                with tempfile.TemporaryDirectory() as temporary:
                    target = Path(temporary) / "decoded.dat"
                    with path.open("rb") as source, target.open("wb") as output:
                        while chunk := source.read(65536):
                            output.write(bytes(byte ^ xor[1] for byte in chunk))
                    inner = extract(target, options, depth + 1)
                    inner["transform"] = [f"xor:{xor[1]}"]
                    return inner
            status = "unsupported"
            metadata["header_hex"] = prefix[:32].hex()
            warnings.append("Unknown or proprietary binary content; original preserved for a new adapter")
    if status in {"unsupported", "dependency_missing"} and options.get("tika_url"):
        import urllib.error
        import urllib.request
        from urllib.parse import urlsplit
        url = urlsplit(options["tika_url"])
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("Invalid TIKA_URL")
        try:
            with path.open("rb") as source:
                request = urllib.request.Request(options["tika_url"].rstrip("/") + "/tika", method="PUT",
                    data=iter(lambda: source.read(65536), b""), headers={"Content-Type": "application/octet-stream",
                        "Accept": "text/plain", "Content-Length": str(size)})
                # Standard urllib honors inherited proxy and CA configuration.
                with urllib.request.urlopen(request, timeout=max(1, options["timeout"] - 5)) as response:
                    text = response.read(options["bytes"]).decode("utf-8", "replace")
                    if text.strip():
                        records, family, status = [{"text": text[:2048]}], "document", "sampled"
                        metadata["fallback_reader"] = "apache_tika"
                        warnings.append("Operator-configured Tika fallback used; response sampled, server has separate resource requirements")
        except OSError:
            warnings.append("Configured Tika service is unavailable; original reader status retained")
    if family == "document" and not any(str(r.get("text", "")).strip() for r in records) and status == "sampled":
        status = "needs_ocr" if fmt == "pdf" else "empty_content"
    return result(fmt, family, status, metadata, records, sampling, warnings, options)


def result(fmt, family, status, metadata, records, sampling, warnings, options):
    records = [safe_value(record) for record in records[:options["rows"]]]
    sampling["records_sampled"] = len(records)
    schema = (infer_schemas(records, family, sampling, warnings) if records and status != "corrupt"
              else {"candidates": [], "sampling": sampling})
    return {"reader_version": READER_VERSION, "format": fmt, "family": family,
            "status": status, "metadata": safe_value(metadata), "sample": records[:5],
            "sampling": sampling, "warnings": warnings, "schema": schema,
            "classification": classify_records(fmt, family, status, metadata, records)}


def main():
    options = json.loads(sys.argv[2])
    # Set limits before importing any native parser. Windows uses the timeout
    # only; deploy the Linux container for enforced memory/CPU limits.
    try:
        import resource
        memory = options["memory_mb"] * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (options["timeout"], options["timeout"] + 1))
    except ImportError:
        pass
    try:
        analysis = extract(Path(sys.argv[1]).resolve(), options)
    except ImportError as exc:
        analysis = {"reader_version": READER_VERSION, "status": "dependency_missing",
                    "error_code": exc.name, "schema": {"candidates": []}}
    except MemoryError:
        analysis = {"reader_version": READER_VERSION, "status": "resource_limit", "error_code": "memory_limit", "schema": {"candidates": []}}
    except Exception as exc:
        status = "resource_limit" if isinstance(exc, subprocess.TimeoutExpired) or type(exc).__name__ == "DecompressionBombError" else "corrupt"
        analysis = {"reader_version": READER_VERSION, "status": status, "error_code": type(exc).__name__, "schema": {"candidates": []}}
    print(json.dumps(analysis, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
