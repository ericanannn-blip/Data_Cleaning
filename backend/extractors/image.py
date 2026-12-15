"""Deterministic, model-free image extractor.

Extracts ONLY technical features and offline tool outputs:
- Dimensions, format, color mode, EXIF tags, PNG tEXt/iTXt/zTXt chunks
- Pure Python + Pillow 64-bit DCT pHash and 64-bit dHash (16-char lowercase hex)
- Deterministic image subtype heuristics (screenshot | photo | document_scan | chart_or_whiteboard | graphic_or_icon | unknown_visual)
- QR / barcode decoding via pyzbar or zbarimg
- Tesseract OCR via TSV (word_count, mean_confidence, text_area_ratio, extracted_text)

NEVER fabricates semantic captions for textless visual images.
"""

from __future__ import annotations

import csv
import io
import math
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from .base import ExtractionBundle, make_reverse_info, sanitize_json_value

IMAGE_TYPES = frozenset({"png", "jpeg", "jpg", "gif", "webp", "bmp", "tiff", "ico", "pillow_image"})

CAMERA_EXIF_KEYS = frozenset({
    "Make",
    "Model",
    "LensModel",
    "ExposureTime",
    "FNumber",
    "ISOSpeedRatings",
    "FocalLength",
    "Flash",
    "DateTimeOriginal",
})

SCREENSHOT_KEYWORDS = (
    "screenshot",
    "screen shot",
    "snip",
    "flameshot",
    "cleanshot",
    "sharex",
    "greenshot",
    "lightshot",
    "macos",
    "screencapture",
    "capture",
    "iphone",
    "android screenshot",
)

# Precompute 8x32 Type-II DCT cosine basis table once at module load
_DCT_COS_8X32: tuple[tuple[float, ...], ...] = tuple(
    tuple(math.cos(((2 * x + 1) * u * math.pi) / 64.0) for x in range(32))
    for u in range(8)
)


def _get_pixels(image: Any) -> list[Any]:
    getter = getattr(image, "get_flattened_data", None) or image.getdata
    return list(getter())


def compute_dhash(image: Any) -> str:
    """Compute a 64-bit difference hash (dHash) as a 16-char lowercase hex string."""
    from PIL import Image

    resampling = getattr(Image, "Resampling", Image).LANCZOS
    small = image.convert("L").resize((9, 8), resampling)
    pixels = _get_pixels(small)
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def compute_phash(image: Any) -> str:
    """Compute a 64-bit 2D DCT perceptual hash (pHash) as a 16-char lowercase hex string."""
    from PIL import Image

    resampling = getattr(Image, "Resampling", Image).LANCZOS
    small = image.convert("L").resize((32, 32), resampling)
    pixels = _get_pixels(small)
    rows = [pixels[y * 32 : (y + 1) * 32] for y in range(32)]

    # Separable 2D DCT (top-left 8x8 low-frequency block)
    # Step 1: 1D DCT along each of the 32 rows for u in 0..7
    row_dct = [
        [sum(row[x] * _DCT_COS_8X32[u][x] for x in range(32)) for u in range(8)]
        for row in rows
    ]
    # Step 2: 1D DCT along each of the 8 columns for v in 0..7
    coeffs: list[float] = []
    for v in range(8):
        cos_v = _DCT_COS_8X32[v]
        for u in range(8):
            val = sum(row_dct[y][u] * cos_v[y] for y in range(32))
            coeffs.append(val)

    # Use median of the 63 AC coefficients (exclude DC component coeffs[0])
    ac_sorted = sorted(coeffs[1:])
    median = ac_sorted[len(ac_sorted) // 2]

    bits = 0
    for val in coeffs:
        bits = (bits << 1) | (1 if val > median else 0)
    return f"{bits:016x}"


def _extract_exif(image: Any) -> dict[str, Any]:
    from PIL import ExifTags

    exif_data: dict[str, Any] = {}
    try:
        raw_exif = image.getexif()
    except Exception:
        return exif_data
    if not raw_exif:
        return exif_data
    for tag_id, value in raw_exif.items():
        tag_name = ExifTags.TAGS.get(tag_id, f"Tag_{tag_id}")
        if isinstance(value, bytes):
            try:
                decoded = value.decode("utf-8", errors="ignore").strip("\x00 ")
                if decoded:
                    exif_data[str(tag_name)] = decoded[:512]
            except Exception:
                pass
        else:
            exif_data[str(tag_name)] = sanitize_json_value(value, max_str=512)
    return exif_data


def _extract_png_text(image: Any) -> dict[str, str]:
    """Extract PNG tEXt / iTXt / zTXt metadata chunks populated by Pillow."""
    png_text: dict[str, str] = {}
    info = getattr(image, "info", None)
    if not isinstance(info, dict):
        return png_text
    skip_keys = {"icc_profile", "exif", "transparency", "gamma", "chromaticity", "dpi", "aspect", "srgb"}
    for key, val in info.items():
        k = str(key)
        if k.lower() in skip_keys:
            continue
        if isinstance(val, str):
            png_text[k[:128]] = val[:2048]
        elif isinstance(val, bytes):
            if len(val) <= 2048:
                decoded = val.decode("utf-8", errors="ignore").strip("\x00 ")
                if decoded:
                    png_text[k[:128]] = decoded[:2048]
    return png_text


def _decode_qr_barcodes(image: Any, image_path: Path | None = None) -> list[dict[str, str]]:
    """Decode QR codes and barcodes deterministically via pyzbar (with zbarimg CLI fallback)."""
    codes: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    try:
        from pyzbar.pyzbar import decode as pyzbar_decode

        results = pyzbar_decode(image)
        for item in results[:50]:
            sym_type = str(getattr(item, "type", "UNKNOWN"))
            raw_data = getattr(item, "data", b"")
            text = raw_data.decode("utf-8", errors="replace") if isinstance(raw_data, bytes) else str(raw_data)
            key = (sym_type, text)
            if text and key not in seen:
                seen.add(key)
                codes.append({"type": sym_type, "data": text[:2048]})
        return codes
    except Exception:
        pass

    if shutil.which("zbarimg"):
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                target = Path(tmp_dir) / "qr.png"
                (image if image.mode in {"1", "L", "RGB", "RGBA"} else image.convert("RGB")).save(target)
                proc = subprocess.run(
                    ["zbarimg", "--quiet", str(target)],
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
            if proc.returncode in (0, 4):
                for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
                    if ":" in line:
                        sym_type, data = line.split(":", 1)
                        key = (sym_type.strip(), data.strip())
                        if key[1] and key not in seen:
                            seen.add(key)
                            codes.append({"type": key[0], "data": key[1][:2048]})
        except Exception:
            pass
    return codes[:50]


def run_tesseract_tsv(image: Any, options: dict[str, Any]) -> dict[str, Any]:
    """Run Tesseract OCR in TSV mode and compute word_count, mean_confidence, text_area_ratio."""
    if not shutil.which("tesseract"):
        return {
            "available": False,
            "word_count": 0,
            "mean_confidence": None,
            "text_area_ratio": 0.0,
            "extracted_text": "",
            "error": "tesseract_unavailable",
        }

    ocr_languages = str(options.get("ocr_languages") or "eng")
    timeout = max(1, int(options.get("timeout", 60)) - 5)

    with tempfile.TemporaryDirectory() as tmp_dir:
        target = Path(tmp_dir) / "ocr_input.png"
        rgb = image if image.mode in {"1", "L", "RGB", "RGBA"} else image.convert("RGB")
        rgb.save(target)
        proc = subprocess.run(
            ["tesseract", str(target), "stdout", "-l", ocr_languages, "tsv"],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        # Fallback to English if configured language pack isn't installed
        if proc.returncode != 0 and ocr_languages != "eng":
            proc = subprocess.run(
                ["tesseract", str(target), "stdout", "-l", "eng", "tsv"],
                capture_output=True,
                timeout=timeout,
                check=False,
            )

    if proc.returncode != 0:
        return {
            "available": True,
            "word_count": 0,
            "mean_confidence": None,
            "text_area_ratio": 0.0,
            "extracted_text": "",
            "error": "tesseract_failed",
        }

    words: list[str] = []
    confidences: list[float] = []
    lines_map: dict[tuple[str, str, str], list[str]] = {}
    text_area = 0.0
    img_area = float(max(1, image.width * image.height))

    reader = csv.DictReader(io.StringIO(proc.stdout.decode("utf-8", errors="replace")), delimiter="\t")
    for row in reader:
        text = (row.get("text") or "").strip()
        try:
            conf = float(row.get("conf", -1))
        except (TypeError, ValueError):
            continue
        if not text or conf < 0:
            continue
        words.append(text)
        confidences.append(conf)
        line_key = (
            row.get("block_num") or "0",
            row.get("par_num") or "0",
            row.get("line_num") or "0",
        )
        lines_map.setdefault(line_key, []).append(text)
        try:
            w = max(0, int(row.get("width") or 0))
            h = max(0, int(row.get("height") or 0))
            text_area += w * h
        except (TypeError, ValueError):
            pass
        if len(words) >= 2000:
            break

    mean_conf = round(sum(confidences) / len(confidences), 2) if confidences else None
    area_ratio = round(min(1.0, text_area / img_area), 4)
    extracted_text = "\n".join(" ".join(line_words) for line_words in lines_map.values())[:20000]

    return {
        "available": True,
        "word_count": len(words),
        "mean_confidence": mean_conf,
        "text_area_ratio": area_ratio,
        "extracted_text": extracted_text,
        "error": None,
    }


def _compute_visual_metrics(image: Any) -> dict[str, Any]:
    """Compute fast deterministic pixel/color/edge statistics on a bounded thumbnail."""
    from PIL import Image

    w, h = image.width, image.height
    has_alpha = image.mode in {"RGBA", "LA", "PA"} or ("transparency" in getattr(image, "info", {}))

    # Downsample to <= 160px on the longest side for fast, deterministic stats
    scale = min(1.0, 160.0 / max(1, w, h))
    sw = max(2, int(round(w * scale)))
    sh = max(2, int(round(h * scale)))
    resampling = getattr(Image, "Resampling", Image).BILINEAR
    thumb = image.convert("RGB").resize((sw, sh), resampling)
    pixels = _get_pixels(thumb)
    total = max(1, len(pixels))

    white_count = 0
    dark_count = 0
    gray_count = 0
    buckets: Counter[tuple[int, int, int]] = Counter()
    luma = [0] * total

    for idx, (r, g, b) in enumerate(pixels):
        if r >= 235 and g >= 235 and b >= 235:
            white_count += 1
        if r <= 30 and g <= 30 and b <= 30:
            dark_count += 1
        if max(r, g, b) - min(r, g, b) <= 18:
            gray_count += 1
        buckets[(r >> 4, g >> 4, b >> 4)] += 1
        luma[idx] = (r * 77 + g * 150 + b * 29) >> 8

    # Edge density and axis-aligned edge ratio
    edge_pixels = 0
    axis_aligned = 0
    edge_total = max(1, (sw - 1) * (sh - 1))
    for y in range(sh - 1):
        row_off = y * sw
        next_off = (y + 1) * sw
        for x in range(sw - 1):
            p = luma[row_off + x]
            gx = abs(p - luma[row_off + x + 1])
            gy = abs(p - luma[next_off + x])
            if gx > 28 or gy > 28:
                edge_pixels += 1
                if (gx > 28 and gy <= 8) or (gy > 28 and gx <= 8):
                    axis_aligned += 1

    top_color_ratio = round(buckets.most_common(1)[0][1] / total, 4) if buckets else 0.0
    return {
        "width": w,
        "height": h,
        "aspect_ratio": round(w / max(1, h), 4),
        "has_alpha": has_alpha,
        "white_bg_ratio": round(white_count / total, 4),
        "dark_bg_ratio": round(dark_count / total, 4),
        "near_grayscale_ratio": round(gray_count / total, 4),
        "unique_quantized_colors": len(buckets),
        "top_color_ratio": top_color_ratio,
        "edge_density": round(edge_pixels / edge_total, 4),
        "axis_aligned_edge_ratio": round(axis_aligned / max(1, edge_pixels), 4),
    }


def classify_image_subtype(
    *,
    fmt: str,
    metrics: dict[str, Any],
    exif: dict[str, Any],
    png_text: dict[str, str],
    ocr_word_count: int,
    text_area_ratio: float,
) -> tuple[str, dict[str, Any]]:
    """Classify image subtype deterministically from technical features and OCR density."""
    w = metrics["width"]
    h = metrics["height"]
    ar = metrics["aspect_ratio"]
    white_bg = metrics["white_bg_ratio"]
    dark_bg = metrics["dark_bg_ratio"]
    gray_ratio = metrics["near_grayscale_ratio"]
    unique_colors = metrics["unique_quantized_colors"]
    top_color = metrics["top_color_ratio"]
    edge_density = metrics["edge_density"]
    axis_ratio = metrics["axis_aligned_edge_ratio"]
    has_alpha = metrics["has_alpha"]

    has_camera_exif = any(k in exif for k in CAMERA_EXIF_KEYS)
    meta_blob = " ".join(
        [str(exif.get("Software", "")), str(exif.get("ImageDescription", "")), *png_text.values()]
    ).lower()
    has_screenshot_meta = any(kw in meta_blob for kw in SCREENSHOT_KEYWORDS)

    # Common screen/phone aspect ratios (landscape or portrait)
    screen_ratios = (16 / 9, 16 / 10, 4 / 3, 3 / 2, 19.5 / 9, 20 / 9, 9 / 16, 10 / 16, 9 / 19.5, 9 / 20)
    near_screen_ar = any(abs(ar - sr) <= 0.04 for sr in screen_ratios)

    reason = "fallback_unknown_visual"
    subtype = "unknown_visual"

    if (max(w, h) <= 128 or (w * h) <= 16384) and ocr_word_count < 3:
        subtype = "graphic_or_icon"
        reason = "small_dimensions_low_text"
    elif has_alpha and unique_colors <= 120 and ocr_word_count < 5:
        subtype = "graphic_or_icon"
        reason = "alpha_channel_limited_palette"
    elif has_camera_exif and not (white_bg >= 0.60 and ocr_word_count >= 25):
        subtype = "photo"
        reason = "camera_exif_present"
    elif white_bg >= 0.55 and gray_ratio >= 0.72 and (ocr_word_count >= 12 or text_area_ratio >= 0.025):
        subtype = "document_scan"
        reason = "high_white_bg_grayscale_with_text"
    elif has_screenshot_meta:
        subtype = "screenshot"
        reason = "screenshot_metadata_marker"
    elif (
        fmt == "png"
        and (top_color >= 0.22 or axis_ratio >= 0.55)
        and (ocr_word_count >= 3 or (near_screen_ar and w >= 320 and h >= 200))
    ):
        subtype = "screenshot"
        reason = "png_ui_flat_regions_and_edges"
    elif (white_bg >= 0.45 or dark_bg >= 0.45) and gray_ratio < 0.85 and edge_density >= 0.03 and unique_colors < 450:
        subtype = "chart_or_whiteboard"
        reason = "uniform_bg_colored_strokes_and_edges"
    elif unique_colors >= 280 and top_color < 0.18 and white_bg < 0.45 and ocr_word_count < 25:
        subtype = "photo"
        reason = "rich_continuous_color_distribution"
    elif white_bg >= 0.60 and ocr_word_count >= 3:
        subtype = "document_scan"
        reason = "dominant_white_background_with_text"
    elif (top_color >= 0.35 or axis_ratio >= 0.65) and ocr_word_count >= 5:
        subtype = "screenshot"
        reason = "flat_background_with_axis_aligned_ui_edges"
    elif unique_colors <= 64 and ocr_word_count == 0:
        subtype = "graphic_or_icon"
        reason = "flat_limited_palette_no_text"

    evidence = {
        "subtype": subtype,
        "subtype_reason": reason,
        "has_camera_exif": has_camera_exif,
        "has_screenshot_metadata": has_screenshot_meta,
        "near_screen_aspect_ratio": near_screen_ar,
        "metrics": metrics,
        "ocr_word_count": ocr_word_count,
        "text_area_ratio": text_area_ratio,
    }
    return subtype, evidence


class ImageExtractor:
    """Deterministic model-free image feature & OCR extractor."""

    name = "image"

    def can_handle(self, detected_type: str, category: str) -> bool:
        return detected_type in IMAGE_TYPES or category == "image"

    def extract(
        self,
        path: Path,
        options: dict[str, Any],
        *,
        detected_type: str,
        reverse_info: dict[str, Any] | None = None,
    ) -> ExtractionBundle:
        from PIL import Image

        with Image.open(path) as img:
            fmt = (img.format or detected_type or "image").lower()
            if fmt == "jpg":
                fmt = "jpeg"
            exif = _extract_exif(img)
            png_text = _extract_png_text(img)
            phash = compute_phash(img)
            dhash = compute_dhash(img)
            qr_codes = _decode_qr_barcodes(img, path)
            metrics = _compute_visual_metrics(img)
            ocr = run_tesseract_tsv(img, options)
            frames = int(getattr(img, "n_frames", 1))
            mode = str(img.mode)

        subtype, subtype_evidence = classify_image_subtype(
            fmt=fmt,
            metrics=metrics,
            exif=exif,
            png_text=png_text,
            ocr_word_count=ocr["word_count"],
            text_area_ratio=ocr["text_area_ratio"],
        )

        quality_flags: list[str] = []
        if not ocr["available"]:
            quality_flags.append("ocr_unavailable")
        elif ocr["word_count"] == 0:
            quality_flags.append("visual_only_no_text")
        elif ocr["mean_confidence"] is not None and ocr["mean_confidence"] < 60:
            quality_flags.append("low_ocr_confidence")
        if qr_codes:
            quality_flags.append("qr_code_detected")

        metadata = {
            "width": metrics["width"],
            "height": metrics["height"],
            "mode": mode,
            "format": fmt,
            "frames": frames,
            "phash": phash,
            "dhash": dhash,
            "subtype": subtype,
            "exif": exif,
            "png_text": png_text,
            "qr_codes": qr_codes,
            "ocr_word_count": ocr["word_count"],
            "ocr_mean_confidence": ocr["mean_confidence"],
            "text_area_ratio": ocr["text_area_ratio"],
            "visual_metrics": metrics,
        }

        structured_preview = {
            "kind": "image",
            "width": metrics["width"],
            "height": metrics["height"],
            "mode": mode,
            "format": fmt,
            "subtype": subtype,
            "phash": phash,
            "dhash": dhash,
            "exif": exif,
            "png_text": png_text,
            "qr_codes": qr_codes,
            "ocr": {
                "word_count": ocr["word_count"],
                "mean_confidence": ocr["mean_confidence"],
                "text_area_ratio": ocr["text_area_ratio"],
                "text": ocr["extracted_text"],
            },
            "visual_metrics": metrics,
        }

        return ExtractionBundle(
            detected_type=fmt,
            category="image",
            sub_type=subtype,
            reverse=reverse_info or make_reverse_info(mime_type=f"image/{fmt}", extension=fmt),
            metadata=metadata,
            extracted_text=ocr["extracted_text"],
            structured_preview=structured_preview,
            quality_flags=quality_flags,
            evidence={
                **subtype_evidence,
                "phash": phash,
                "dhash": dhash,
                "qr_count": len(qr_codes),
                "exif_keys": sorted(exif.keys())[:32],
                "png_text_keys": sorted(png_text.keys())[:32],
            },
        )
