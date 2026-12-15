"""Deterministic audio/video technical metadata extractor via ffprobe."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .base import ExtractionBundle, make_reverse_info, mime_and_extension_for_type, sanitize_json_value

MEDIA_TYPES = frozenset({
    "mp3",
    "mp4",
    "m4a",
    "wav",
    "ogg",
    "flac",
    "matroska",
    "mkv",
    "webm",
    "flv",
    "avi",
})


def _safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
        return round(num, 3)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class MediaExtractor:
    """Extracts audio/video container and stream metadata via local ffprobe."""

    name = "media"

    def can_handle(self, detected_type: str, category: str) -> bool:
        return detected_type in MEDIA_TYPES or category == "media"

    def extract(
        self,
        path: Path,
        options: dict[str, Any],
        *,
        detected_type: str,
        reverse_info: dict[str, Any] | None = None,
    ) -> ExtractionBundle:
        fmt = detected_type.lower()
        mime_default, ext_default = mime_and_extension_for_type(fmt)
        rev = reverse_info or make_reverse_info(mime_type=mime_default, extension=ext_default)
        quality_flags: list[str] = []

        if not shutil.which("ffprobe"):
            quality_flags.append("ffprobe_unavailable")
            return ExtractionBundle(
                detected_type=fmt,
                category="media",
                sub_type="media",
                reverse=rev,
                metadata={"container": fmt, "duration_sec": None, "streams": []},
                extracted_text="",
                structured_preview={
                    "kind": "media",
                    "media_kind": "media",
                    "container": fmt,
                    "duration_sec": None,
                    "streams": [],
                },
                quality_flags=quality_flags,
                evidence={"ffprobe_available": False},
            )

        timeout = max(1, int(options.get("timeout", 60)) - 5)
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            quality_flags.append("ffprobe_parse_error")
            return ExtractionBundle(
                detected_type=fmt,
                category="media",
                sub_type="media",
                reverse=rev,
                metadata={"container": fmt, "duration_sec": None, "streams": []},
                extracted_text="",
                structured_preview={
                    "kind": "media",
                    "media_kind": "media",
                    "container": fmt,
                    "duration_sec": None,
                    "streams": [],
                },
                quality_flags=quality_flags,
                evidence={"ffprobe_returncode": proc.returncode},
            )

        raw = json.loads(proc.stdout.decode("utf-8", errors="replace"))
        fmt_obj = raw.get("format") or {}
        fmt_obj.pop("filename", None)
        raw_streams = raw.get("streams") or []

        normalized_streams: list[dict[str, Any]] = []
        has_video = False
        has_audio = False

        for idx, st in enumerate(raw_streams[:32]):
            codec_type = str(st.get("codec_type") or "unknown")
            disp = st.get("disposition") or {}
            is_attached_pic = bool(disp.get("attached_pic"))
            if codec_type == "video" and not is_attached_pic:
                has_video = True
            elif codec_type == "audio":
                has_audio = True

            normalized_streams.append(
                {
                    "index": _safe_int(st.get("index")) if st.get("index") is not None else idx,
                    "codec_type": codec_type,
                    "codec_name": st.get("codec_name"),
                    "codec_long_name": st.get("codec_long_name"),
                    "width": _safe_int(st.get("width")),
                    "height": _safe_int(st.get("height")),
                    "pix_fmt": st.get("pix_fmt"),
                    "sample_rate": _safe_int(st.get("sample_rate")),
                    "channels": _safe_int(st.get("channels")),
                    "bit_rate": _safe_int(st.get("bit_rate")),
                    "duration_sec": _safe_float(st.get("duration")),
                    "attached_pic": is_attached_pic,
                }
            )

        duration_sec = _safe_float(fmt_obj.get("duration"))
        container = str(fmt_obj.get("format_name") or fmt)
        bit_rate = _safe_int(fmt_obj.get("bit_rate"))
        size_bytes = _safe_int(fmt_obj.get("size"))
        tags = sanitize_json_value(fmt_obj.get("tags") or {}, max_str=512)

        media_kind = "video" if has_video else ("audio" if has_audio else "media")
        quality_flags.append("media_no_transcript")

        metadata = {
            "media_kind": media_kind,
            "container": container,
            "duration_sec": duration_sec,
            "bit_rate": bit_rate,
            "size_bytes": size_bytes,
            "stream_count": len(normalized_streams),
            "streams": normalized_streams,
            "tags": tags,
        }

        return ExtractionBundle(
            detected_type=fmt,
            category="media",
            sub_type=media_kind,
            reverse=rev,
            metadata=metadata,
            extracted_text="",
            structured_preview={
                "kind": "media",
                "media_kind": media_kind,
                "container": container,
                "duration_sec": duration_sec,
                "bit_rate": bit_rate,
                "streams": normalized_streams,
                "tags": tags,
            },
            quality_flags=quality_flags,
            evidence={
                "media_kind": media_kind,
                "container": container,
                "duration_sec": duration_sec,
                "stream_count": len(normalized_streams),
            },
        )
