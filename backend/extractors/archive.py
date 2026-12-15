"""Safe, read-only archive directory inspector for ZIP and TAR archives.

NEVER extracts any member to disk. Inspects only central directory / tar headers,
flags suspicious paths (traversal, absolute paths, symlinks), and checks compression ratios.
"""

from __future__ import annotations

import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from .base import ExtractionBundle, make_reverse_info

ARCHIVE_TYPES = frozenset({"zip", "tar", "jar", "7z", "rar"})
MAX_ARCHIVE_ENTRIES = 500
SUSPICIOUS_COMPRESSION_RATIO = 100.0


def _is_suspicious_path(name: str) -> list[str]:
    reasons: list[str] = []
    if not name:
        return reasons
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha()):
        reasons.append("absolute_path")
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        reasons.append("path_traversal")
    if "\x00" in name:
        reasons.append("null_byte_in_name")
    return reasons


def _inspect_zip(path: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    suspicious: list[dict[str, Any]] = []
    total_uncompressed = 0
    total_compressed = 0
    encrypted_count = 0

    with zipfile.ZipFile(path, "r") as zf:
        infos = zf.infolist()
        total_entries = len(infos)
        for info in infos:
            total_uncompressed += max(0, info.file_size)
            total_compressed += max(0, info.compress_size)
            is_encrypted = bool(info.flag_bits & 0x1)
            if is_encrypted:
                encrypted_count += 1

            mode = (info.external_attr >> 16) & 0xFFFF
            is_symlink = stat.S_ISLNK(mode)
            is_dir = info.is_dir()
            reasons = _is_suspicious_path(info.filename)
            if is_symlink:
                reasons.append("symlink_entry")

            if reasons and len(suspicious) < 100:
                suspicious.append({"path": info.filename[:512], "reasons": reasons})

            if len(entries) < MAX_ARCHIVE_ENTRIES:
                entries.append(
                    {
                        "path": info.filename[:512],
                        "is_dir": is_dir,
                        "is_symlink": is_symlink,
                        "size_bytes": info.file_size,
                        "compressed_bytes": info.compress_size,
                        "encrypted": is_encrypted,
                        "suspicious": bool(reasons),
                        "reasons": reasons,
                    }
                )

    ratio = round(total_uncompressed / max(1, total_compressed), 2) if total_compressed > 0 else 0.0
    return {
        "archive_type": "zip",
        "entry_count": total_entries,
        "entries": entries,
        "entries_truncated": total_entries > MAX_ARCHIVE_ENTRIES,
        "suspicious_entries": suspicious,
        "encrypted_count": encrypted_count,
        "total_uncompressed_bytes": total_uncompressed,
        "total_compressed_bytes": total_compressed,
        "compression_ratio": ratio,
    }


def _inspect_tar(path: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    suspicious: list[dict[str, Any]] = []
    total_uncompressed = 0
    total_entries = 0
    archive_size = max(1, path.stat().st_size)

    with tarfile.open(path, "r:*") as tf:
        for member in tf:
            total_entries += 1
            total_uncompressed += max(0, member.size)
            is_symlink = member.issym() or member.islnk()
            reasons = _is_suspicious_path(member.name)
            if is_symlink:
                reasons.append("symlink_or_hardlink")
                if member.linkname and _is_suspicious_path(member.linkname):
                    reasons.append("suspicious_link_target")
            if member.isdev():
                reasons.append("device_node")

            if reasons and len(suspicious) < 100:
                suspicious.append({"path": member.name[:512], "reasons": reasons})

            if len(entries) < MAX_ARCHIVE_ENTRIES:
                entries.append(
                    {
                        "path": member.name[:512],
                        "is_dir": member.isdir(),
                        "is_symlink": is_symlink,
                        "size_bytes": member.size,
                        "compressed_bytes": None,
                        "encrypted": False,
                        "suspicious": bool(reasons),
                        "reasons": reasons,
                    }
                )

    ratio = round(total_uncompressed / archive_size, 2)
    return {
        "archive_type": "tar",
        "entry_count": total_entries,
        "entries": entries,
        "entries_truncated": total_entries > MAX_ARCHIVE_ENTRIES,
        "suspicious_entries": suspicious,
        "encrypted_count": 0,
        "total_uncompressed_bytes": total_uncompressed,
        "total_compressed_bytes": archive_size,
        "compression_ratio": ratio,
    }


class ArchiveExtractor:
    """Read-only archive tree inspector (never extracts members to disk)."""

    name = "archive"

    def can_handle(self, detected_type: str, category: str) -> bool:
        return detected_type in ARCHIVE_TYPES or category == "archive"

    def extract(
        self,
        path: Path,
        options: dict[str, Any],
        *,
        detected_type: str,
        reverse_info: dict[str, Any] | None = None,
    ) -> ExtractionBundle:
        fmt = detected_type.lower()
        quality_flags: list[str] = []

        if fmt in {"zip", "jar"}:
            info = _inspect_zip(path)
        elif fmt == "tar":
            info = _inspect_tar(path)
        else:
            quality_flags.append("archive_listing_unsupported")
            return ExtractionBundle(
                detected_type=fmt,
                category="archive",
                sub_type=fmt,
                reverse=reverse_info or make_reverse_info(mime_type="application/octet-stream", extension=fmt),
                metadata={"archive_type": fmt, "entry_count": 0},
                extracted_text="",
                structured_preview={
                    "kind": "archive",
                    "archive_type": fmt,
                    "entry_count": 0,
                    "entries": [],
                    "suspicious_entries": [],
                },
                quality_flags=quality_flags,
                evidence={"archive_type": fmt},
            )

        if info["suspicious_entries"]:
            quality_flags.append("suspicious_archive_paths")
        if info["compression_ratio"] >= SUSPICIOUS_COMPRESSION_RATIO and info["total_uncompressed_bytes"] > 1_048_576:
            quality_flags.append("high_compression_ratio")
        if info["encrypted_count"] > 0:
            quality_flags.append("encrypted_archive_members")
        if info["entries_truncated"]:
            quality_flags.append("archive_entries_truncated")

        entry_names_text = "\n".join(e["path"] for e in info["entries"][:200])[:16384]

        return ExtractionBundle(
            detected_type=fmt,
            category="archive",
            sub_type=info["archive_type"],
            reverse=reverse_info or make_reverse_info(mime_type=f"application/{fmt}", extension=fmt),
            metadata={
                "archive_type": info["archive_type"],
                "entry_count": info["entry_count"],
                "encrypted_count": info["encrypted_count"],
                "suspicious_count": len(info["suspicious_entries"]),
                "total_uncompressed_bytes": info["total_uncompressed_bytes"],
                "total_compressed_bytes": info["total_compressed_bytes"],
                "compression_ratio": info["compression_ratio"],
            },
            extracted_text=entry_names_text,
            structured_preview={
                "kind": "archive",
                **info,
            },
            quality_flags=quality_flags,
            evidence={
                "archive_type": info["archive_type"],
                "entry_count": info["entry_count"],
                "suspicious_count": len(info["suspicious_entries"]),
                "compression_ratio": info["compression_ratio"],
            },
        )
