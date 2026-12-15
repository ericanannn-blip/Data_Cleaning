"""Safe, read-only reverse preprocessing layer for magic inspection, single-byte XOR recovery, and bounded decompression.

Originals are NEVER modified in place. Reversed artifacts are written atomically only into a separate
reverse_cache_dir (or a temporary working directory cleaned up by the caller).
"""

from __future__ import annotations

import bz2
import codecs
import csv
import gzip
import hashlib
import io
import json
import lzma
import re
import tarfile
import zipfile
import zlib
from pathlib import Path
from typing import Any

from .base import category_for_type, make_reverse_info, mime_and_extension_for_type

DEFAULT_REVERSE_MAX_BYTES = 64 * 1024 * 1024  # 64 MiB strict output cap
BOMB_RATIO_FLOOR_BYTES = 1 * 1024 * 1024      # Check compression ratio once output > 1 MiB
MAX_DECOMPRESSION_RATIO = 200                 # Guard against zip/gzip/xz decompression bombs
MAX_NESTED_TRANSFORMS = 3
CHUNK_SIZE = 65536

VALID_JPEG_FOURTH_MARKERS = frozenset(
    list(range(0xE0, 0xF0))
    + list(range(0xC0, 0xD0))
    + [0xDB, 0xC4, 0xDD, 0xFE, 0xEE]
)
VALID_DIB_HEADER_SIZES = frozenset({12, 16, 40, 52, 56, 64, 108, 124})
VALID_ZIP_METHODS = frozenset({0, 1, 6, 8, 9, 12, 14, 19, 93, 95, 97, 98, 99})


class ReverseLimitError(ValueError):
    """Raised when reverse decoding exceeds size or compression-ratio safety bounds."""


def _is_readable_text(text: str) -> bool:
    if not text:
        return True
    bad = sum(not (ch.isprintable() or ch in "\n\r\t") for ch in text)
    return (bad / len(text)) < 0.01


def _decode_text_sample(sample: bytes, *, complete: bool) -> tuple[str, str] | None:
    if not sample:
        return "", "utf-8"
    if sample.startswith((b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")):
        encodings: tuple[str, ...] = ("utf-32",)
    elif sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    elif sample.startswith(b"\xef\xbb\xbf"):
        encodings = ("utf-8-sig",)
    else:
        if b"\x00" in sample[:4096]:
            return None
        encodings = ("utf-8", "gb18030")

    for enc in encodings:
        try:
            text = codecs.getincrementaldecoder(enc)().decode(sample, final=complete)
            if text and _is_readable_text(text):
                return text, enc
        except UnicodeError:
            continue
    return None


def _detect_delimited_text(text: str, complete: bool) -> tuple[str, str, str] | None:
    stripped = text.lstrip()
    if stripped.startswith(("{", "[", "<")):
        return None
    matches: list[tuple[str, str, str]] = []
    for sep, fmt, mime, ext in (
        (",", "csv", "text/csv", "csv"),
        ("\t", "tsv", "text/tab-separated-values", "tsv"),
    ):
        if sep not in text:
            continue
        rows: list[list[str]] = []
        try:
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True):
                if row:
                    rows.append(row)
                if len(rows) >= 25:
                    break
        except csv.Error as exc:
            if complete or str(exc) != "unexpected end of data":
                continue
        else:
            if not complete and rows and not text.endswith(("\r", "\n")):
                rows.pop()
        if len(rows) < 2:
            continue
        header = [c.strip() for c in rows[0]]
        if len(header) > 1 and all(len(r) == len(header) for r in rows[:10]):
            matches.append((fmt, mime, ext))
    return matches[0] if len(matches) == 1 else None


def _classify_decoded_text(text: str, *, complete: bool) -> tuple[str, str, str]:
    stripped = text.lstrip()
    if stripped.startswith("{\\rtf"):
        return "rtf", "application/rtf", "rtf"
    if stripped.startswith(("{", "[")):
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) > 1 and stripped.startswith("{"):
            try:
                first_obj = json.loads(lines[0])
                second_starts_obj = lines[1].lstrip().startswith("{")
                if isinstance(first_obj, dict) and second_starts_obj:
                    return "jsonl", "application/x-ndjson", "jsonl"
            except (ValueError, RecursionError):
                pass
        if complete:
            try:
                json.loads(text)
                return "json", "application/json", "json"
            except (ValueError, RecursionError):
                pass
        else:
            # Check if bounded prefix looks like structured JSON array or object with string key
            if re.match(r'^\s*(\[\s*[\{\["0-9tfn]|\{\s*")', text):
                return "json", "application/json", "json"
    if stripped.startswith("<"):
        if re.match(r"(?is)^\s*(<!doctype\s+html|<html\b)", text):
            return "html", "text/html", "html"
        if re.match(r"(?s)^\s*(<\?xml\b|<[A-Za-z_][\w:.-]*(\s|>|/))", text):
            return "xml", "application/xml", "xml"
    delimited = _detect_delimited_text(text, complete)
    if delimited:
        return delimited
    return "text", "text/plain", "txt"


def inspect_zip_container(path: Path) -> tuple[str, str, str] | None:
    """Inspect ZIP central directory entries without extracting anything to disk."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            if "word/document.xml" in names:
                mime, ext = mime_and_extension_for_type("docx")
                return "docx", mime, ext
            if "xl/workbook.xml" in names:
                mime, ext = mime_and_extension_for_type("xlsx")
                return "xlsx", mime, ext
            if "ppt/presentation.xml" in names:
                mime, ext = mime_and_extension_for_type("pptx")
                return "pptx", mime, ext
            if "mimetype" in names:
                try:
                    with zf.open("mimetype") as mf:
                        declared = mf.read(128).decode("ascii", errors="ignore").strip().lower()
                    if "epub" in declared:
                        return "epub", "application/epub+zip", "epub"
                    if "opendocument.spreadsheet" in declared:
                        return "ods", "application/vnd.oasis.opendocument.spreadsheet", "ods"
                    if "opendocument.presentation" in declared:
                        return "odp", "application/vnd.oasis.opendocument.presentation", "odp"
                    if "opendocument" in declared:
                        return "odt", "application/vnd.oasis.opendocument.text", "odt"
                except (KeyError, OSError, zipfile.BadZipFile):
                    pass
            if "META-INF/container.xml" in names:
                return "epub", "application/epub+zip", "epub"
            if "content.xml" in names or "META-INF/manifest.xml" in names:
                return "odt", "application/vnd.oasis.opendocument.text", "odt"
            if "META-INF/MANIFEST.MF" in names:
                return "jar", "application/java-archive", "jar"
            return "zip", "application/zip", "zip"
    except (zipfile.BadZipFile, OSError):
        return None


def detect_magic_bytes(header: bytes, file_size: int | None = None) -> tuple[str, str, str] | None:
    """Identify binary format strictly by magic bytes and structural header invariants."""
    if not header:
        return "empty", "application/octet-stream", "bin"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png", "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg", "image/jpeg", "jpg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif", "image/gif", "gif"
    if header.startswith(b"%PDF-"):
        return "pdf", "application/pdf", "pdf"
    if header.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return "zip", "application/zip", "zip"
    if header.startswith(b"\x1f\x8b\x08"):
        return "gzip", "application/gzip", "gz"
    if len(header) >= 4 and header[:3] == b"BZh" and 0x31 <= header[3] <= 0x39:
        if len(header) < 10 or header[4:10] in (b"1AY&SY", b"\x17rE8P\x90"):
            return "bzip2", "application/x-bzip2", "bz2"
    if header.startswith(b"\xfd7zXZ\x00"):
        return "xz", "application/x-xz", "xz"
    if len(header) >= 13 and header[:3] == b"\x5d\x00\x00":
        dict_size = int.from_bytes(header[1:5], "little")
        uncomp_size = int.from_bytes(header[5:13], "little")
        if dict_size >= 4096 and (dict_size & (dict_size - 1)) == 0 and (
            uncomp_size == 0xFFFFFFFFFFFFFFFF or 0 < uncomp_size <= DEFAULT_REVERSE_MAX_BYTES * 4
        ):
            return "lzma", "application/x-lzma", "lzma"
    if header.startswith(b"SQLite format 3\x00"):
        return "sqlite", "application/vnd.sqlite3", "sqlite"
    if header.startswith(b"PAR1"):
        return "parquet", "application/vnd.apache.parquet", "parquet"
    if header.startswith(b"\x93NUMPY"):
        return "npy", "application/octet-stream", "npy"
    if header.startswith(b"\x89HDF\r\n\x1a\n"):
        return "hdf5", "application/x-hdf5", "h5"
    if header.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z", "application/x-7z-compressed", "7z"
    if header.startswith(b"Rar!\x1a\x07"):
        return "rar", "application/vnd.rar", "rar"
    if header.startswith(b"fLaC"):
        return "flac", "audio/flac", "flac"
    if header.startswith(b"OggS"):
        return "ogg", "application/ogg", "ogg"
    if header.startswith(b"ID3") or (len(header) >= 2 and header[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")):
        return "mp3", "audio/mpeg", "mp3"
    if header.startswith(b"\x1aE\xdf\xa3"):
        if b"webm" in header[:64].lower():
            return "webm", "video/webm", "webm"
        return "matroska", "video/x-matroska", "mkv"
    if header.startswith(b"FLV\x01") or header.startswith(b"FLV"):
        return "flv", "video/x-flv", "flv"
    if len(header) >= 12 and header[:4] == b"RIFF":
        fourcc = header[8:12]
        if fourcc == b"WEBP":
            return "webp", "image/webp", "webp"
        if fourcc == b"WAVE":
            return "wav", "audio/wav", "wav"
        if fourcc == b"AVI ":
            return "avi", "video/x-msvideo", "avi"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand == b"M4A ":
            return "mp4", "audio/mp4", "m4a"
        return "mp4", "video/mp4", "mp4"
    if header.startswith(b"BM"):
        if len(header) >= 18:
            declared_size = int.from_bytes(header[2:6], "little")
            reserved = header[6:10]
            dib_size = int.from_bytes(header[14:18], "little")
            if reserved == b"\x00\x00\x00\x00" and (
                dib_size in VALID_DIB_HEADER_SIZES or (file_size is not None and declared_size == file_size)
            ):
                return "bmp", "image/bmp", "bmp"
        elif file_size is not None and file_size < 18:
            return "bmp", "image/bmp", "bmp"
    if header.startswith((b"II*\x00", b"MM\x00*")) and len(header) >= 8:
        return "tiff", "image/tiff", "tiff"
    if len(header) >= 262 and header[257:262] == b"ustar":
        return "tar", "application/x-tar", "tar"
    if len(header) >= 2 and header[:2] in (b"\x78\x01", b"\x78\x5e", b"\x78\x9c", b"\x78\xda"):
        if ((header[0] << 8) | header[1]) % 31 == 0:
            return "zlib", "application/zlib", "zlib"
    return None


def detect_true_format(path: Path, sample_bytes: int = 65536) -> dict[str, Any]:
    """Inspect a file's real format by magic bytes, container directory, and encoding heuristics."""
    size = path.stat().st_size
    if size == 0:
        return {
            "detected_type": "empty",
            "category": "binary",
            "mime_type": "application/octet-stream",
            "extension": "bin",
            "encoding": None,
            "container_identified": False,
        }
    with path.open("rb") as stream:
        sample = stream.read(sample_bytes)

    magic = detect_magic_bytes(sample, file_size=size)
    if magic:
        fmt, mime, ext = magic
        container_identified = False
        if fmt == "zip":
            inspected = inspect_zip_container(path)
            if inspected:
                fmt, mime, ext = inspected
                container_identified = fmt != "zip"
        elif fmt == "tar":
            if not tarfile.is_tarfile(path):
                fmt, mime, ext = "unknown", "application/octet-stream", "bin"
        return {
            "detected_type": fmt,
            "category": category_for_type(fmt),
            "mime_type": mime,
            "extension": ext,
            "encoding": None,
            "container_identified": container_identified,
        }

    # Check non-ustar tar archives if size >= 512 and null-padded header block
    if size >= 512 and len(sample) >= 512 and b"\x00" in sample[:512]:
        try:
            if tarfile.is_tarfile(path):
                return {
                    "detected_type": "tar",
                    "category": "archive",
                    "mime_type": "application/x-tar",
                    "extension": "tar",
                    "encoding": None,
                    "container_identified": False,
                }
        except OSError:
            pass

    complete = size <= len(sample)
    decoded = _decode_text_sample(sample, complete=complete)
    if decoded:
        text, encoding = decoded
        fmt, mime, ext = _classify_decoded_text(text, complete=complete)
        return {
            "detected_type": fmt,
            "category": category_for_type(fmt),
            "mime_type": mime,
            "extension": ext,
            "encoding": encoding,
            "container_identified": False,
        }

    return {
        "detected_type": "unknown",
        "category": "binary",
        "mime_type": "application/octet-stream",
        "extension": "bin",
        "encoding": None,
        "container_identified": False,
    }


def detect_single_byte_xor(path: Path) -> tuple[int, str, str, str] | None:
    """Detect single-byte XOR obfuscated files (0x01..0xFF) with secondary structure/trailer verification.

    Returns (xor_key, detected_type, mime_type, extension) or None.
    """
    size = path.stat().st_size
    if size < 8:
        return None
    with path.open("rb") as stream:
        head = stream.read(64)
        tail_offset = max(0, size - 4096)
        stream.seek(tail_offset)
        tail = stream.read(4096)

    def decode_buf(buf: bytes, key: int) -> bytes:
        table = bytes(b ^ key for b in range(256))
        return buf.translate(table)

    # Candidate signatures: (magic_prefix, format_name, mime, ext)
    candidates: tuple[tuple[bytes, str, str, str], ...] = (
        (b"\x89PNG\r\n\x1a\n", "png", "image/png", "png"),
        (b"\xff\xd8\xff", "jpeg", "image/jpeg", "jpg"),
        (b"GIF87a", "gif", "image/gif", "gif"),
        (b"GIF89a", "gif", "image/gif", "gif"),
        (b"RIFF", "webp", "image/webp", "webp"),
        (b"%PDF-", "pdf", "application/pdf", "pdf"),
        (b"PK\x03\x04", "zip", "application/zip", "zip"),
        (b"BM", "bmp", "image/bmp", "bmp"),
    )

    for magic, fmt, mime, ext in candidates:
        if len(head) < len(magic):
            continue
        key = head[0] ^ magic[0]
        if key == 0:
            continue
        decoded_head = decode_buf(head, key)
        if not decoded_head.startswith(magic):
            continue

        # Strict secondary structural/trailer checks to eliminate false positives
        if fmt == "png":
            # Verify IHDR chunk length (13) and chunk type "IHDR" when >= 16 bytes
            if len(decoded_head) >= 16 and decoded_head[12:16] != b"IHDR":
                continue
            return key, fmt, mime, ext

        if fmt == "jpeg":
            if len(decoded_head) < 6 or decoded_head[3] not in VALID_JPEG_FOURTH_MARKERS:
                continue
            seg_len = int.from_bytes(decoded_head[4:6], "big")
            if seg_len < 2:
                continue
            decoded_tail = decode_buf(tail[-32:], key)
            has_jfif_or_exif = decoded_head[6:10] in (b"JFIF", b"Exif", b"ICC_")
            has_eoi = b"\xff\xd9" in decoded_tail
            if not (has_jfif_or_exif or has_eoi):
                continue
            return key, fmt, mime, ext

        if fmt == "gif":
            if len(decoded_head) < 10:
                continue
            width = int.from_bytes(decoded_head[6:8], "little")
            height = int.from_bytes(decoded_head[8:10], "little")
            if width == 0 or height == 0:
                continue
            decoded_tail = decode_buf(tail[-16:], key)
            if b";" not in decoded_tail and size > 32:
                continue
            return key, fmt, mime, ext

        if fmt == "webp":
            if len(decoded_head) < 16 or decoded_head[8:12] != b"WEBP":
                continue
            if decoded_head[12:16] not in (b"VP8 ", b"VP8L", b"VP8X", b"ANIM"):
                continue
            return key, fmt, mime, ext

        if fmt == "bmp":
            if size < 26 or len(decoded_head) < 18:
                continue
            bmp_size = int.from_bytes(decoded_head[2:6], "little")
            reserved = decoded_head[6:10]
            pixel_offset = int.from_bytes(decoded_head[10:14], "little")
            dib_size = int.from_bytes(decoded_head[14:18], "little")
            if (
                bmp_size != size
                or reserved != b"\x00\x00\x00\x00"
                or not (14 <= pixel_offset <= size)
                or dib_size not in VALID_DIB_HEADER_SIZES
            ):
                continue
            return key, fmt, mime, ext

        if fmt == "pdf":
            if len(decoded_head) < 8:
                continue
            if not (
                decoded_head[5:6] in (b"1", b"2")
                and decoded_head[6:7] == b"."
                and decoded_head[7:8].isdigit()
            ):
                continue
            decoded_tail = decode_buf(tail[-1024:], key)
            if b"%%EOF" not in decoded_tail and b"endobj" not in decoded_tail and b"endobj" not in decoded_head:
                continue
            return key, fmt, mime, ext

        if fmt == "zip":
            if len(decoded_head) < 30:
                continue
            version_needed = int.from_bytes(decoded_head[4:6], "little") & 0xFF
            method = int.from_bytes(decoded_head[8:10], "little")
            fname_len = int.from_bytes(decoded_head[26:28], "little")
            extra_len = int.from_bytes(decoded_head[28:30], "little")
            if (
                not (0 < version_needed <= 63)
                or method not in VALID_ZIP_METHODS
                or not (1 <= fname_len <= 512)
                or extra_len > 16384
            ):
                continue
            decoded_tail = decode_buf(tail, key)
            if b"PK\x05\x06" not in decoded_tail and b"PK\x06\x06" not in decoded_tail:
                continue
            return key, fmt, mime, ext

    return None


def _atomic_write_xor(source: Path, target: Path, key: int, max_bytes: int) -> int:
    source_size = source.stat().st_size
    if source_size > max_bytes:
        raise ReverseLimitError(f"XOR source size {source_size} exceeds reverse limit {max_bytes}")
    table = bytes(b ^ key for b in range(256))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    written = 0
    try:
        with source.open("rb") as src, tmp.open("wb") as dst:
            while chunk := src.read(CHUNK_SIZE):
                written += len(chunk)
                if written > max_bytes:
                    raise ReverseLimitError(f"XOR decoded bytes exceeded {max_bytes}")
                dst.write(chunk.translate(table))
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return written


def _atomic_decompress(source: Path, target: Path, codec: str, max_bytes: int) -> int:
    compressed_size = max(1, source.stat().st_size)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    written = 0

    def check_bounds(added: int) -> None:
        nonlocal written
        written += added
        if written > max_bytes:
            raise ReverseLimitError(f"Decompressed output exceeded {max_bytes} bytes")
        if written > BOMB_RATIO_FLOOR_BYTES and (written / compressed_size) > MAX_DECOMPRESSION_RATIO:
            raise ReverseLimitError(
                f"Decompression ratio {written / compressed_size:.1f}x exceeded safety limit {MAX_DECOMPRESSION_RATIO}x"
            )

    try:
        if codec == "gzip":
            with gzip.open(source, "rb") as gz, tmp.open("wb") as dst:
                while chunk := gz.read(CHUNK_SIZE):
                    check_bounds(len(chunk))
                    dst.write(chunk)
        elif codec == "bzip2":
            decompressor = bz2.BZ2Decompressor()
            with source.open("rb") as src, tmp.open("wb") as dst:
                while raw := src.read(CHUNK_SIZE):
                    out = decompressor.decompress(raw, max_length=CHUNK_SIZE * 4)
                    if out:
                        check_bounds(len(out))
                        dst.write(out)
                    while not decompressor.needs_input and not decompressor.eof:
                        out = decompressor.decompress(b"", max_length=CHUNK_SIZE * 4)
                        if out:
                            check_bounds(len(out))
                            dst.write(out)
        elif codec in {"xz", "lzma"}:
            decompressor_lz = lzma.LZMADecompressor()
            with source.open("rb") as src, tmp.open("wb") as dst:
                while raw := src.read(CHUNK_SIZE):
                    out = decompressor_lz.decompress(raw, max_length=CHUNK_SIZE * 4)
                    if out:
                        check_bounds(len(out))
                        dst.write(out)
                    while not decompressor_lz.needs_input and not decompressor_lz.eof:
                        out = decompressor_lz.decompress(b"", max_length=CHUNK_SIZE * 4)
                        if out:
                            check_bounds(len(out))
                            dst.write(out)
        elif codec == "zlib":
            decoder = zlib.decompressobj()
            with source.open("rb") as src, tmp.open("wb") as dst:
                while raw := src.read(CHUNK_SIZE):
                    out = decoder.decompress(raw, CHUNK_SIZE * 4)
                    if out:
                        check_bounds(len(out))
                        dst.write(out)
                    while decoder.unconsumed_tail:
                        out = decoder.decompress(decoder.unconsumed_tail, CHUNK_SIZE * 4)
                        if out:
                            check_bounds(len(out))
                            dst.write(out)
                tail = decoder.flush()
                if tail:
                    check_bounds(len(tail))
                    dst.write(tail)
                if not decoder.eof:
                    raise zlib.error("Incomplete zlib stream")
        else:
            raise ValueError(f"Unsupported compression codec: {codec}")
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return written


def _compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_reversed_file(
    raw_path: Path,
    reverse_cache_dir: Path,
    sha256: str | None = None,
    *,
    max_bytes: int = DEFAULT_REVERSE_MAX_BYTES,
) -> dict[str, Any]:
    """Safely inspect and materialize reversed bytes (XOR / decompression) into reverse_cache_dir.

    Never mutates raw_path. Reuses existing reverse_cache_dir artifacts when sha256 matches.
    """
    raw_path = Path(raw_path)
    reverse_cache_dir = Path(reverse_cache_dir)
    reverse_cache_dir.mkdir(parents=True, exist_ok=True)

    stem = sha256 or _compute_sha256(raw_path)
    steps: list[str] = []
    intermediates: list[Path] = []
    current_path = raw_path
    bytes_transformed = False
    has_xor = False
    has_decompress = False

    try:
        initial = detect_true_format(current_path)
        detected_type = initial["detected_type"]

        # Step 1: Attempt single-byte XOR recovery when raw bytes are unknown binary
        if detected_type == "unknown":
            xor_hit = detect_single_byte_xor(current_path)
            if xor_hit:
                key, _, _, xor_ext = xor_hit
                stage_path = reverse_cache_dir / f".{stem}.stage_xor.{xor_ext}"
                _atomic_write_xor(current_path, stage_path, key, max_bytes=max_bytes)
                intermediates.append(stage_path)
                current_path = stage_path
                bytes_transformed = True
                has_xor = True
                steps.append(f"xor:0x{key:02x}")
                initial = detect_true_format(current_path)
                detected_type = initial["detected_type"]

        # Step 2: Bounded recursive single-file decompression (up to MAX_NESTED_TRANSFORMS layers)
        for layer in range(MAX_NESTED_TRANSFORMS):
            if detected_type not in {"gzip", "bzip2", "xz", "lzma", "zlib"}:
                break
            codec = detected_type
            stage_path = reverse_cache_dir / f".{stem}.stage_decomp_{layer}.bin"
            try:
                _atomic_decompress(current_path, stage_path, codec, max_bytes=max_bytes)
            except (zlib.error, EOFError, OSError, lzma.LZMAError) as exc:
                # False-positive raw zlib magic on plain readable text starting with "x^" (0x78 0x5E)
                if codec == "zlib":
                    with current_path.open("rb") as s:
                        sample = s.read(65536)
                    decoded = _decode_text_sample(sample, complete=current_path.stat().st_size <= len(sample))
                    if decoded:
                        text, enc = decoded
                        t_fmt, t_mime, t_ext = _classify_decoded_text(
                            text, complete=current_path.stat().st_size <= len(sample)
                        )
                        initial = {
                            "detected_type": t_fmt,
                            "category": category_for_type(t_fmt),
                            "mime_type": t_mime,
                            "extension": t_ext,
                            "encoding": enc,
                            "container_identified": False,
                        }
                        detected_type = t_fmt
                        break
                raise ReverseLimitError(f"{codec} decompression failed: {type(exc).__name__}") from exc

            intermediates.append(stage_path)
            current_path = stage_path
            bytes_transformed = True
            has_decompress = True
            steps.append(codec)
            initial = detect_true_format(current_path)
            detected_type = initial["detected_type"]

        # Step 3: Record container identification if ZIP resolved to Office/EPUB/ODT
        if initial.get("container_identified"):
            steps.append(f"container:{detected_type}")

        final_ext = (initial["extension"] or "bin").lstrip(".")
        final_mime = initial["mime_type"]
        cache_path_str: str | None = None
        effective_path = raw_path

        if bytes_transformed:
            final_target = reverse_cache_dir / f"{stem}.{final_ext}"
            current_path.replace(final_target)
            if current_path in intermediates:
                intermediates.remove(current_path)
            cache_path_str = str(final_target)
            effective_path = final_target

        if has_decompress:
            status = "decompressed"
        elif has_xor:
            status = "xor_recovered"
        elif initial.get("container_identified"):
            status = "container_identified"
        else:
            status = "original"

        applied = status != "original"
        return {
            **make_reverse_info(
                applied=applied,
                status=status,
                steps=steps,
                cache_path=cache_path_str,
                mime_type=final_mime,
                extension=final_ext,
            ),
            "bytes_transformed": bytes_transformed,
            "detected_type": detected_type,
            "category": initial["category"],
            "encoding": initial.get("encoding"),
            "effective_path": str(effective_path),
            "size_bytes": effective_path.stat().st_size,
            "error": None,
        }
    except (ReverseLimitError, ValueError, OSError) as exc:
        mime, ext = mime_and_extension_for_type("unknown")
        return {
            **make_reverse_info(
                applied=False,
                status="failed",
                steps=steps,
                cache_path=None,
                mime_type=mime,
                extension=ext,
            ),
            "bytes_transformed": False,
            "detected_type": "unknown",
            "category": "binary",
            "encoding": None,
            "effective_path": str(raw_path),
            "size_bytes": raw_path.stat().st_size if raw_path.exists() else 0,
            "error": str(exc),
        }
    finally:
        for temp_file in intermediates:
            temp_file.unlink(missing_ok=True)
