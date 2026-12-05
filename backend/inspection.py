"""Bounded, metadata-only inspection using the existing reader's rules.

The CLI still supports decoding and extraction. The public web adapter only
looks at a bounded prefix and never extracts, serves, or executes user content.
"""

import codecs
import csv
import importlib.util
import io
import json
import re
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "existing_dat_reader", Path(__file__).resolve().parent.parent / "dat-file-reader" / "dat_reader.py"
)
reader = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reader)


def decode_sample(data, complete=False):
    encodings = ("utf-32",) if data.startswith((b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")) else (
        "utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else (
        "utf-8-sig",) if data.startswith(b"\xef\xbb\xbf") else ("utf-8", "gb18030")
    for encoding in encodings:
        try:
            # A bounded prefix can end within a character; allow only the decoder's buffered suffix.
            text = codecs.getincrementaldecoder(encoding)().decode(data, final=complete)
            if text and reader.is_readable(text):
                return text, encoding
        except UnicodeError:
            continue
    return None


def delimited_format(text, complete):
    if text.lstrip().startswith(("{", "[", "<")):
        return None
    matches = []
    for separator, name, mime in ((",", "csv", "text/csv"), ("\t", "tsv", "text/tab-separated-values")):
        if separator not in text:
            continue
        rows = []
        try:
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=separator, strict=True):
                if row:
                    rows.append(row)
        except csv.Error as exc:
            if complete or str(exc) != "unexpected end of data":
                continue
        else:
            if not complete and rows and not text.endswith(("\r", "\n")):
                rows.pop()
        if len(rows) < 3:
            continue
        header = [cell.strip() for cell in rows[0]]
        if len(header) > 1 and all(header) and len(set(header)) == len(header) and all(len(row) == len(header) for row in rows):
            matches.append((name, mime))
    return matches[0] if len(matches) == 1 else None


def inspect_file(path: Path, sample_limit: int) -> dict:
    size = path.stat().st_size
    with path.open("rb") as stream:
        sample = stream.read(sample_limit)
    result = {
        "file_size": size,
        "magic_bytes": sample[:32].hex(),
        "printable_ratio": round(sum(b in (9, 10, 13) or 32 <= b <= 126 for b in sample) / len(sample), 4) if sample else 0.0,
        "sample_bytes": len(sample),
        "encoding": None,
        "detected_type": "unknown",
        "mime_type": "application/octet-stream",
        "confidence": "unknown",
        "status": "unsupported",
        "error_message": "Format could not be identified. Manual review is needed.",
    }
    if not sample:
        result.update(detected_type="empty", error_message="This file is empty; there is no content to classify.")
        return result
    signature = reader.detect_format(sample)
    if signature:
        name, mime, _ = signature
        result.update(detected_type=name, mime_type=mime, confidence="signature", status="ok", error_message=None)
        return result
    complete = size <= sample_limit
    decoded = reader.decode_text(sample) if complete else decode_sample(sample)
    if decoded:
        text, encoding = decoded
        name, mime = "text", "text/plain"
        # Only parse complete, bounded text. A partial JSON/XML document is not
        # evidence of plain text's actual structured format.
        if complete:
            try:
                if text.lstrip().startswith(("{", "[")):
                    json.loads(text)
                    name, mime = "json", "application/json"
                elif re.match(r"(?is)^\s*(<!doctype\s+html|<html\b)", text):
                    name, mime = "html", "text/html"
                elif text.lstrip().startswith("<"):
                    from defusedxml import ElementTree
                    from defusedxml.common import DefusedXmlException
                    try:
                        ElementTree.fromstring(text, forbid_dtd=True)
                        name, mime = "xml", "application/xml"
                    except (DefusedXmlException, ElementTree.ParseError):
                        pass
            except (ValueError, RecursionError):
                pass
        if name == "text" and (table := delimited_format(text, complete)):
            name, mime = table
        result.update(detected_type=name, mime_type=mime, encoding=encoding,
                      confidence="heuristic", status="ok", error_message=None)
    return result
