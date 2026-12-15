"""Dual-track finalized export: Draft 2020-12 JSONL/JSON manifests and non-destructive restored ZIP packages."""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXPORT_SCHEMA_VERSION = "1.0.0"
DRAFT_2020_12_URI = "https://json-schema.org/draft/2020-12/schema"

REAL_EXTENSION_BY_TYPE: dict[str, str] = {
    "png": "png",
    "jpeg": "jpg",
    "jpg": "jpg",
    "gif": "gif",
    "webp": "webp",
    "bmp": "bmp",
    "tiff": "tif",
    "pillow_image": "png",
    "pdf": "pdf",
    "docx": "docx",
    "xlsx": "xlsx",
    "pptx": "pptx",
    "odf": "odt",
    "odt": "odt",
    "epub": "epub",
    "rtf": "rtf",
    "json": "json",
    "jsonl": "jsonl",
    "csv": "csv",
    "tsv": "tsv",
    "table": "csv",
    "text": "txt",
    "html": "html",
    "xml": "xml",
    "mp3": "mp3",
    "wav": "wav",
    "ogg": "ogg",
    "flac": "flac",
    "mp4": "mp4",
    "webm": "webm",
    "matroska": "mkv",
    "avi": "avi",
    "flv": "flv",
    "zip": "zip",
    "tar": "tar",
    "gzip": "gz",
    "bzip2": "bz2",
    "xz": "xz",
    "zlib": "zlib",
    "7z": "7z",
    "rar": "rar",
    "sqlite": "sqlite",
    "parquet": "parquet",
    "npy": "npy",
    "hdf5": "h5",
}

CATEGORY_BY_TYPE: dict[str, str] = {
    "docx": "word",
    "rtf": "word",
    "odf": "word",
    "odt": "word",
    "xlsx": "excel",
    "pptx": "ppt",
    "pdf": "pdf",
    "png": "image",
    "jpeg": "image",
    "jpg": "image",
    "gif": "image",
    "webp": "image",
    "bmp": "image",
    "tiff": "image",
    "pillow_image": "image",
    "json": "json",
    "jsonl": "json",
    "csv": "table",
    "tsv": "table",
    "table": "table",
    "text": "text",
    "html": "text",
    "xml": "text",
    "epub": "word",
    "mp3": "media",
    "wav": "media",
    "ogg": "media",
    "flac": "media",
    "mp4": "media",
    "webm": "media",
    "matroska": "media",
    "avi": "media",
    "flv": "media",
    "zip": "archive",
    "tar": "archive",
    "gzip": "archive",
    "bzip2": "archive",
    "xz": "archive",
    "zlib": "archive",
    "7z": "archive",
    "rar": "archive",
    "sqlite": "database",
    "parquet": "scientific",
    "npy": "scientific",
    "hdf5": "scientific",
}

_NULL_CODES = frozenset({"", "none", "null", "nil", "unclassified", "unclassifiable", "unknown", "pending"})


def _sanitize_segment(value: str | None, fallback: str, max_len: int = 64, allow_unicode: bool = False) -> str:
    text = (value or "").strip()
    if not text:
        return fallback
    pattern = r"[^\w\-]+" if allow_unicode else r"[^A-Za-z0-9_\-]+"
    cleaned = re.sub(pattern, "_", text)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._")
    return (cleaned[:max_len].strip("._") or fallback)


def _sanitize_extension(ext: str | None, fallback: str = "bin") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "", (ext or "").lower().lstrip("."))
    return cleaned[:16] or fallback


def _code_from_value(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        candidate = value.strip()
        return None if candidate.lower() in _NULL_CODES else candidate
    if isinstance(value, dict):
        if "primary" in value:
            primary = value.get("primary")
            if isinstance(primary, dict):
                return _code_from_value(primary.get("code") or primary.get("value"))
            return _code_from_value(primary)
        if "code" in value:
            return _code_from_value(value.get("code"))
        if "subtype" in value:
            return _code_from_value(value.get("subtype"))
        if "detected_type" in value:
            return _code_from_value(value.get("detected_type"))
        for list_key in ("topics", "tasks"):
            entries = value.get(list_key)
            if isinstance(entries, list) and entries:
                return _code_from_value(entries[0])
        return None
    if isinstance(value, list) and value:
        return _code_from_value(value[0])
    return None


def extract_final_code(clause: dict | None) -> str | None:
    """Resolve finalized taxonomy code from a clause and its active human review."""
    if not clause:
        return None
    review = clause.get("active_review") or clause.get("review")
    if isinstance(review, dict) and review.get("decision"):
        decision = review["decision"]
        if decision == "unclassifiable":
            return None
        if decision == "overridden":
            final_val = review.get("final_value")
            if final_val is None and "final_value_json" in review and review["final_value_json"] is not None:
                try:
                    final_val = json.loads(review["final_value_json"])
                except (TypeError, ValueError):
                    final_val = review["final_value_json"]
            code = _code_from_value(final_val)
            if code is not None:
                return code
            return _code_from_value(clause.get("effective_value"))
        if decision == "approved":
            final_val = review.get("final_value")
            if final_val is not None:
                code = _code_from_value(final_val)
                if code is not None:
                    return code
            eff = _code_from_value(clause.get("effective_value"))
            return eff if eff is not None else _code_from_value(clause.get("value"))
    if clause.get("certainty") == "certain":
        eff = _code_from_value(clause.get("effective_value"))
        return eff if eff is not None else _code_from_value(clause.get("value"))
    return None


def is_review_complete(clauses: list[dict]) -> bool:
    """True when clauses exist and all non-certain clauses have an active human review decision."""
    if not clauses:
        return False
    for clause in clauses:
        certainty = clause.get("certainty")
        review = clause.get("active_review") or clause.get("review")
        has_review = isinstance(review, dict) and bool(review.get("decision"))
        if certainty in {"uncertain", "conflicting", "unsupported"} and not has_review:
            return False
    return True


def _format_clause_bundle(target_type: str, target_id: str, clauses: list[dict]) -> dict:
    try:
        from .clauses import format_clause_bundle
        bundle = format_clause_bundle(target_type, target_id, clauses)
        if isinstance(bundle, dict):
            bundle.setdefault("$schema", DRAFT_2020_12_URI)
            bundle.setdefault("schema_version", EXPORT_SCHEMA_VERSION)
            return bundle
    except Exception:
        pass

    universal = [c for c in clauses if c.get("clause_group") == "universal"]
    type_specific = [c for c in clauses if c.get("clause_group") == "type_specific"]
    needs_review = not is_review_complete(clauses) if clauses else True
    by_certainty = Counter(c.get("certainty", "uncertain") for c in clauses)
    reviewed_count = sum(
        1 for c in clauses if isinstance(c.get("active_review") or c.get("review"), dict)
        and (c.get("active_review") or c.get("review") or {}).get("decision")
    )
    return {
        "$schema": DRAFT_2020_12_URI,
        "schema_version": EXPORT_SCHEMA_VERSION,
        "target_type": target_type,
        "target_id": target_id,
        "needs_review": needs_review,
        "summary": {
            "total": len(clauses),
            "reviewed": reviewed_count,
            "pending_review": sum(
                1 for c in clauses
                if c.get("certainty") in {"uncertain", "conflicting", "unsupported"}
                and not (isinstance(c.get("active_review") or c.get("review"), dict)
                         and (c.get("active_review") or c.get("review") or {}).get("decision"))
            ),
            "by_certainty": dict(by_certainty),
        },
        "universal": universal,
        "type_specific": type_specific,
        "clauses": clauses,
    }


def _digest_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _try_ensure_reverse(raw_path: Path, reverse_cache_dir: Path, sha256: str | None) -> dict | None:
    try:
        from .extractors.reverse import ensure_reversed_file
        return ensure_reversed_file(raw_path, reverse_cache_dir, sha256=sha256)
    except Exception:
        return None


def _resolve_file_type_and_payload(
    entry: dict,
    storage: Any,
    clause_map: dict[str, dict],
) -> tuple[str, str, str, dict, Path | None, bool]:
    """Determine (real_type, real_category, real_ext, reverse_chain, payload_path, is_reversed_bytes)."""
    file_id = entry["id"]
    sha256 = entry.get("sha256") or entry.get("source_sha256") or ""
    raw_path = storage.raw_path(file_id)
    raw_exists = raw_path.is_file()
    reverse_cache_dir = getattr(storage.settings, "reverse_cache_dir", None)

    analysis = entry.get("analysis") if isinstance(entry.get("analysis"), dict) else {}
    workbench = entry.get("workbench") if isinstance(entry.get("workbench"), dict) else (
        analysis.get("workbench") if isinstance(analysis.get("workbench"), dict) else {}
    )
    reverse_info = entry.get("reverse") if isinstance(entry.get("reverse"), dict) else (
        workbench.get("reverse") if isinstance(workbench.get("reverse"), dict) else {}
    )

    # Check if reverse needs on-demand materialization or inspection
    cached_candidate: Path | None = None
    if reverse_info.get("cache_path"):
        candidate = Path(str(reverse_info["cache_path"]))
        if candidate.is_file():
            cached_candidate = candidate

    surface_detected = (entry.get("detected_type") or "unknown").lower()
    wb_detected = (
        entry.get("detected_real_type")
        or workbench.get("detected_type")
        or entry.get("final_real_type")
        or analysis.get("format")
        or ""
    ).lower()

    needs_reverse_probe = (
        raw_exists
        and reverse_cache_dir is not None
        and cached_candidate is None
        and (
            bool(reverse_info.get("applied"))
            or surface_detected in {"unknown", "gzip", "bzip2", "xz", "zlib", "zip"}
            or not wb_detected
        )
    )
    if needs_reverse_probe:
        ensured = _try_ensure_reverse(raw_path, Path(reverse_cache_dir), sha256)
        if isinstance(ensured, dict):
            if not reverse_info or ensured.get("applied") or ensured.get("cache_path"):
                reverse_info = {**reverse_info, **ensured}
            if ensured.get("cache_path"):
                cand = Path(str(ensured["cache_path"]))
                if cand.is_file():
                    cached_candidate = cand
            if not wb_detected and ensured.get("detected_type"):
                wb_detected = str(ensured["detected_type"]).lower()

    # Also check deterministic reverse_cache_path helper if reverse was applied
    if cached_candidate is None and reverse_info.get("applied") and sha256 and hasattr(storage, "reverse_cache_path"):
        rev_ext = reverse_info.get("extension") or REAL_EXTENSION_BY_TYPE.get(wb_detected, "")
        if rev_ext:
            cand = storage.reverse_cache_path(sha256, str(rev_ext).lstrip("."))
            if cand.is_file():
                cached_candidate = cand

    # Check source.file_type clause (especially if human-overridden)
    ft_clause = clause_map.get("source.file_type")
    overridden_type = None
    overridden_category = None
    if ft_clause:
        review = ft_clause.get("active_review") or ft_clause.get("review")
        eff = ft_clause.get("effective_value") if ft_clause.get("effective_value") is not None else ft_clause.get("value")
        if isinstance(review, dict) and review.get("decision") == "overridden":
            overridden_type = _code_from_value(review.get("final_value") if review.get("final_value") is not None else eff)
            if isinstance(eff, dict) and eff.get("category"):
                overridden_category = str(eff["category"]).lower()
        elif isinstance(eff, dict):
            if not wb_detected and eff.get("detected_type"):
                wb_detected = str(eff["detected_type"]).lower()
            if eff.get("category") and not workbench.get("category"):
                overridden_category = str(eff["category"]).lower()

    real_type = (overridden_type or wb_detected or surface_detected or "unknown").lower()
    if real_type == "table":
        delimiter = (analysis.get("metadata") or {}).get("delimiter")
        if delimiter == "\t":
            real_type = "tsv"
        elif delimiter == ",":
            real_type = "csv"

    real_category = (
        overridden_category
        or (str(workbench["category"]).lower() if workbench.get("category") else None)
        or CATEGORY_BY_TYPE.get(real_type)
        or "binary"
    )

    rev_ext = str(reverse_info.get("extension") or "").lstrip(".").lower()
    if real_type in REAL_EXTENSION_BY_TYPE:
        real_ext = REAL_EXTENSION_BY_TYPE[real_type]
    elif rev_ext:
        real_ext = _sanitize_extension(rev_ext, "bin")
    else:
        orig_suffix = Path(entry.get("original_name") or "").suffix.lstrip(".").lower()
        real_ext = _sanitize_extension(orig_suffix if orig_suffix and orig_suffix != "dat" else "bin", "bin")

    applied = bool(reverse_info.get("applied") or cached_candidate is not None)
    steps = list(reverse_info.get("steps") or [])
    status = str(
        reverse_info.get("status")
        or ("restored" if applied else ("container_identified" if real_type != surface_detected else "original"))
    )
    reverse_chain = {
        "applied": applied,
        "status": status,
        "steps": steps,
        "mime_type": reverse_info.get("mime_type") or entry.get("mime_type"),
        "extension": real_ext,
    }

    if cached_candidate is not None and cached_candidate.is_file():
        return real_type, real_category, real_ext, reverse_chain, cached_candidate, True
    if raw_exists:
        return real_type, real_category, real_ext, reverse_chain, raw_path, False
    return real_type, real_category, real_ext, reverse_chain, None, False


def _load_raw_entries(storage: Any, policy_key: str | None, include_memories: bool) -> list[dict]:
    if hasattr(storage, "iter_finalized_records"):
        return list(storage.iter_finalized_records(policy_key=policy_key, include_memories=include_memories))

    # Fallback direct query if iter_finalized_records is not present
    entries: list[dict] = []
    with storage.connect() as connection:
        files = connection.execute("SELECT * FROM files ORDER BY created_at ASC, id ASC").fetchall()
        for frow in files:
            fdict = dict(frow)
            analysis = None
            if policy_key:
                arow = connection.execute(
                    "SELECT result FROM analyses WHERE sha256 = ? AND policy_key = ?",
                    (fdict["sha256"], policy_key),
                ).fetchone()
                if arow:
                    analysis = json.loads(arow[0])
            clauses = storage.get_target_clauses("file", fdict["id"]) if hasattr(storage, "get_target_clauses") else []
            entries.append({
                "record_type": "file",
                **fdict,
                "analysis": analysis,
                "clauses": clauses,
            })
            if include_memories:
                mrows = connection.execute(
                    "SELECT * FROM memory_items WHERE parent_file_id = ? ORDER BY item_index ASC",
                    (fdict["id"],),
                ).fetchall()
                for mrow in mrows:
                    mdict = dict(mrow)
                    mclauses = (
                        storage.get_target_clauses("memory_item", mdict["id"])
                        if hasattr(storage, "get_target_clauses")
                        else []
                    )
                    entries.append({
                        "record_type": "memory_item",
                        **mdict,
                        "parent_original_name": fdict["original_name"],
                        "parent_sha256": fdict["sha256"],
                        "clauses": mclauses,
                    })
    return entries


def _build_prepared_entries(
    storage: Any,
    *,
    policy_key: str | None = None,
    include_memories: bool = True,
) -> list[tuple[dict, dict | None]]:
    """Build (manifest_record, file_package_meta_or_None) pairs."""
    raw_entries = _load_raw_entries(storage, policy_key, include_memories)
    prepared: list[tuple[dict, dict | None]] = []

    for entry in raw_entries:
        record_type = entry.get("record_type") or ("memory_item" if entry.get("parent_file_id") else "file")
        target_id = entry["id"]
        clauses = entry.get("clauses")
        if clauses is None and hasattr(storage, "get_target_clauses"):
            clauses = storage.get_target_clauses(record_type, target_id)
        clauses = list(clauses or [])
        clause_map = {c.get("clause_key"): c for c in clauses if isinstance(c, dict) and c.get("clause_key")}
        clause_bundle = _format_clause_bundle(record_type, target_id, clauses)

        final_topic = extract_final_code(clause_map.get("topic.classification"))
        final_task = extract_final_code(clause_map.get("task.classification"))
        review_complete = is_review_complete(clauses)

        if record_type == "file":
            real_type, real_category, real_ext, reverse_chain, payload_path, used_reversed = (
                _resolve_file_type_and_payload(entry, storage, clause_map)
            )
            source_sha256 = entry.get("source_sha256") or entry.get("sha256") or ""
            original_name = entry.get("original_name") or "unnamed.dat"
            manifest_record = {
                "record_type": "file",
                "id": target_id,
                "parent_file_id": None,
                "original_name": original_name,
                "source_sha256": source_sha256,
                "detected_real_type": real_type,
                "category": real_category,
                "reverse_chain": reverse_chain,
                "clause_bundle": clause_bundle,
                "final_topic": final_topic,
                "final_task": final_task,
                "review_complete": review_complete,
            }
            pkg_meta = {
                "file_id": target_id,
                "original_name": original_name,
                "source_sha256": source_sha256,
                "detected_real_type": real_type,
                "real_category": real_category,
                "real_ext": real_ext,
                "payload_path": payload_path,
                "used_reversed": used_reversed,
                "final_topic": final_topic,
                "final_task": final_task,
                "review_complete": review_complete,
            }
            prepared.append((manifest_record, pkg_meta))
        else:
            parent_file_id = entry.get("parent_file_id")
            parent_name = entry.get("parent_original_name") or entry.get("original_name") or "memory.json"
            item_index = entry.get("item_index", 0)
            title = entry.get("title") or f"{parent_name}#{item_index}"
            source_format = entry.get("source_format") or entry.get("detected_real_type") or "json_memory"
            source_sha256 = (
                entry.get("content_sha256")
                or entry.get("source_sha256")
                or entry.get("parent_sha256")
                or ""
            )
            reverse_chain = entry.get("reverse_chain") or entry.get("reverse") or {
                "applied": False,
                "status": "split_memory_item",
                "steps": [f"json_split:{source_format}[{item_index}]"],
                "mime_type": "application/json",
                "extension": "json",
            }
            manifest_record = {
                "record_type": "memory_item",
                "id": target_id,
                "parent_file_id": parent_file_id,
                "item_index": item_index,
                "original_name": title,
                "parent_original_name": parent_name,
                "source_sha256": source_sha256,
                "parent_source_sha256": entry.get("parent_sha256") or entry.get("parent_source_sha256"),
                "detected_real_type": source_format,
                "category": "json",
                "reverse_chain": reverse_chain,
                "clause_bundle": clause_bundle,
                "final_topic": final_topic,
                "final_task": final_task,
                "review_complete": review_complete,
            }
            prepared.append((manifest_record, None))

    return prepared


def build_manifest_records(
    storage: Any,
    *,
    policy_key: str | None = None,
    include_memories: bool = True,
) -> list[dict]:
    """Return finalized manifest records for files (and optionally split memory items)."""
    return [
        record
        for record, _ in _build_prepared_entries(
            storage, policy_key=policy_key, include_memories=include_memories
        )
    ]


def build_manifest_jsonl(
    storage: Any,
    *,
    policy_key: str | None = None,
    include_memories: bool = True,
) -> str:
    """Serialize finalized manifest records as UTF-8 JSON Lines (JSONL)."""
    records = build_manifest_records(storage, policy_key=policy_key, include_memories=include_memories)
    if not records:
        return ""
    return "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n"


def build_manifest_json(
    storage: Any,
    *,
    policy_key: str | None = None,
    include_memories: bool = True,
) -> dict:
    """Build structured JSON manifest envelope with summary statistics and finalized records."""
    records = build_manifest_records(storage, policy_key=policy_key, include_memories=include_memories)
    file_records = [r for r in records if r["record_type"] == "file"]
    memory_records = [r for r in records if r["record_type"] == "memory_item"]
    by_topic = Counter((r["final_topic"] or "unclassified") for r in records)
    return {
        "$schema": DRAFT_2020_12_URI,
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "include_memories": include_memories,
        "total": len(records),
        "summary": {
            "total_records": len(records),
            "file_count": len(file_records),
            "memory_item_count": len(memory_records),
            "review_complete_count": sum(1 for r in records if r["review_complete"]),
            "review_pending_count": sum(1 for r in records if not r["review_complete"]),
            "by_topic": dict(by_topic),
        },
        "records": records,
    }


def build_restored_package_zip(
    storage: Any,
    destination: Path | io.BytesIO | None = None,
    *,
    policy_key: str | None = None,
    include_memories: bool = True,
) -> bytes | Path:
    """Create a non-destructive ZIP package with manifest.jsonl, summary.json, and restored files.

    Restored files are placed under:
        files/<final_topic_or_unclassified>/<real_category>/<safe_stem>_<short_id>.<real_ext>
    Bytes are streamed from reverse_cache (if reversed) or raw_path (if original), NEVER modifying upload_dir.
    """
    prepared = _build_prepared_entries(storage, policy_key=policy_key, include_memories=include_memories)
    records = [rec for rec, _ in prepared]
    manifest_jsonl = (
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n"
        if records
        else ""
    )

    buffer: io.BytesIO | None = None
    target_zip: Path | io.BytesIO
    if destination is None:
        buffer = io.BytesIO()
        target_zip = buffer
    else:
        target_zip = destination

    packaged_files: list[dict] = []
    missing_originals: list[str] = []
    by_topic: Counter[str] = Counter()
    by_category: Counter[str] = Counter()
    used_arcnames: set[str] = set()

    with zipfile.ZipFile(target_zip, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.jsonl", manifest_jsonl.encode("utf-8"))

        for record, pkg_meta in prepared:
            by_topic[record["final_topic"] or "unclassified"] += 1
            if pkg_meta is None:
                continue

            payload_path: Path | None = pkg_meta["payload_path"]
            if payload_path is None or not payload_path.is_file():
                missing_originals.append(pkg_meta["file_id"])
                continue

            topic_folder = _sanitize_segment(pkg_meta["final_topic"], "unclassified", max_len=64, allow_unicode=False)
            category_folder = _sanitize_segment(pkg_meta["real_category"], "binary", max_len=32, allow_unicode=False)
            raw_stem = Path(pkg_meta["original_name"]).stem or "file"
            safe_stem = _sanitize_segment(raw_stem, "file", max_len=80, allow_unicode=True)
            short_id = _sanitize_segment(pkg_meta["file_id"].split("-", 1)[0][:8], "item", max_len=16)
            real_ext = _sanitize_extension(pkg_meta["real_ext"], "bin")

            arcname = f"files/{topic_folder}/{category_folder}/{safe_stem}_{short_id}.{real_ext}"
            if arcname in used_arcnames:
                suffix_num = 2
                while f"files/{topic_folder}/{category_folder}/{safe_stem}_{short_id}_{suffix_num}.{real_ext}" in used_arcnames:
                    suffix_num += 1
                arcname = f"files/{topic_folder}/{category_folder}/{safe_stem}_{short_id}_{suffix_num}.{real_ext}"
            used_arcnames.add(arcname)

            exported_digest = hashlib.sha256()
            exported_bytes = 0
            with payload_path.open("rb") as src, archive.open(arcname, "w") as dst:
                while chunk := src.read(65536):
                    dst.write(chunk)
                    exported_digest.update(chunk)
                    exported_bytes += len(chunk)

            by_category[category_folder] += 1
            packaged_files.append({
                "file_id": pkg_meta["file_id"],
                "original_name": pkg_meta["original_name"],
                "archive_path": arcname,
                "detected_real_type": pkg_meta["detected_real_type"],
                "category": category_folder,
                "reversed": bool(pkg_meta["used_reversed"]),
                "source_sha256": pkg_meta["source_sha256"],
                "exported_sha256": exported_digest.hexdigest(),
                "exported_bytes": exported_bytes,
                "final_topic": pkg_meta["final_topic"],
                "final_task": pkg_meta["final_task"],
                "review_complete": pkg_meta["review_complete"],
            })

        summary = {
            "schema_version": EXPORT_SCHEMA_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "include_memories": include_memories,
            "total_records": len(records),
            "file_count": sum(1 for r in records if r["record_type"] == "file"),
            "memory_item_count": sum(1 for r in records if r["record_type"] == "memory_item"),
            "restored_files_packaged": len(packaged_files),
            "reversed_files_count": sum(1 for f in packaged_files if f["reversed"]),
            "missing_originals": missing_originals,
            "review_complete_count": sum(1 for r in records if r["review_complete"]),
            "review_pending_count": sum(1 for r in records if not r["review_complete"]),
            "by_topic": dict(by_topic),
            "by_category": dict(by_category),
            "files": packaged_files,
        }
        archive.writestr("summary.json", (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    if buffer is not None:
        return buffer.getvalue()
    assert isinstance(destination, Path)
    return destination
