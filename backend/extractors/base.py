"""Standard protocol and bundle schema for deterministic, model-free content extractors."""

from __future__ import annotations

import itertools
import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

VALID_CATEGORIES = (
    "word",
    "excel",
    "ppt",
    "pdf",
    "image",
    "json",
    "media",
    "archive",
    "text",
    "table",
    "scientific",
    "database",
    "binary",
)

REVERSE_STATUSES = (
    "original",
    "xor_recovered",
    "decompressed",
    "container_identified",
    "failed",
)

CATEGORY_BY_DETECTED_TYPE: dict[str, str] = {
    "docx": "word",
    "doc": "word",
    "xlsx": "excel",
    "xls": "excel",
    "pptx": "ppt",
    "ppt": "ppt",
    "pdf": "pdf",
    "png": "image",
    "jpeg": "image",
    "jpg": "image",
    "gif": "image",
    "webp": "image",
    "bmp": "image",
    "tiff": "image",
    "ico": "image",
    "pillow_image": "image",
    "json": "json",
    "jsonl": "json",
    "mp3": "media",
    "mp4": "media",
    "m4a": "media",
    "wav": "media",
    "ogg": "media",
    "flac": "media",
    "matroska": "media",
    "mkv": "media",
    "webm": "media",
    "flv": "media",
    "avi": "media",
    "zip": "archive",
    "tar": "archive",
    "7z": "archive",
    "rar": "archive",
    "jar": "archive",
    "gzip": "archive",
    "bzip2": "archive",
    "xz": "archive",
    "lzma": "archive",
    "zlib": "archive",
    "csv": "table",
    "tsv": "table",
    "table": "table",
    "parquet": "scientific",
    "npy": "scientific",
    "hdf5": "scientific",
    "sqlite": "database",
    "text": "text",
    "html": "text",
    "xml": "text",
    "rtf": "text",
    "epub": "text",
    "odt": "text",
    "odf": "text",
    "ods": "excel",
    "odp": "ppt",
    "unknown": "binary",
    "empty": "binary",
    "binary": "binary",
}

DEFAULT_MIME_BY_TYPE: dict[str, tuple[str, str]] = {
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "pptx"),
    "epub": ("application/epub+zip", "epub"),
    "odt": ("application/vnd.oasis.opendocument.text", "odt"),
    "odf": ("application/vnd.oasis.opendocument.text", "odt"),
    "ods": ("application/vnd.oasis.opendocument.spreadsheet", "ods"),
    "odp": ("application/vnd.oasis.opendocument.presentation", "odp"),
    "jar": ("application/java-archive", "jar"),
    "pdf": ("application/pdf", "pdf"),
    "png": ("image/png", "png"),
    "jpeg": ("image/jpeg", "jpg"),
    "jpg": ("image/jpeg", "jpg"),
    "gif": ("image/gif", "gif"),
    "webp": ("image/webp", "webp"),
    "bmp": ("image/bmp", "bmp"),
    "tiff": ("image/tiff", "tiff"),
    "ico": ("image/x-icon", "ico"),
    "json": ("application/json", "json"),
    "jsonl": ("application/x-ndjson", "jsonl"),
    "csv": ("text/csv", "csv"),
    "tsv": ("text/tab-separated-values", "tsv"),
    "table": ("text/csv", "csv"),
    "text": ("text/plain", "txt"),
    "html": ("text/html", "html"),
    "xml": ("application/xml", "xml"),
    "rtf": ("application/rtf", "rtf"),
    "mp3": ("audio/mpeg", "mp3"),
    "wav": ("audio/wav", "wav"),
    "ogg": ("application/ogg", "ogg"),
    "flac": ("audio/flac", "flac"),
    "mp4": ("video/mp4", "mp4"),
    "m4a": ("audio/mp4", "m4a"),
    "matroska": ("video/x-matroska", "mkv"),
    "webm": ("video/webm", "webm"),
    "avi": ("video/x-msvideo", "avi"),
    "flv": ("video/x-flv", "flv"),
    "zip": ("application/zip", "zip"),
    "tar": ("application/x-tar", "tar"),
    "7z": ("application/x-7z-compressed", "7z"),
    "rar": ("application/vnd.rar", "rar"),
    "gzip": ("application/gzip", "gz"),
    "bzip2": ("application/x-bzip2", "bz2"),
    "xz": ("application/x-xz", "xz"),
    "lzma": ("application/x-lzma", "lzma"),
    "zlib": ("application/zlib", "zlib"),
    "sqlite": ("application/vnd.sqlite3", "sqlite"),
    "parquet": ("application/vnd.apache.parquet", "parquet"),
    "npy": ("application/octet-stream", "npy"),
    "hdf5": ("application/x-hdf5", "h5"),
    "empty": ("application/octet-stream", "bin"),
    "unknown": ("application/octet-stream", "bin"),
}


def category_for_type(detected_type: str, family: str | None = None) -> str:
    """Map a detected real format to one of the 13 standardized categories."""
    normalized = (detected_type or "unknown").lower()
    if normalized in CATEGORY_BY_DETECTED_TYPE:
        return CATEGORY_BY_DETECTED_TYPE[normalized]
    if family == "media_asset":
        return "image"
    if family == "tabular":
        return "table"
    if family == "archive_inventory":
        return "archive"
    if family == "array":
        return "scientific"
    if family == "document":
        return "text"
    return "binary"


def mime_and_extension_for_type(detected_type: str) -> tuple[str, str]:
    normalized = (detected_type or "unknown").lower()
    return DEFAULT_MIME_BY_TYPE.get(normalized, ("application/octet-stream", "bin"))


def make_reverse_info(
    *,
    applied: bool = False,
    status: str = "original",
    steps: list[str] | None = None,
    cache_path: str | None = None,
    mime_type: str = "application/octet-stream",
    extension: str = "bin",
) -> dict[str, Any]:
    if status not in REVERSE_STATUSES:
        status = "original"
    return {
        "applied": bool(applied),
        "status": status,
        "steps": list(steps or []),
        "cache_path": cache_path,
        "mime_type": mime_type,
        "extension": extension.lstrip(".") if extension else "bin",
    }


def sanitize_json_value(value: Any, *, depth: int = 0, max_str: int = 16384) -> Any:
    """Ensure deterministic JSON-safe values without NaN/Inf or raw bytes."""
    if depth > 7:
        return "[depth_limited]"
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, bytes):
        return {"bytes": len(value), "prefix_hex": value[:32].hex()}
    if isinstance(value, dict):
        return {
            str(k)[:256]: sanitize_json_value(v, depth=depth + 1, max_str=max_str)
            for k, v in itertools.islice(value.items(), 512)
        }
    if isinstance(value, (list, tuple)):
        return [
            sanitize_json_value(v, depth=depth + 1, max_str=max_str)
            for v in itertools.islice(value, 1000)
        ]
    if isinstance(value, str):
        return value[:max_str]
    if value is None or isinstance(value, (bool, int)):
        return value
    return str(value)[:max_str]


@dataclass
class ExtractionBundle:
    """Standardized model-free extraction payload attached to analysis['workbench']."""

    detected_type: str
    category: str
    sub_type: str | None = None
    reverse: dict[str, Any] = field(default_factory=make_reverse_info)
    metadata: dict[str, Any] = field(default_factory=dict)
    extracted_text: str = ""
    structured_preview: dict[str, Any] = field(default_factory=dict)
    quality_flags: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    memory_items: list[dict[str, Any]] = field(default_factory=list)
    memory_items_truncated: bool = False
    memory_items_total: int = 0

    def to_dict(self, max_memory_items: int = 1000, max_memory_bytes: int = 1_200_000) -> dict[str, Any]:
        category = self.category if self.category in VALID_CATEGORIES else category_for_type(self.detected_type)
        mime_default, ext_default = mime_and_extension_for_type(self.detected_type)
        rev = make_reverse_info(
            applied=bool(self.reverse.get("applied", False)),
            status=str(self.reverse.get("status", "original")),
            steps=list(self.reverse.get("steps") or []),
            cache_path=self.reverse.get("cache_path"),
            mime_type=str(self.reverse.get("mime_type") or mime_default),
            extension=str(self.reverse.get("extension") or ext_default),
        )

        # Bound memory_items count (<= 1000) and serialized byte budget so subprocess JSON output remains bounded.
        included_items: list[dict[str, Any]] = []
        truncated = bool(self.memory_items_truncated)
        total_seen = max(self.memory_items_total, len(self.memory_items))
        used_bytes = 0
        for idx, item in enumerate(self.memory_items):
            if idx >= max_memory_items:
                truncated = True
                break
            clean_item = sanitize_json_value(item, max_str=16384)
            encoded_len = len(json.dumps(clean_item, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            if included_items and used_bytes + encoded_len > max_memory_bytes:
                truncated = True
                break
            included_items.append(clean_item)
            used_bytes += encoded_len

        dedup_flags = list(dict.fromkeys(str(f) for f in self.quality_flags if f))
        return {
            "detected_type": self.detected_type,
            "category": category,
            "sub_type": self.sub_type,
            "reverse": rev,
            "metadata": sanitize_json_value(self.metadata, max_str=8192),
            "extracted_text": (self.extracted_text or "")[:65536],
            "structured_preview": sanitize_json_value(self.structured_preview, max_str=131072),
            "quality_flags": dedup_flags,
            "evidence": sanitize_json_value(self.evidence, max_str=8192),
            "memory_items": included_items,
            "memory_items_truncated": truncated,
            "memory_items_total": total_seen,
        }


@runtime_checkable
class BaseExtractor(Protocol):
    """Protocol implemented by all deterministic format extractors."""

    name: str

    def can_handle(self, detected_type: str, category: str) -> bool:
        ...

    def extract(
        self,
        path: Path,
        options: dict[str, Any],
        *,
        detected_type: str,
        reverse_info: dict[str, Any] | None = None,
    ) -> ExtractionBundle:
        ...
