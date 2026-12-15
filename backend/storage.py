"""SQLite metadata and private UUID-named raw files."""

import hashlib
import json
import logging
import os
import re
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

from .config import Settings
from .inspection import inspect_file

logger = logging.getLogger(__name__)
FIELDS = ("id", "original_name", "extension", "file_size", "mime_type", "encoding",
          "magic_bytes", "printable_ratio", "sample_bytes", "detected_type", "confidence",
          "status", "created_at", "error_message", "sha256")
TOPIC_STATUS = "COALESCE(json_extract(a.result, '$.classification.status'), 'pending')"
TOPIC_ENTRIES = "json_extract(a.result, '$.classification.topics')"
TOPIC_STATUS_FILTERS = {"pending": "pending", "unclassified": "insufficient_evidence", "unsupported": "unsupported"}
PENDING_CERTAINTIES = ("uncertain", "conflicting", "unsupported")
VALID_TARGET_TYPES = ("file", "memory_item")
VALID_DECISIONS = ("approved", "overridden", "unclassifiable")
VALID_OVERRIDE_AXES = ("topic", "task", "subtype")
VALID_OVERRIDE_STRENGTHS = ("strong", "support", "exclude")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_loads(raw: str | None, default=None):
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _json_dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _extract_scalar(value, keys: tuple[str, ...], default=None):
    if value is None:
        return default
    if isinstance(value, dict):
        for key in keys:
            if value.get(key) is not None:
                return value[key]
        return default
    return value


def _extract_codes(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        codes = []
        for item in value:
            if isinstance(item, str) and item:
                codes.append(item)
            elif isinstance(item, dict) and item.get("code"):
                codes.append(str(item["code"]))
        return codes
    if isinstance(value, dict):
        for key in ("codes", "topics", "tasks"):
            if key in value:
                return _extract_codes(value[key])
        if value.get("primary"):
            return _extract_codes(value["primary"])
        if value.get("code"):
            return [str(value["code"])]
    return []


def _compute_review_status(total_clauses: int, pending_count: int, reviewed_count: int) -> str:
    if total_clauses == 0:
        return "pending"
    if pending_count > 0:
        return "needs_review"
    if reviewed_count > 0:
        return "reviewed"
    return "certain"


def _format_review_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "clause_id": row["clause_id"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "clause_key": row["clause_key"],
        "decision": row["decision"],
        "final_value": _json_loads(row["final_value_json"], None),
        "reviewer_note": row["reviewer_note"],
        "batch_group_key": row["batch_group_key"],
        "reviewed_at": row["reviewed_at"],
        "superseded_by": row["superseded_by"],
    }


def _build_clause_dict(row: sqlite3.Row, reviews: list[dict]) -> dict:
    value = _json_loads(row["value_json"], None)
    evidence = _json_loads(row["evidence_json"], {})
    active_review = next((r for r in reviews if r["superseded_by"] is None), None)
    if active_review is not None:
        decision = active_review["decision"]
        if decision == "overridden":
            effective_value = active_review["final_value"]
        elif decision == "unclassifiable":
            effective_value = None
        else:
            effective_value = value
        effective_status = decision
    else:
        effective_value = value
        effective_status = "certain" if row["certainty"] == "certain" else "pending_review"
    return {
        "id": row["id"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "clause_key": row["clause_key"],
        "clause_group": row["clause_group"],
        "value": value,
        "certainty": row["certainty"],
        "rule_id": row["rule_id"],
        "rule_version": row["rule_version"],
        "evidence": evidence,
        "updated_at": row["updated_at"],
        "active_review": active_review,
        "review_history": reviews,
        "effective_value": effective_value,
        "effective_status": effective_status,
    }


def display_name(name: str | None) -> str:
    # This name is display metadata only, never a path component.
    name = (name or "unnamed").replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in name if not unicodedata.category(c).startswith("C"))[:255] or "unnamed"


def public_file(row: sqlite3.Row) -> dict:
    record = dict(row)
    if not record.get("mapped_name"):
        record.pop("source_filename", None)
        record.pop("mapped_name", None)
    return record


def public_summary(row: sqlite3.Row) -> dict:
    record = public_file(row)
    topics = json.loads(record.pop("topic_entries", None) or "[]")
    if "topic_status" in record:
        record["topic_codes"] = [topic["code"] for topic in topics] if record["topic_status"] == "classified" else []
    return record


class Storage:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.write_lock = Lock()

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.settings.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = FULL")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        self.settings.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings.upload_dir.mkdir(parents=True, exist_ok=True)
        self.settings.reverse_cache_dir.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            if connection.execute("PRAGMA user_version").fetchone()[0] > 4:
                raise RuntimeError("Database schema is newer than this application")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS files (
                    id TEXT PRIMARY KEY,
                    original_name TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    mime_type TEXT NOT NULL,
                    encoding TEXT,
                    magic_bytes TEXT NOT NULL,
                    printable_ratio REAL NOT NULL,
                    sample_bytes INTEGER NOT NULL,
                    detected_type TEXT NOT NULL,
                    confidence TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    error_message TEXT,
                    sha256 TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS files_created_at ON files(created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS files_sha256 ON files(sha256);
                CREATE TABLE IF NOT EXISTS file_names (
                    file_id TEXT PRIMARY KEY REFERENCES files(id),
                    source_filename TEXT NOT NULL, mapped_name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS batches (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'open'
                );
                CREATE TABLE IF NOT EXISTS batch_items (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id TEXT NOT NULL REFERENCES batches(id),
                    file_id TEXT REFERENCES files(id), rejection TEXT
                );
                CREATE INDEX IF NOT EXISTS batch_sequence ON batch_items(batch_id, sequence);
                CREATE TABLE IF NOT EXISTS jobs (
                    file_id TEXT PRIMARY KEY REFERENCES files(id),
                    state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
                    lease_until REAL NOT NULL DEFAULT 0, lease_token TEXT,
                    error_code TEXT, updated_at REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, lease_until);
                CREATE TABLE IF NOT EXISTS analyses (
                    sha256 TEXT NOT NULL, policy_key TEXT NOT NULL,
                    result TEXT NOT NULL, created_at TEXT NOT NULL,
                    PRIMARY KEY (sha256, policy_key)
                );
                CREATE TABLE IF NOT EXISTS memory_items (
                    id TEXT PRIMARY KEY,
                    parent_file_id TEXT NOT NULL REFERENCES files(id),
                    item_index INTEGER NOT NULL,
                    external_id TEXT,
                    title TEXT,
                    source_format TEXT NOT NULL,
                    created_time TEXT,
                    turn_count INTEGER NOT NULL DEFAULT 0,
                    user_char_count INTEGER NOT NULL DEFAULT 0,
                    content_sha256 TEXT NOT NULL,
                    preview_json TEXT NOT NULL,
                    extracted_text TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(parent_file_id, item_index)
                );
                CREATE INDEX IF NOT EXISTS memory_items_parent ON memory_items(parent_file_id, item_index);
                CREATE INDEX IF NOT EXISTS memory_items_format ON memory_items(source_format);
                CREATE INDEX IF NOT EXISTS memory_items_sha256 ON memory_items(content_sha256);
                CREATE TABLE IF NOT EXISTS item_clauses (
                    id TEXT PRIMARY KEY,
                    target_type TEXT NOT NULL CHECK(target_type IN ('file','memory_item')),
                    target_id TEXT NOT NULL,
                    clause_key TEXT NOT NULL,
                    clause_group TEXT NOT NULL CHECK(clause_group IN ('universal','type_specific')),
                    value_json TEXT NOT NULL,
                    certainty TEXT NOT NULL CHECK(certainty IN ('certain','uncertain','conflicting','unsupported')),
                    rule_id TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(target_type, target_id, clause_key)
                );
                CREATE INDEX IF NOT EXISTS item_clauses_target ON item_clauses(target_type, target_id);
                CREATE INDEX IF NOT EXISTS item_clauses_certainty ON item_clauses(certainty, clause_key);
                CREATE INDEX IF NOT EXISTS item_clauses_key ON item_clauses(clause_key);
                CREATE TABLE IF NOT EXISTS clause_reviews (
                    id TEXT PRIMARY KEY,
                    clause_id TEXT REFERENCES item_clauses(id),
                    target_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    clause_key TEXT NOT NULL,
                    decision TEXT NOT NULL CHECK(decision IN ('approved','overridden','unclassifiable')),
                    final_value_json TEXT,
                    reviewer_note TEXT,
                    batch_group_key TEXT,
                    reviewed_at TEXT NOT NULL,
                    superseded_by TEXT REFERENCES clause_reviews(id)
                );
                CREATE INDEX IF NOT EXISTS clause_reviews_target ON clause_reviews(target_type, target_id, clause_key);
                CREATE INDEX IF NOT EXISTS clause_reviews_active ON clause_reviews(target_type, target_id, clause_key) WHERE superseded_by IS NULL;
                CREATE INDEX IF NOT EXISTS clause_reviews_clause_id ON clause_reviews(clause_id);
                CREATE TABLE IF NOT EXISTS rule_overrides (
                    id TEXT PRIMARY KEY,
                    axis TEXT NOT NULL CHECK(axis IN ('topic','task','subtype')),
                    code TEXT NOT NULL,
                    strength TEXT NOT NULL CHECK(strength IN ('strong','support','exclude')),
                    term TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_from_review_id TEXT REFERENCES clause_reviews(id),
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS rule_overrides_enabled ON rule_overrides(enabled, axis);
                CREATE TABLE IF NOT EXISTS induced_schemas (
                    axis TEXT PRIMARY KEY CHECK(axis IN ('topic','task')),
                    schema_version TEXT NOT NULL,
                    pass_count INTEGER NOT NULL DEFAULT 3,
                    schema_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                PRAGMA user_version = 4;
            """)
            connection.execute("INSERT OR IGNORE INTO jobs(file_id) SELECT id FROM files")
        # Do not remove raw orphans: a database restore may need those bytes.
        # Recent temporary files may belong to another live uploader.
        for temporary in self.settings.upload_dir.glob("*.part"):
            try:
                if str(UUID(temporary.stem)) == temporary.stem and temporary.stat().st_mtime < time.time() - 86400:
                    temporary.unlink(missing_ok=True)
            except (ValueError, FileNotFoundError):
                continue

    def create_batch(self) -> str:
        batch_id = str(uuid4())
        with self.connect() as connection:
            connection.execute("INSERT INTO batches(id, created_at) VALUES (?, ?)",
                               (batch_id, _utc_now()))
        return batch_id

    def batch_exists(self, batch_id: str) -> bool:
        with self.connect() as connection:
            return connection.execute("SELECT 1 FROM batches WHERE id = ?", (batch_id,)).fetchone() is not None

    def batch_state(self, batch_id: str, state: str):
        with self.connect() as connection:
            connection.execute("UPDATE batches SET state = ? WHERE id = ?", (state, batch_id))

    def batch_results(self, batch_id: str, limit: int = 200, after: int = 0) -> dict:
        with self.connect() as connection:
            connection.execute("BEGIN")
            rows = connection.execute("""SELECT f.*, n.source_filename, n.mapped_name, b.sequence, b.rejection
                FROM batch_items b LEFT JOIN files f ON f.id=b.file_id LEFT JOIN file_names n ON n.file_id=f.id
                WHERE b.batch_id = ? AND b.sequence > ? ORDER BY b.sequence LIMIT ?""",
                (batch_id, after, limit + 1)).fetchall()
            totals = connection.execute("""SELECT COUNT(file_id) succeeded,
                COUNT(*) - COUNT(file_id) failed FROM batch_items WHERE batch_id = ?""", (batch_id,)).fetchone()
            batch = connection.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
            files = []
            for row in rows[:limit]:
                if row["id"]:
                    record = public_file(row)
                    del record["sequence"], record["rejection"]
                else:
                    record = json.loads(row["rejection"])
                files.append(record)
        return {"batch_id": batch_id, "state": batch["state"], "files": files,
                **dict(totals), "results_truncated": len(rows) > limit,
                "next_cursor": rows[limit - 1]["sequence"] if len(rows) > limit else None}

    def record_batch_item(self, batch_id: str | None, record: dict):
        if batch_id:
            with self.connect() as connection:
                connection.execute("INSERT INTO batch_items(batch_id, file_id, rejection) VALUES (?, ?, ?)",
                                   (batch_id, record["id"], None if record["id"] else json.dumps(record)))

    def _file_workbench_summaries(self, connection: sqlite3.Connection, file_records: list[dict]) -> dict[str, dict]:
        if not file_records:
            return {}
        file_ids = [record["id"] for record in file_records]
        placeholders = ",".join("?" for _ in file_ids)
        memory_counts = {
            row["parent_file_id"]: row["cnt"]
            for row in connection.execute(
                f"SELECT parent_file_id, COUNT(*) AS cnt FROM memory_items WHERE parent_file_id IN ({placeholders}) GROUP BY parent_file_id",
                file_ids,
            ).fetchall()
        }
        clause_rows = connection.execute(
            f"""SELECT target_id, clause_key, value_json, certainty
                FROM item_clauses
                WHERE target_type = 'file' AND target_id IN ({placeholders})""",
            file_ids,
        ).fetchall()
        active_reviews = {
            (row["target_id"], row["clause_key"]): row
            for row in connection.execute(
                f"""SELECT target_id, clause_key, decision, final_value_json
                    FROM clause_reviews
                    WHERE target_type = 'file' AND target_id IN ({placeholders}) AND superseded_by IS NULL""",
                file_ids,
            ).fetchall()
        }
        by_file: dict[str, list[sqlite3.Row]] = {fid: [] for fid in file_ids}
        for row in clause_rows:
            by_file[row["target_id"]].append(row)

        summaries: dict[str, dict] = {}
        for record in file_records:
            fid = record["id"]
            rows = by_file.get(fid, [])
            total_clauses = len(rows)
            pending_count = 0
            reviewed_count = 0
            real_type = record.get("detected_type")
            reverse_status = "none"
            for row in rows:
                ckey = row["clause_key"]
                review = active_reviews.get((fid, ckey))
                if review is not None:
                    reviewed_count += 1
                    eff_val = _json_loads(review["final_value_json"], None) if review["decision"] == "overridden" else (
                        None if review["decision"] == "unclassifiable" else _json_loads(row["value_json"], None)
                    )
                else:
                    if row["certainty"] in PENDING_CERTAINTIES:
                        pending_count += 1
                    eff_val = _json_loads(row["value_json"], None)
                if ckey == "source.file_type":
                    extracted = _extract_scalar(eff_val, ("real_type", "file_type", "detected_type", "type"), None)
                    if extracted is not None:
                        real_type = extracted
                elif ckey == "source.reverse_status":
                    extracted = _extract_scalar(eff_val, ("status", "reverse_status", "state"), None)
                    if extracted is not None:
                        reverse_status = extracted
            summaries[fid] = {
                "real_type": real_type,
                "reverse_status": reverse_status,
                "memory_item_count": memory_counts.get(fid, 0),
                "pending_clause_count": pending_count,
                "review_status": _compute_review_status(total_clauses, pending_count, reviewed_count),
            }
        return summaries

    def list_files(self, limit: int, offset: int, *, query: str | None = None,
                   detected_type: str | None = None, fingerprint: str | None = None,
                   policy_key: str | None = None, topic: str | None = None,
                   include_workbench: bool = False) -> dict:
        clauses, args = [], []
        table = "files f LEFT JOIN file_names n ON n.file_id=f.id"
        fields = "f.*, n.source_filename, n.mapped_name"
        if policy_key is not None or fingerprint or topic:
            table += " LEFT JOIN analyses a ON a.sha256=f.sha256 AND a.policy_key=?"
            fields += f", {TOPIC_STATUS} topic_status, {TOPIC_ENTRIES} topic_entries"
            args.append(policy_key)
        if fingerprint:
            clauses.append("json_extract(a.result, '$.schema.schema_fingerprint')=?")
            args.append(fingerprint)
        if topic in TOPIC_STATUS_FILTERS:
            clauses.append(f"{TOPIC_STATUS}=?")
            args.append(TOPIC_STATUS_FILTERS[topic])
        elif topic:
            clauses.append(f"{TOPIC_STATUS}='classified' AND EXISTS (SELECT 1 FROM json_each({TOPIC_ENTRIES})"
                           " WHERE json_extract(value, '$.code')=?)")
            args.append(topic)
        if detected_type:
            clauses.append("f.detected_type=?")
            args.append(detected_type)
        if query:
            clauses.append("(instr(casefold(f.original_name), ?) OR instr(casefold(n.source_filename), ?))")
            args.extend([query.casefold()] * 2)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect() as connection:
            if query:
                connection.create_function("casefold", 1, lambda value: (value or "").casefold(), deterministic=True)
            connection.execute("BEGIN")
            records = connection.execute(
                f"""SELECT {fields} FROM {table}{where}
                ORDER BY f.created_at DESC, f.id DESC LIMIT ? OFFSET ?""", (*args, limit, offset)
            ).fetchall()
            totals = connection.execute(f"""
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(f.confidence = 'signature'), 0) AS signatures,
                       COALESCE(SUM(f.confidence != 'signature'), 0) AS review
                FROM {table}{where}
            """, args).fetchone()
            files = [public_summary(row) for row in records]
            if include_workbench and files:
                summaries = self._file_workbench_summaries(connection, files)
                for item in files:
                    item["workbench_summary"] = summaries[item["id"]]
        return {"files": files, "total": totals["total"],
                "summary": dict(totals), "limit": limit, "offset": offset}

    def get_file(self, file_id: str, *, include_workbench: bool = False):
        with self.connect() as connection:
            connection.execute("BEGIN")
            record = connection.execute("""SELECT f.*, n.source_filename, n.mapped_name
                FROM files f LEFT JOIN file_names n ON n.file_id=f.id WHERE f.id = ?""", (file_id,)).fetchone()
            if not record:
                return None
            result = public_file(record)
            if include_workbench:
                result["workbench_summary"] = self._file_workbench_summaries(connection, [result])[file_id]
        return result

    def ingest(self, upload, batch_id: str | None = None) -> dict:
        writer = UploadWriter(self, upload.filename, batch_id)
        try:
            while chunk := upload.file.read(64 * 1024):
                writer.write(chunk)
            return writer.finish()
        finally:
            writer.abort()

    def raw_path(self, file_id: str) -> Path:
        # The ID comes from a looked-up record, never directly from a filename.
        return self.settings.upload_dir / f"{file_id}.dat"

    def reverse_cache_path(self, sha256: str, extension: str) -> Path:
        safe_sha = re.sub(r"[^a-fA-F0-9_-]+", "", (sha256 or "").strip())
        if not safe_sha:
            raise ValueError("Invalid sha256 for reverse cache path")
        safe_ext = re.sub(r"[^a-z0-9]+", "", (extension or "").lstrip(".").lower()) or "bin"
        return self.settings.reverse_cache_dir / f"{safe_sha}.{safe_ext}"

    def _memory_item_clause_stats(self, connection: sqlite3.Connection, item_ids: list[str]) -> dict[str, dict]:
        if not item_ids:
            return {}
        placeholders = ",".join("?" for _ in item_ids)
        clause_rows = connection.execute(
            f"""SELECT target_id, clause_key, value_json, certainty
                FROM item_clauses
                WHERE target_type = 'memory_item' AND target_id IN ({placeholders})""",
            item_ids,
        ).fetchall()
        active_reviews = {
            (row["target_id"], row["clause_key"]): row
            for row in connection.execute(
                f"""SELECT target_id, clause_key, decision, final_value_json
                    FROM clause_reviews
                    WHERE target_type = 'memory_item' AND target_id IN ({placeholders}) AND superseded_by IS NULL""",
                item_ids,
            ).fetchall()
        }
        by_item: dict[str, list[sqlite3.Row]] = {iid: [] for iid in item_ids}
        for row in clause_rows:
            by_item[row["target_id"]].append(row)

        stats: dict[str, dict] = {}
        for iid in item_ids:
            rows = by_item.get(iid, [])
            total_clauses = len(rows)
            pending_count = 0
            reviewed_count = 0
            topic_codes: list[str] = []
            for row in rows:
                ckey = row["clause_key"]
                review = active_reviews.get((iid, ckey))
                if review is not None:
                    reviewed_count += 1
                    eff_val = _json_loads(review["final_value_json"], None) if review["decision"] == "overridden" else (
                        None if review["decision"] == "unclassifiable" else _json_loads(row["value_json"], None)
                    )
                else:
                    if row["certainty"] in PENDING_CERTAINTIES:
                        pending_count += 1
                    eff_val = _json_loads(row["value_json"], None)
                if ckey in ("topic.classification", "topic.primary"):
                    topic_codes = _extract_codes(eff_val)
            stats[iid] = {
                "topic_codes": topic_codes,
                "pending_clause_count": pending_count,
                "review_status": _compute_review_status(total_clauses, pending_count, reviewed_count),
            }
        return stats

    def replace_memory_items(self, parent_file_id: str, items: list[dict]) -> list[dict]:
        now = _utc_now()
        keep_indices: list[int] = []
        with self.write_lock, self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for idx, item in enumerate(items):
                item_index = int(item.get("item_index", idx))
                keep_indices.append(item_index)
                external_id = item.get("external_id")
                title = item.get("title")
                source_format = str(item.get("source_format") or "generic_array")
                created_time = item.get("created_time")
                turn_count = int(item.get("turn_count") or 0)
                user_char_count = int(item.get("user_char_count") or 0)
                if "preview_json" in item and isinstance(item["preview_json"], str):
                    preview_json = item["preview_json"]
                else:
                    preview_json = _json_dumps(item.get("preview", {}))
                extracted_text = item.get("extracted_text")
                content_sha256 = item.get("content_sha256")
                if not content_sha256:
                    basis = extracted_text if extracted_text is not None else preview_json
                    content_sha256 = hashlib.sha256(str(basis).encode("utf-8")).hexdigest()
                item_id = str(item.get("id") or uuid4())
                connection.execute(
                    """INSERT INTO memory_items (
                           id, parent_file_id, item_index, external_id, title,
                           source_format, created_time, turn_count, user_char_count,
                           content_sha256, preview_json, extracted_text, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(parent_file_id, item_index) DO UPDATE SET
                           external_id = excluded.external_id,
                           title = excluded.title,
                           source_format = excluded.source_format,
                           created_time = excluded.created_time,
                           turn_count = excluded.turn_count,
                           user_char_count = excluded.user_char_count,
                           content_sha256 = excluded.content_sha256,
                           preview_json = excluded.preview_json,
                           extracted_text = excluded.extracted_text""",
                    (item_id, parent_file_id, item_index, external_id, title,
                     source_format, created_time, turn_count, user_char_count,
                     content_sha256, preview_json, extracted_text, now),
                )
            if keep_indices:
                placeholders = ",".join("?" for _ in keep_indices)
                connection.execute(
                    f"DELETE FROM memory_items WHERE parent_file_id = ? AND item_index NOT IN ({placeholders})",
                    (parent_file_id, *keep_indices),
                )
            else:
                connection.execute("DELETE FROM memory_items WHERE parent_file_id = ?", (parent_file_id,))
            rows = connection.execute(
                """SELECT id, parent_file_id, item_index, external_id, title, source_format,
                          created_time, turn_count, user_char_count, content_sha256,
                          preview_json, extracted_text, created_at
                   FROM memory_items
                   WHERE parent_file_id = ?
                   ORDER BY item_index ASC""",
                (parent_file_id,),
            ).fetchall()
        result = []
        for row in rows:
            rec = dict(row)
            rec["preview"] = _json_loads(rec["preview_json"], {})
            result.append(rec)
        return result

    def list_memory_items(
        self,
        limit: int = 100,
        offset: int = 0,
        parent_file_id: str | None = None,
        query: str | None = None,
        source_format: str | None = None,
        certainty: str | None = None,
        review_state: str | None = None,
    ) -> dict:
        clauses, args = [], []
        if parent_file_id:
            clauses.append("m.parent_file_id = ?")
            args.append(parent_file_id)
        if source_format:
            clauses.append("m.source_format = ?")
            args.append(source_format)
        if query:
            needle = query.casefold()
            clauses.append(
                "(instr(casefold(m.title), ?) OR instr(casefold(m.extracted_text), ?) "
                "OR instr(casefold(m.external_id), ?) OR instr(casefold(f.original_name), ?))"
            )
            args.extend([needle, needle, needle, needle])
        if certainty:
            clauses.append(
                "EXISTS (SELECT 1 FROM item_clauses c WHERE c.target_type='memory_item' "
                "AND c.target_id=m.id AND c.certainty=?)"
            )
            args.append(certainty)
        if review_state:
            pending_clause_sql = (
                "EXISTS (SELECT 1 FROM item_clauses c WHERE c.target_type='memory_item' AND c.target_id=m.id "
                "AND c.certainty IN ('uncertain','conflicting','unsupported') "
                "AND NOT EXISTS (SELECT 1 FROM clause_reviews r WHERE r.target_type='memory_item' "
                "AND r.target_id=m.id AND r.clause_key=c.clause_key AND r.superseded_by IS NULL))"
            )
            has_clause_sql = "EXISTS (SELECT 1 FROM item_clauses c WHERE c.target_type='memory_item' AND c.target_id=m.id)"
            has_review_sql = (
                "EXISTS (SELECT 1 FROM clause_reviews r WHERE r.target_type='memory_item' "
                "AND r.target_id=m.id AND r.superseded_by IS NULL)"
            )
            if review_state == "needs_review":
                clauses.append(pending_clause_sql)
            elif review_state == "pending":
                clauses.append(f"(NOT {has_clause_sql} OR {pending_clause_sql})")
            elif review_state == "reviewed":
                clauses.append(f"({has_review_sql} AND NOT {pending_clause_sql})")
            elif review_state == "certain":
                clauses.append(f"({has_clause_sql} AND NOT {pending_clause_sql} AND NOT {has_review_sql})")
            elif review_state == "finalized":
                clauses.append(f"({has_clause_sql} AND NOT {pending_clause_sql})")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect() as connection:
            if query:
                connection.create_function("casefold", 1, lambda value: (value or "").casefold(), deterministic=True)
            connection.execute("BEGIN")
            rows = connection.execute(
                f"""SELECT m.id, m.parent_file_id, m.item_index, m.external_id, m.title,
                           m.source_format, m.created_time, m.turn_count, m.user_char_count,
                           m.content_sha256, m.extracted_text, m.created_at,
                           f.original_name AS parent_original_name
                    FROM memory_items m
                    JOIN files f ON f.id = m.parent_file_id{where}
                    ORDER BY m.created_at DESC, m.parent_file_id ASC, m.item_index ASC
                    LIMIT ? OFFSET ?""",
                (*args, limit, offset),
            ).fetchall()
            total = connection.execute(
                f"SELECT COUNT(*) FROM memory_items m JOIN files f ON f.id = m.parent_file_id{where}",
                args,
            ).fetchone()[0]
            item_ids = [row["id"] for row in rows]
            stats = self._memory_item_clause_stats(connection, item_ids)
        items = []
        for row in rows:
            text = row["extracted_text"] or ""
            st = stats.get(row["id"], {"topic_codes": [], "pending_clause_count": 0, "review_status": "pending"})
            items.append({
                "id": row["id"],
                "parent_file_id": row["parent_file_id"],
                "parent_original_name": row["parent_original_name"],
                "item_index": row["item_index"],
                "external_id": row["external_id"],
                "title": row["title"],
                "source_format": row["source_format"],
                "created_time": row["created_time"],
                "turn_count": row["turn_count"],
                "user_char_count": row["user_char_count"],
                "content_sha256": row["content_sha256"],
                "text_excerpt": text[:240],
                "created_at": row["created_at"],
                "topic_codes": st["topic_codes"],
                "pending_clause_count": st["pending_clause_count"],
                "review_status": st["review_status"],
            })
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def get_memory_item(self, item_id: str) -> dict | None:
        with self.connect() as connection:
            connection.execute("BEGIN")
            row = connection.execute(
                """SELECT m.*, f.original_name AS parent_original_name,
                          f.detected_type AS parent_detected_type, f.sha256 AS parent_sha256,
                          f.file_size AS parent_file_size, f.mime_type AS parent_mime_type,
                          f.created_at AS parent_created_at,
                          n.source_filename AS parent_source_filename,
                          n.mapped_name AS parent_mapped_name
                   FROM memory_items m
                   JOIN files f ON f.id = m.parent_file_id
                   LEFT JOIN file_names n ON n.file_id = f.id
                   WHERE m.id = ?""",
                (item_id,),
            ).fetchone()
            if row is None:
                return None
            stats = self._memory_item_clause_stats(connection, [item_id]).get(
                item_id, {"topic_codes": [], "pending_clause_count": 0, "review_status": "pending"}
            )
        parent_file = {
            "id": row["parent_file_id"],
            "original_name": row["parent_original_name"],
            "detected_type": row["parent_detected_type"],
            "sha256": row["parent_sha256"],
            "file_size": row["parent_file_size"],
            "mime_type": row["parent_mime_type"],
            "created_at": row["parent_created_at"],
        }
        if row["parent_mapped_name"]:
            parent_file["source_filename"] = row["parent_source_filename"]
            parent_file["mapped_name"] = row["parent_mapped_name"]
        text = row["extracted_text"] or ""
        return {
            "id": row["id"],
            "parent_file_id": row["parent_file_id"],
            "parent_original_name": row["parent_original_name"],
            "parent_file": parent_file,
            "item_index": row["item_index"],
            "external_id": row["external_id"],
            "title": row["title"],
            "source_format": row["source_format"],
            "created_time": row["created_time"],
            "turn_count": row["turn_count"],
            "user_char_count": row["user_char_count"],
            "content_sha256": row["content_sha256"],
            "preview": _json_loads(row["preview_json"], {}),
            "extracted_text": row["extracted_text"],
            "text_excerpt": text[:240],
            "created_at": row["created_at"],
            "topic_codes": stats["topic_codes"],
            "pending_clause_count": stats["pending_clause_count"],
            "review_status": stats["review_status"],
        }

    def upsert_item_clauses(self, target_type: str, target_id: str, clauses: list[dict]) -> list[dict]:
        if target_type not in VALID_TARGET_TYPES:
            raise ValueError(f"Invalid target_type: {target_type}")
        now = _utc_now()
        with self.write_lock, self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for clause in clauses:
                clause_key = str(clause["clause_key"])
                clause_group = str(clause.get("clause_group") or "universal")
                if "value_json" in clause and isinstance(clause["value_json"], str):
                    value_json = clause["value_json"]
                else:
                    value_json = _json_dumps(clause.get("value"))
                certainty = str(clause["certainty"])
                rule_id = str(clause["rule_id"])
                rule_version = str(clause["rule_version"])
                if "evidence_json" in clause and isinstance(clause["evidence_json"], str):
                    evidence_json = clause["evidence_json"]
                else:
                    evidence_json = _json_dumps(clause.get("evidence", {}))
                clause_id = str(clause.get("id") or uuid4())
                connection.execute(
                    """INSERT INTO item_clauses (
                           id, target_type, target_id, clause_key, clause_group,
                           value_json, certainty, rule_id, rule_version, evidence_json, updated_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(target_type, target_id, clause_key) DO UPDATE SET
                           clause_group = excluded.clause_group,
                           value_json = excluded.value_json,
                           certainty = excluded.certainty,
                           rule_id = excluded.rule_id,
                           rule_version = excluded.rule_version,
                           evidence_json = excluded.evidence_json,
                           updated_at = excluded.updated_at""",
                    (clause_id, target_type, target_id, clause_key, clause_group,
                     value_json, certainty, rule_id, rule_version, evidence_json, now),
                )
                row = connection.execute(
                    "SELECT id FROM item_clauses WHERE target_type=? AND target_id=? AND clause_key=?",
                    (target_type, target_id, clause_key),
                ).fetchone()
                if row:
                    connection.execute(
                        """UPDATE clause_reviews SET clause_id = ?
                           WHERE clause_id IS NULL AND target_type = ? AND target_id = ? AND clause_key = ?""",
                        (row["id"], target_type, target_id, clause_key),
                    )
        return self.get_target_clauses(target_type, target_id)

    def _fetch_target_clauses(self, connection: sqlite3.Connection, target_type: str, target_id: str) -> list[dict]:
        clause_rows = connection.execute(
            """SELECT id, target_type, target_id, clause_key, clause_group,
                      value_json, certainty, rule_id, rule_version, evidence_json, updated_at
               FROM item_clauses
               WHERE target_type = ? AND target_id = ?
               ORDER BY CASE clause_group WHEN 'universal' THEN 0 ELSE 1 END, clause_key ASC""",
            (target_type, target_id),
        ).fetchall()
        review_rows = connection.execute(
            """SELECT id, clause_id, target_type, target_id, clause_key, decision,
                      final_value_json, reviewer_note, batch_group_key, reviewed_at, superseded_by
               FROM clause_reviews
               WHERE target_type = ? AND target_id = ?
               ORDER BY reviewed_at ASC, rowid ASC""",
            (target_type, target_id),
        ).fetchall()
        reviews_by_key: dict[str, list[dict]] = {}
        for rrow in review_rows:
            reviews_by_key.setdefault(rrow["clause_key"], []).append(_format_review_row(rrow))
        return [_build_clause_dict(crow, reviews_by_key.get(crow["clause_key"], [])) for crow in clause_rows]

    def get_target_clauses(self, target_type: str, target_id: str) -> list[dict]:
        if target_type not in VALID_TARGET_TYPES:
            raise ValueError(f"Invalid target_type: {target_type}")
        with self.connect() as connection:
            connection.execute("BEGIN")
            return self._fetch_target_clauses(connection, target_type, target_id)

    def _compute_queue_entries(self, connection: sqlite3.Connection) -> list[dict]:
        clause_rows = connection.execute(
            """SELECT c.id, c.target_type, c.target_id, c.clause_key, c.clause_group,
                      c.value_json, c.certainty, c.rule_id, c.rule_version,
                      c.evidence_json, c.updated_at,
                      f.original_name AS file_original_name,
                      f.detected_type AS file_detected_type,
                      f.sha256 AS file_sha256,
                      m.parent_file_id AS mem_parent_file_id,
                      m.item_index AS mem_item_index,
                      m.title AS mem_title,
                      m.source_format AS mem_source_format,
                      pf.original_name AS mem_parent_original_name
               FROM item_clauses c
               LEFT JOIN files f ON c.target_type = 'file' AND f.id = c.target_id
               LEFT JOIN memory_items m ON c.target_type = 'memory_item' AND m.id = c.target_id
               LEFT JOIN files pf ON pf.id = m.parent_file_id
               ORDER BY c.updated_at DESC, c.id ASC"""
        ).fetchall()

        review_rows = connection.execute(
            """SELECT id, clause_id, target_type, target_id, clause_key, decision,
                      final_value_json, reviewer_note, batch_group_key, reviewed_at, superseded_by
               FROM clause_reviews
               ORDER BY reviewed_at ASC, rowid ASC"""
        ).fetchall()
        reviews_map: dict[tuple[str, str, str], list[dict]] = {}
        for rrow in review_rows:
            key = (rrow["target_type"], rrow["target_id"], rrow["clause_key"])
            reviews_map.setdefault(key, []).append(_format_review_row(rrow))

        phash_clusters: dict[str, str] = {}
        for row in clause_rows:
            if row["target_type"] == "file" and row["clause_key"] == "image.phash_cluster":
                val = _json_loads(row["value_json"], None)
                cluster = _extract_scalar(val, ("cluster_id", "cluster", "phash_cluster"), None)
                if cluster:
                    phash_clusters[row["target_id"]] = str(cluster)

        entries: list[dict] = []
        for row in clause_rows:
            key = (row["target_type"], row["target_id"], row["clause_key"])
            reviews = reviews_map.get(key, [])
            clause = _build_clause_dict(row, reviews)
            is_reviewed = clause["active_review"] is not None
            is_non_certain = row["certainty"] in PENDING_CERTAINTIES
            if not is_non_certain and not is_reviewed:
                continue
            cluster = phash_clusters.get(row["target_id"]) if row["target_type"] == "file" else None
            if cluster and (row["clause_key"].startswith("image.") or row["file_detected_type"] in ("png", "jpeg", "gif", "webp", "bmp", "image")):
                group_key = f"phash:{cluster}"
            else:
                group_key = f"rule:{row['clause_key']}:{row['rule_id']}"

            if row["target_type"] == "file":
                target_info = {
                    "target_name": row["file_original_name"] or row["target_id"],
                    "detected_type": row["file_detected_type"],
                    "parent_file_id": row["target_id"],
                    "parent_original_name": row["file_original_name"],
                    "sha256": row["file_sha256"],
                }
            else:
                target_info = {
                    "target_name": row["mem_title"] or f"Item #{row['mem_item_index']}",
                    "detected_type": row["mem_source_format"],
                    "parent_file_id": row["mem_parent_file_id"],
                    "parent_original_name": row["mem_parent_original_name"],
                    "item_index": row["mem_item_index"],
                }

            entries.append({
                **clause,
                "queue_status": "reviewed" if is_reviewed else "pending",
                "batch_group_key": group_key,
                "target": target_info,
            })
        return entries

    def list_review_queue(
        self,
        limit: int = 100,
        offset: int = 0,
        target_type: str | None = None,
        clause_key: str | None = None,
        certainty: str | None = None,
        status: str = "pending",
        batch_group_key: str | None = None,
        query: str | None = None,
    ) -> dict:
        if status not in ("pending", "reviewed", "all"):
            raise ValueError(f"Invalid review queue status: {status}")
        with self.connect() as connection:
            connection.execute("BEGIN")
            all_entries = self._compute_queue_entries(connection)

        summary = {
            "total": len(all_entries),
            "pending": sum(1 for e in all_entries if e["queue_status"] == "pending"),
            "reviewed": sum(1 for e in all_entries if e["queue_status"] == "reviewed"),
            "uncertain": sum(1 for e in all_entries if e["queue_status"] == "pending" and e["certainty"] == "uncertain"),
            "conflicting": sum(1 for e in all_entries if e["queue_status"] == "pending" and e["certainty"] == "conflicting"),
            "unsupported": sum(1 for e in all_entries if e["queue_status"] == "pending" and e["certainty"] == "unsupported"),
        }

        needle = query.casefold() if query else None
        filtered: list[dict] = []
        for entry in all_entries:
            if status != "all" and entry["queue_status"] != status:
                continue
            if target_type and entry["target_type"] != target_type:
                continue
            if clause_key and entry["clause_key"] != clause_key:
                continue
            if certainty and entry["certainty"] != certainty:
                continue
            if batch_group_key and entry["batch_group_key"] != batch_group_key:
                continue
            if needle:
                haystack = " ".join(
                    str(part or "")
                    for part in (
                        entry["clause_key"],
                        entry["rule_id"],
                        entry["batch_group_key"],
                        entry["target"].get("target_name"),
                        entry["target"].get("parent_original_name"),
                    )
                ).casefold()
                if needle not in haystack:
                    continue
            filtered.append(entry)

        group_map: dict[str, dict] = {}
        for entry in filtered:
            gkey = entry["batch_group_key"]
            grp = group_map.setdefault(
                gkey,
                {"batch_group_key": gkey, "count": 0, "clause_keys": set(), "certainties": {}},
            )
            grp["count"] += 1
            grp["clause_keys"].add(entry["clause_key"])
            cert = entry["certainty"]
            grp["certainties"][cert] = grp["certainties"].get(cert, 0) + 1
        groups = [
            {
                "batch_group_key": g["batch_group_key"],
                "count": g["count"],
                "clause_keys": sorted(g["clause_keys"]),
                "certainties": g["certainties"],
            }
            for g in sorted(group_map.values(), key=lambda x: (-x["count"], x["batch_group_key"]))
        ]

        paged = filtered[offset:offset + limit]
        return {
            "items": paged,
            "total": len(filtered),
            "limit": limit,
            "offset": offset,
            "groups": groups,
            "summary": summary,
        }

    def _insert_review_tx(
        self,
        connection: sqlite3.Connection,
        target_type: str,
        target_id: str,
        clause_key: str,
        decision: str,
        final_value=None,
        reviewer_note: str | None = None,
        batch_group_key: str | None = None,
        reviewed_at: str | None = None,
    ) -> dict:
        if target_type not in VALID_TARGET_TYPES:
            raise ValueError(f"Invalid target_type: {target_type}")
        if decision not in VALID_DECISIONS:
            raise ValueError(f"Invalid decision: {decision}")
        now = reviewed_at or _utc_now()
        clause_row = connection.execute(
            "SELECT id FROM item_clauses WHERE target_type=? AND target_id=? AND clause_key=?",
            (target_type, target_id, clause_key),
        ).fetchone()
        clause_id = clause_row["id"] if clause_row else None
        new_id = str(uuid4())
        final_value_json = _json_dumps(final_value) if final_value is not None else None
        connection.execute(
            """INSERT INTO clause_reviews (
                   id, clause_id, target_type, target_id, clause_key,
                   decision, final_value_json, reviewer_note, batch_group_key,
                   reviewed_at, superseded_by
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)""",
            (new_id, clause_id, target_type, target_id, clause_key,
             decision, final_value_json, reviewer_note, batch_group_key, now),
        )
        connection.execute(
            """UPDATE clause_reviews SET superseded_by = ?
               WHERE target_type = ? AND target_id = ? AND clause_key = ?
                 AND superseded_by IS NULL AND id != ?""",
            (new_id, target_type, target_id, clause_key, new_id),
        )
        row = connection.execute("SELECT * FROM clause_reviews WHERE id = ?", (new_id,)).fetchone()
        return _format_review_row(row)

    def submit_clause_review(
        self,
        target_type: str,
        target_id: str,
        clause_key: str,
        decision: str,
        final_value=None,
        reviewer_note: str | None = None,
        batch_group_key: str | None = None,
    ) -> dict:
        with self.write_lock, self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._insert_review_tx(
                connection,
                target_type=target_type,
                target_id=target_id,
                clause_key=clause_key,
                decision=decision,
                final_value=final_value,
                reviewer_note=reviewer_note,
                batch_group_key=batch_group_key,
            )

    def submit_batch_review(
        self,
        decision: str,
        final_value=None,
        reviewer_note: str | None = None,
        batch_group_key: str | None = None,
        clause_key: str | None = None,
        targets: list[dict] | None = None,
    ) -> dict:
        if decision not in VALID_DECISIONS:
            raise ValueError(f"Invalid decision: {decision}")
        if not targets and not batch_group_key and not clause_key:
            raise ValueError("Must specify targets, batch_group_key, or clause_key")
        now = _utc_now()
        reviews: list[dict] = []
        with self.write_lock, self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            resolved_targets: list[tuple[str, str, str, str | None]] = []
            if targets is not None:
                for item in targets:
                    ttype = item["target_type"]
                    tid = item["target_id"]
                    ckey = item.get("clause_key") or clause_key
                    if not ckey:
                        raise ValueError("Each target must specify clause_key")
                    resolved_targets.append((ttype, tid, ckey, item.get("batch_group_key") or batch_group_key))
            else:
                queue_entries = self._compute_queue_entries(connection)
                for entry in queue_entries:
                    if entry["queue_status"] != "pending":
                        continue
                    if batch_group_key and entry["batch_group_key"] != batch_group_key:
                        continue
                    if clause_key and entry["clause_key"] != clause_key:
                        continue
                    resolved_targets.append(
                        (entry["target_type"], entry["target_id"], entry["clause_key"], entry["batch_group_key"])
                    )
            for ttype, tid, ckey, gkey in resolved_targets:
                reviews.append(
                    self._insert_review_tx(
                        connection,
                        target_type=ttype,
                        target_id=tid,
                        clause_key=ckey,
                        decision=decision,
                        final_value=final_value,
                        reviewer_note=reviewer_note,
                        batch_group_key=gkey,
                        reviewed_at=now,
                    )
                )
        return {
            "reviewed_count": len(reviews),
            "decision": decision,
            "batch_group_key": batch_group_key,
            "reviews": reviews,
        }

    def create_rule_override(
        self,
        axis: str,
        code: str,
        strength: str,
        term: str,
        *,
        created_from_review_id: str | None = None,
        enabled: bool = True,
    ) -> dict:
        if axis not in VALID_OVERRIDE_AXES:
            raise ValueError(f"Invalid override axis: {axis}")
        if strength not in VALID_OVERRIDE_STRENGTHS:
            raise ValueError(f"Invalid override strength: {strength}")
        clean_code = (code or "").strip()
        clean_term = (term or "").strip()
        if not clean_code or not clean_term:
            raise ValueError("Override code and term must be non-empty")
        override_id = str(uuid4())
        now = _utc_now()
        with self.write_lock, self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO rule_overrides (
                       id, axis, code, strength, term, enabled, created_from_review_id, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (override_id, axis, clean_code, strength, clean_term, 1 if enabled else 0, created_from_review_id, now),
            )
            row = connection.execute("SELECT * FROM rule_overrides WHERE id = ?", (override_id,)).fetchone()
        rec = dict(row)
        rec["enabled"] = bool(rec["enabled"])
        return rec

    def list_rule_overrides(self, *, axis: str | None = None, enabled_only: bool = False) -> list[dict]:
        clauses, args = [], []
        if axis is not None:
            clauses.append("axis = ?")
            args.append(axis)
        if enabled_only:
            clauses.append("enabled = 1")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM rule_overrides{where} ORDER BY created_at DESC, id DESC",
                args,
            ).fetchall()
        result = []
        for row in rows:
            rec = dict(row)
            rec["enabled"] = bool(rec["enabled"])
            result.append(rec)
        return result

    def set_rule_override_enabled(self, override_id: str, enabled: bool) -> dict | None:
        with self.write_lock, self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE rule_overrides SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, override_id),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute("SELECT * FROM rule_overrides WHERE id = ?", (override_id,)).fetchone()
        rec = dict(row)
        rec["enabled"] = bool(rec["enabled"])
        return rec

    def list_uncertain_targets_for_rerun(self) -> list[dict]:
        with self.connect() as connection:
            connection.execute("BEGIN")
            target_rows = connection.execute(
                """SELECT DISTINCT c.target_type, c.target_id
                   FROM item_clauses c
                   WHERE c.certainty IN ('uncertain', 'conflicting')
                     AND NOT EXISTS (
                         SELECT 1 FROM clause_reviews r
                         WHERE r.target_type = c.target_type
                           AND r.target_id = c.target_id
                           AND r.clause_key = c.clause_key
                           AND r.superseded_by IS NULL
                     )
                   ORDER BY c.target_type ASC, c.target_id ASC"""
            ).fetchall()
            targets: list[dict] = []
            for row in target_rows:
                ttype, tid = row["target_type"], row["target_id"]
                clauses = self._fetch_target_clauses(connection, ttype, tid)
                if ttype == "memory_item":
                    mrow = connection.execute(
                        "SELECT parent_file_id, extracted_text FROM memory_items WHERE id = ?",
                        (tid,),
                    ).fetchone()
                    if mrow is None:
                        continue
                    targets.append({
                        "target_type": ttype,
                        "target_id": tid,
                        "parent_file_id": mrow["parent_file_id"],
                        "extracted_text": mrow["extracted_text"],
                        "clauses": clauses,
                    })
                else:
                    frow = connection.execute("SELECT sha256 FROM files WHERE id = ?", (tid,)).fetchone()
                    if frow is None:
                        continue
                    arow = connection.execute(
                        "SELECT result FROM analyses WHERE sha256 = ? ORDER BY created_at DESC LIMIT 1",
                        (frow["sha256"],),
                    ).fetchone()
                    extracted_text = None
                    if arow is not None:
                        parsed = _json_loads(arow["result"], {})
                        if isinstance(parsed, dict):
                            wb = parsed.get("workbench")
                            if isinstance(wb, dict) and wb.get("extracted_text"):
                                extracted_text = wb.get("extracted_text")
                            elif parsed.get("text"):
                                extracted_text = parsed.get("text")
                    targets.append({
                        "target_type": ttype,
                        "target_id": tid,
                        "parent_file_id": tid,
                        "extracted_text": extracted_text,
                        "clauses": clauses,
                    })
        return targets

    def list_all_image_phashes(self) -> dict[str, str]:
        phashes: dict[str, str] = {}
        with self.connect() as connection:
            connection.execute("BEGIN")
            analysis_rows = connection.execute(
                """SELECT f.id AS file_id, json_extract(a.result, '$.workbench.metadata.phash') AS phash
                   FROM files f
                   JOIN analyses a ON a.sha256 = f.sha256
                   WHERE json_extract(a.result, '$.workbench.metadata.phash') IS NOT NULL
                   ORDER BY a.created_at ASC"""
            ).fetchall()
            for row in analysis_rows:
                if row["phash"]:
                    phashes[row["file_id"]] = str(row["phash"])
            clause_rows = connection.execute(
                """SELECT target_id, value_json, evidence_json
                   FROM item_clauses
                   WHERE target_type = 'file' AND clause_key = 'image.phash_cluster'"""
            ).fetchall()
            for row in clause_rows:
                val = _json_loads(row["value_json"], None)
                ev = _json_loads(row["evidence_json"], None)
                phash = _extract_scalar(val, ("phash",), None) or _extract_scalar(ev, ("phash",), None)
                if phash:
                    phashes[row["target_id"]] = str(phash)
        return phashes

    def iter_finalized_records(self, policy_key: str | None = None, include_memories: bool = True) -> list[dict]:
        records: list[dict] = []
        with self.connect() as connection:
            connection.execute("BEGIN")
            file_rows = connection.execute(
                """SELECT f.*, n.source_filename, n.mapped_name
                   FROM files f LEFT JOIN file_names n ON n.file_id = f.id
                   ORDER BY f.created_at DESC, f.id DESC"""
            ).fetchall()
            file_dicts = [public_file(row) for row in file_rows]
            summaries = self._file_workbench_summaries(connection, file_dicts)

            for fdict in file_dicts:
                fid = fdict["id"]
                if policy_key is not None:
                    arow = connection.execute(
                        "SELECT result FROM analyses WHERE sha256 = ? AND policy_key = ?",
                        (fdict["sha256"], policy_key),
                    ).fetchone()
                else:
                    arow = connection.execute(
                        "SELECT result FROM analyses WHERE sha256 = ? ORDER BY created_at DESC LIMIT 1",
                        (fdict["sha256"],),
                    ).fetchone()
                analysis = _json_loads(arow["result"], None) if arow else None
                clauses = self._fetch_target_clauses(connection, "file", fid)
                clause_by_key = {c["clause_key"]: c for c in clauses}
                topic_clause = clause_by_key.get("topic.classification") or clause_by_key.get("topic.primary")
                task_clause = clause_by_key.get("task.classification") or clause_by_key.get("task.primary")
                final_topics = _extract_codes(topic_clause["effective_value"]) if topic_clause else []
                if not final_topics and isinstance(analysis, dict):
                    cls_data = analysis.get("classification")
                    if isinstance(cls_data, dict) and cls_data.get("status") == "classified":
                        final_topics = _extract_codes(cls_data.get("topics"))
                final_tasks = _extract_codes(task_clause["effective_value"]) if task_clause else []
                wb_summary = summaries[fid]
                records.append({
                    "record_type": "file",
                    **fdict,
                    "workbench_summary": wb_summary,
                    "final_real_type": wb_summary["real_type"],
                    "final_topic_codes": final_topics,
                    "final_task_codes": final_tasks,
                    "analysis": analysis,
                    "clauses": clauses,
                })

            if include_memories:
                mem_rows = connection.execute(
                    """SELECT m.*, f.original_name AS parent_original_name, f.sha256 AS parent_sha256
                       FROM memory_items m
                       JOIN files f ON f.id = m.parent_file_id
                       ORDER BY m.created_at DESC, m.parent_file_id ASC, m.item_index ASC"""
                ).fetchall()
                mem_ids = [row["id"] for row in mem_rows]
                mem_stats = self._memory_item_clause_stats(connection, mem_ids)
                for mrow in mem_rows:
                    mid = mrow["id"]
                    clauses = self._fetch_target_clauses(connection, "memory_item", mid)
                    clause_by_key = {c["clause_key"]: c for c in clauses}
                    topic_clause = clause_by_key.get("topic.classification") or clause_by_key.get("topic.primary")
                    task_clause = clause_by_key.get("task.classification") or clause_by_key.get("task.primary")
                    final_topics = _extract_codes(topic_clause["effective_value"]) if topic_clause else []
                    final_tasks = _extract_codes(task_clause["effective_value"]) if task_clause else []
                    st = mem_stats.get(mid, {"topic_codes": [], "pending_clause_count": 0, "review_status": "pending"})
                    records.append({
                        "record_type": "memory_item",
                        "id": mid,
                        "parent_file_id": mrow["parent_file_id"],
                        "parent_original_name": mrow["parent_original_name"],
                        "parent_sha256": mrow["parent_sha256"],
                        "item_index": mrow["item_index"],
                        "external_id": mrow["external_id"],
                        "title": mrow["title"],
                        "source_format": mrow["source_format"],
                        "created_time": mrow["created_time"],
                        "turn_count": mrow["turn_count"],
                        "user_char_count": mrow["user_char_count"],
                        "content_sha256": mrow["content_sha256"],
                        "preview": _json_loads(mrow["preview_json"], {}),
                        "extracted_text": mrow["extracted_text"],
                        "created_at": mrow["created_at"],
                        "final_topic_codes": final_topics,
                        "final_task_codes": final_tasks,
                        "pending_clause_count": st["pending_clause_count"],
                        "review_status": st["review_status"],
                        "clauses": clauses,
                    })
        return records

    def save_induced_schema(self, axis: str, schema_doc: dict) -> dict:
        if axis not in {"topic", "task"}:
            raise ValueError(f"Invalid induced schema axis: {axis}")
        now = str(schema_doc.get("updated_at") or _utc_now())
        schema_version = str(schema_doc.get("schema_version") or "induced-v1")
        pass_count = int(schema_doc.get("pass_count") or 3)
        payload = {**schema_doc, "axis": axis, "schema_version": schema_version, "pass_count": pass_count, "updated_at": now}
        with self.write_lock, self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO induced_schemas(axis, schema_version, pass_count, schema_json, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(axis) DO UPDATE SET
                       schema_version=excluded.schema_version,
                       pass_count=excluded.pass_count,
                       schema_json=excluded.schema_json,
                       updated_at=excluded.updated_at""",
                (axis, schema_version, pass_count, _json_dumps(payload), now),
            )
        return payload

    def get_induced_schema(self, axis: str) -> dict | None:
        if axis not in {"topic", "task"}:
            return None
        with self.connect() as connection:
            row = connection.execute(
                "SELECT schema_json FROM induced_schemas WHERE axis = ?",
                (axis,),
            ).fetchone()
        return _json_loads(row["schema_json"], None) if row else None

    def list_induced_schemas(self) -> dict[str, dict | None]:
        result: dict[str, dict | None] = {"topic": None, "task": None}
        with self.connect() as connection:
            rows = connection.execute("SELECT axis, schema_json FROM induced_schemas").fetchall()
        for row in rows:
            axis = row["axis"]
            if axis in result:
                result[axis] = _json_loads(row["schema_json"], None)
        return result


def fsync_directory(path: Path):
    if os.name == "posix":
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


class UploadWriter:
    """One current file on disk; no upload count or batch-sized in-memory list."""

    def __init__(self, storage: Storage, filename: str, batch_id: str | None = None, mapped_name: str | None = None):
        self.storage, self.batch_id = storage, batch_id
        self.source_filename = display_name(filename)
        self.mapped_name = display_name(mapped_name) if mapped_name else None
        self.name, self.file_id = self.mapped_name or self.source_filename, str(uuid4())
        self.temporary = storage.settings.upload_dir / f"{self.file_id}.part"
        self.target = storage.raw_path(self.file_id)
        self.output = None
        self.size, self.digest, self.error = 0, hashlib.sha256(), None
        try:
            self.output = self.temporary.open("xb")
        except OSError:
            logger.exception("Failed to open temporary upload %s", self.file_id)
            self.error = "Storage write failed. Check available disk space."

    def write(self, chunk: bytes):
        if self.error:
            return
        self.size += len(chunk)
        limit = self.storage.settings.max_file_bytes
        if limit and self.size > limit:
            self.error = "File exceeds the per-file upload limit."
            self.abort()
            return
        try:
            self.output.write(chunk)
            self.digest.update(chunk)
        except OSError:
            logger.exception("Failed to write upload %s", self.file_id)
            self.error = "Storage write failed. Check available disk space."
            self.abort()

    def finish(self) -> dict:
        rejected = {"id": None, "original_name": self.name, "status": "error"}
        try:
            if self.error:
                record = {**rejected, "error_message": self.error}
                self.storage.record_batch_item(self.batch_id, record)
                return record
            self.output.flush()
            os.fsync(self.output.fileno())
            self.output.close()
            metadata = inspect_file(self.temporary, self.storage.settings.inspection_bytes)
            record = {"id": self.file_id, "original_name": self.name,
                      "extension": Path(self.name).suffix.lower(), **metadata,
                      "created_at": datetime.now(timezone.utc).isoformat(), "sha256": self.digest.hexdigest()}
            with self.storage.write_lock, self.storage.connect() as connection:
                # Cross-process quota check and metadata/queue commit are atomic.
                connection.execute("BEGIN IMMEDIATE")
                quota = self.storage.settings.max_storage_bytes
                if quota:
                    used = connection.execute("SELECT COALESCE(SUM(file_size), 0) FROM files").fetchone()[0]
                    if used + self.size > quota:
                        self.error = "Configured storage is full. Contact the operator."
                        record = {**rejected, "error_message": self.error}
                        if self.batch_id:
                            connection.execute("INSERT INTO batch_items(batch_id, rejection) VALUES (?, ?)",
                                               (self.batch_id, json.dumps(record)))
                        return record
                self.temporary.replace(self.target)
                fsync_directory(self.target.parent)
                connection.execute(
                    f"INSERT INTO files ({', '.join(FIELDS)}) VALUES ({', '.join('?' for _ in FIELDS)})",
                    tuple(record[field] for field in FIELDS),
                )
                if self.mapped_name:
                    connection.execute("INSERT INTO file_names VALUES (?, ?, ?)",
                                       (self.file_id, self.source_filename, self.mapped_name))
                    record.update(source_filename=self.source_filename, mapped_name=self.mapped_name)
                connection.execute("INSERT INTO jobs(file_id) VALUES (?)", (self.file_id,))
                if self.batch_id:
                    connection.execute("INSERT INTO batch_items(batch_id, file_id) VALUES (?, ?)",
                                       (self.batch_id, self.file_id))
            return record
        except Exception:
            logger.exception("Failed to commit upload %s", self.file_id)
            if self.target.exists():
                try:
                    accepted = self.storage.get_file(self.file_id)
                except Exception:
                    # Preserve bytes when commit outcome cannot be established.
                    # A later verify/restore must be able to recover the original.
                    logger.error("Commit outcome unknown; preserving original %s", self.file_id)
                    raise
                if accepted:
                    return accepted
                self.target.unlink(missing_ok=True)
            record = {**rejected, "error_message": "This file could not be stored or inspected. Try again later."}
            self.storage.record_batch_item(self.batch_id, record)
            return record
        finally:
            self.abort()

    def abort(self):
        if self.output is not None:
            try:
                if not self.output.closed:
                    self.output.close()
            except OSError:
                logger.exception("Failed to close temporary upload %s", self.file_id)
            try:
                self.temporary.unlink(missing_ok=True)
            except OSError:
                logger.exception("Failed to remove temporary upload %s", self.file_id)
