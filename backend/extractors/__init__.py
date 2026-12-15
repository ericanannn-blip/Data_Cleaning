"""Plugin-based deterministic, model-free content extractors for DAT Lab."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from .archive import ArchiveExtractor
from .base import (
    REVERSE_STATUSES,
    VALID_CATEGORIES,
    BaseExtractor,
    ExtractionBundle,
    category_for_type,
    make_reverse_info,
    mime_and_extension_for_type,
    sanitize_json_value,
)
from .document import DocumentExtractor
from .fallback import FallbackExtractor, build_hex_ascii_rows, compute_shannon_entropy
from .image import ImageExtractor, classify_image_subtype, compute_dhash, compute_phash, run_tesseract_tsv
from .json_memory import JsonMemoryExtractor, extract_json_memories
from .media import MediaExtractor
from .reverse import (
    ReverseLimitError,
    detect_magic_bytes,
    detect_single_byte_xor,
    detect_true_format,
    ensure_reversed_file,
    inspect_zip_container,
)

EXTRACTOR_REGISTRY: tuple[BaseExtractor, ...] = (
    JsonMemoryExtractor(),
    ImageExtractor(),
    DocumentExtractor(),
    ArchiveExtractor(),
    MediaExtractor(),
    FallbackExtractor(),
)


def get_extractor(detected_type: str, category: str) -> BaseExtractor:
    """Return the first deterministic extractor in the registry matching the detected type/category."""
    for extractor in EXTRACTOR_REGISTRY:
        if extractor.can_handle(detected_type, category):
            return extractor
    return FallbackExtractor()


def extract_workbench_bundle(
    path: Path,
    options: dict[str, Any] | None = None,
    *,
    reverse_cache_dir: Path | None = None,
    sha256: str | None = None,
) -> ExtractionBundle:
    """Run safe reverse preprocessing + matching deterministic extractor and return an ExtractionBundle.

    Never mutates `path`. If `reverse_cache_dir` (or `options['reverse_cache_dir']`) is provided,
    reversed artifacts are persisted there atomically; otherwise a temporary directory is used and cleaned up.
    """
    opts = dict(options or {})
    raw_path = Path(path)
    cache_dir_arg = reverse_cache_dir or (
        Path(opts["reverse_cache_dir"]) if opts.get("reverse_cache_dir") else None
    )

    if cache_dir_arg is not None:
        return _run_bundle_pipeline(raw_path, opts, cache_dir_arg, sha256=sha256, persistent_cache=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        return _run_bundle_pipeline(raw_path, opts, Path(tmp_dir), sha256=sha256, persistent_cache=False)


def _run_bundle_pipeline(
    raw_path: Path,
    options: dict[str, Any],
    cache_dir: Path,
    *,
    sha256: str | None,
    persistent_cache: bool,
) -> ExtractionBundle:
    rev_result = ensure_reversed_file(raw_path, cache_dir, sha256=sha256)
    effective_path = Path(rev_result["effective_path"])
    detected_type = rev_result["detected_type"]
    category = rev_result["category"]

    # Pillow fallback for valid image formats not in the minimal magic table
    if detected_type == "unknown" and effective_path.exists() and effective_path.stat().st_size > 0:
        try:
            from PIL import Image, UnidentifiedImageError

            with Image.open(effective_path) as img:
                img_fmt = (img.format or "pillow_image").lower()
                if img_fmt == "jpg":
                    img_fmt = "jpeg"
                detected_type = img_fmt
                category = "image"
                rev_result["detected_type"] = detected_type
                rev_result["category"] = category
                mime, ext = mime_and_extension_for_type(detected_type)
                rev_result["mime_type"] = mime
                rev_result["extension"] = ext
        except (ImportError, UnidentifiedImageError, OSError, ValueError):
            pass

    reverse_info = make_reverse_info(
        applied=bool(rev_result.get("applied", False)),
        status=str(rev_result.get("status", "original")),
        steps=list(rev_result.get("steps") or []),
        cache_path=rev_result.get("cache_path") if persistent_cache else None,
        mime_type=str(rev_result.get("mime_type") or "application/octet-stream"),
        extension=str(rev_result.get("extension") or "bin"),
    )
    if rev_result.get("encoding"):
        reverse_info["encoding"] = rev_result["encoding"]

    extractor = get_extractor(detected_type, category)
    try:
        bundle = extractor.extract(
            effective_path,
            options,
            detected_type=detected_type,
            reverse_info=reverse_info,
        )
    except Exception as exc:
        bundle = FallbackExtractor().extract(
            effective_path,
            options,
            detected_type=detected_type,
            reverse_info=reverse_info,
        )
        bundle.quality_flags.append(f"extractor_error:{type(exc).__name__}")
        bundle.evidence["extractor_error"] = f"{type(exc).__name__}: {exc}"

    if rev_result.get("status") == "failed" and rev_result.get("error"):
        bundle.quality_flags.append("reverse_failed")
        bundle.evidence["reverse_error"] = rev_result["error"]

    return bundle


__all__ = [
    "ArchiveExtractor",
    "BaseExtractor",
    "DocumentExtractor",
    "EXTRACTOR_REGISTRY",
    "ExtractionBundle",
    "FallbackExtractor",
    "ImageExtractor",
    "JsonMemoryExtractor",
    "MediaExtractor",
    "REVERSE_STATUSES",
    "ReverseLimitError",
    "VALID_CATEGORIES",
    "build_hex_ascii_rows",
    "category_for_type",
    "classify_image_subtype",
    "compute_dhash",
    "compute_phash",
    "compute_shannon_entropy",
    "detect_magic_bytes",
    "detect_single_byte_xor",
    "detect_true_format",
    "ensure_reversed_file",
    "extract_json_memories",
    "extract_workbench_bundle",
    "get_extractor",
    "inspect_zip_container",
    "make_reverse_info",
    "mime_and_extension_for_type",
    "run_tesseract_tsv",
    "sanitize_json_value",
]
