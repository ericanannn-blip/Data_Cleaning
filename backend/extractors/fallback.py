"""Fallback extractor for unknown binary files (Hex + ASCII + Shannon entropy) and generic text/table/structured files."""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path
from typing import Any

from .base import ExtractionBundle, category_for_type, make_reverse_info, mime_and_extension_for_type

HEX_PREVIEW_BYTES = 4096
HEX_ROW_WIDTH = 16


def compute_shannon_entropy(data: bytes) -> float:
    """Compute Shannon byte entropy in bits/byte (0.0 to 8.0)."""
    if not data:
        return 0.0
    total = len(data)
    counts = Counter(data)
    entropy = 0.0
    for count in counts.values():
        p = count / total
        entropy -= p * math.log2(p)
    return round(entropy, 4)


def compute_printable_ratio(data: bytes) -> float:
    if not data:
        return 0.0
    printable = sum(1 for b in data if b in (9, 10, 13) or 32 <= b <= 126)
    return round(printable / len(data), 4)


def build_hex_ascii_rows(data: bytes, row_width: int = HEX_ROW_WIDTH) -> list[dict[str, str]]:
    """Format binary bytes into structured 16-byte Hex + ASCII preview rows."""
    rows: list[dict[str, str]] = []
    for offset in range(0, len(data), row_width):
        chunk = data[offset : offset + row_width]
        hex_str = " ".join(f"{b:02x}" for b in chunk)
        ascii_str = "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)
        rows.append(
            {
                "offset": f"{offset:08x}",
                "hex": hex_str,
                "ascii": ascii_str,
            }
        )
    return rows


class FallbackExtractor:
    """Catch-all deterministic extractor producing safe Hex + ASCII views for unknown binaries and text excerpts."""

    name = "fallback"

    def can_handle(self, detected_type: str, category: str) -> bool:
        return True

    def extract(
        self,
        path: Path,
        options: dict[str, Any],
        *,
        detected_type: str,
        reverse_info: dict[str, Any] | None = None,
    ) -> ExtractionBundle:
        fmt = (detected_type or "unknown").lower()
        cat = category_for_type(fmt)
        mime_default, ext_default = mime_and_extension_for_type(fmt)
        rev = reverse_info or make_reverse_info(mime_type=mime_default, extension=ext_default)

        size = path.stat().st_size if path.exists() else 0
        with path.open("rb") as fh:
            sample = fh.read(HEX_PREVIEW_BYTES)

        entropy = compute_shannon_entropy(sample)
        printable_ratio = compute_printable_ratio(sample)
        quality_flags: list[str] = []

        if size == 0:
            quality_flags.append("empty_file")

        # For text/table/html/xml/rtf categories, also provide a readable text preview
        if cat in {"text", "table"} and size > 0:
            with path.open("rb") as fh:
                text_bytes = fh.read(min(size, 65536))
            encoding = (reverse_info or {}).get("encoding") or "utf-8"
            try:
                decoded_text = text_bytes.decode(encoding, errors="replace")
            except LookupError:
                decoded_text = text_bytes.decode("utf-8", errors="replace")
            return ExtractionBundle(
                detected_type=fmt,
                category=cat,
                sub_type=fmt,
                reverse=rev,
                metadata={
                    "size_bytes": size,
                    "encoding": encoding,
                    "shannon_entropy": entropy,
                    "printable_ratio": printable_ratio,
                },
                extracted_text=decoded_text[:65536],
                structured_preview={
                    "kind": "text",
                    "format": fmt,
                    "encoding": encoding,
                    "text": decoded_text[:32768],
                    "truncated": size > 32768,
                },
                quality_flags=quality_flags,
                evidence={
                    "size_bytes": size,
                    "printable_ratio": printable_ratio,
                    "shannon_entropy": entropy,
                },
            )

        # Unknown binary / scientific / database fallback -> Hex + ASCII structured preview
        rows = build_hex_ascii_rows(sample)
        if cat == "binary" and size > 0:
            quality_flags.append("unknown_binary")
            if entropy >= 7.5:
                quality_flags.append("high_entropy_possibly_encrypted_or_compressed")

        return ExtractionBundle(
            detected_type=fmt,
            category=cat,
            sub_type="unknown_binary" if cat == "binary" else fmt,
            reverse=rev,
            metadata={
                "size_bytes": size,
                "preview_bytes": len(sample),
                "magic_hex": sample[:32].hex(),
                "shannon_entropy": entropy,
                "printable_ratio": printable_ratio,
            },
            extracted_text="",
            structured_preview={
                "kind": "hex",
                "size_bytes": size,
                "preview_bytes": len(sample),
                "truncated": size > len(sample),
                "magic_hex": sample[:32].hex(),
                "shannon_entropy": entropy,
                "printable_ratio": printable_ratio,
                "rows": rows,
            },
            quality_flags=quality_flags,
            evidence={
                "size_bytes": size,
                "magic_hex": sample[:32].hex(),
                "shannon_entropy": entropy,
                "printable_ratio": printable_ratio,
            },
        )
