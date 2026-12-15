"""Durable SQLite leases and a bounded, disposable parser process."""

import hashlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

from .clauses import (
    _extract_file_text,
    generate_file_clauses,
    generate_memory_item_clauses,
    target_affected_by_override,
)
from .config import ROOT
from .extraction import READER_VERSION
from .extractors import extract_json_memories
from .extractors.base import category_for_type
from .schema_induction import induce_axis_schema
from .topic_classification import POLICY_FINGERPRINT, classify_topic

logger = logging.getLogger(__name__)


class Worker:
    def __init__(self, storage):
        self.storage, self.stop = storage, Event()
        settings = storage.settings
        self.options = {"bytes": settings.inspection_bytes, "rows": settings.sample_rows,
                        "pages": settings.sample_pages, "ocr_languages": settings.ocr_languages,
                        "timeout": settings.parser_timeout, "memory_mb": settings.parser_memory_mb,
                        "tika_url": os.getenv("TIKA_URL", ""),
                        "reverse_cache_dir": str(settings.reverse_cache_dir)}
        dependencies = {}
        for name in ("pypdf", "pypdfium2", "Pillow", "openpyxl", "ijson", "defusedxml", "striprtf", "numpy", "h5py", "pyarrow"):
            try:
                dependencies[name] = version(name)
            except PackageNotFoundError:
                dependencies[name] = None
        # Installing or replacing a native reader must invalidate missing-reader results.
        # Stat the executables without loading their libraries into the API process.
        for name in ("tesseract", "ffprobe"):
            executable = shutil.which(name)
            try:
                path = Path(executable).resolve() if executable else None
                stamp = path.stat() if path else None
                dependencies[name] = {"path": str(path), "size": stamp.st_size, "mtime_ns": stamp.st_mtime_ns} if stamp else None
            except OSError:
                dependencies[name] = None
        policy_options = {k: v for k, v in self.options.items() if k != "reverse_cache_dir"}
        self.policy_key = hashlib.sha256(json.dumps({"reader_version": READER_VERSION, "topic_rules": POLICY_FINGERPRINT,
                                                   "dependencies": dependencies, **policy_options},
                                                   sort_keys=True).encode()).hexdigest()
        self.thread = Thread(target=self.run, name="content-reader", daemon=True)
        self._needs_schema_induction = False

    def start(self):
        self.refresh_policy()
        self.thread.start()

    def refresh_policy(self):
        with self.storage.connect() as connection:
            # Older workers cached missing originals by digest, even when another
            # upload with the same bytes still had intact storage.
            connection.execute("""DELETE FROM analyses WHERE policy_key=?
                AND json_extract(result, '$.error_code')='original_missing'""", (self.policy_key,))
            connection.execute("""UPDATE jobs SET state='pending', attempts=0, lease_until=0,
                lease_token=NULL, error_code=NULL
                WHERE state='completed' AND NOT EXISTS (
                    SELECT 1 FROM analyses a JOIN files f ON f.sha256=a.sha256
                    WHERE f.id=jobs.file_id AND a.policy_key=?)""", (self.policy_key,))

    def close(self):
        self.stop.set()
        self.thread.join(timeout=10)

    def analysis(self, file_id):
        record = self.storage.get_file(file_id)
        with self.storage.connect() as connection:
            connection.execute("BEGIN")
            job = connection.execute("SELECT state, attempts, error_code FROM jobs WHERE file_id = ?", (file_id,)).fetchone()
            cached = connection.execute("SELECT result FROM analyses WHERE sha256 = ? AND policy_key = ?",
                                        (record["sha256"], self.policy_key)).fetchone()
        return {"file_id": file_id, "job": dict(job) if job else {"state": "pending"},
                "analysis": json.loads(cached[0]) if cached else None}

    def reprocess(self, file_id):
        record = self.storage.get_file(file_id)
        with self.storage.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM analyses WHERE sha256 = ? AND policy_key = ?", (record["sha256"], self.policy_key))
            # The cache is shared across identical bytes, so invalidate each
            # matching lease before a previously claimed parse can publish it.
            connection.execute("""INSERT INTO jobs(file_id) SELECT id FROM files WHERE sha256 = ?
                ON CONFLICT(file_id) DO UPDATE SET state='pending', attempts=0,
                lease_until=0, lease_token=NULL, error_code=NULL, updated_at=?""", (record["sha256"], time.time()))

    def claim(self):
        now = time.time()
        with self.storage.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""UPDATE jobs SET state='failed', error_code='retry_exhausted',
                lease_until=0, lease_token=NULL, updated_at=?
                WHERE state='running' AND lease_until < ? AND attempts >= 3""", (now, now))
            connection.execute("""UPDATE jobs SET state='pending', lease_until=0, lease_token=NULL
                WHERE state='running' AND lease_until < ? AND attempts < 3""", (now,))
            row = connection.execute("""SELECT j.file_id, f.sha256 FROM jobs j JOIN files f ON f.id=j.file_id
                WHERE j.state='pending' AND j.lease_until=0 AND j.attempts < 3 AND NOT EXISTS (
                    SELECT 1 FROM files same_content JOIN jobs active ON active.file_id=same_content.id
                    WHERE same_content.sha256=f.sha256 AND active.state='running')
                ORDER BY j.rowid LIMIT 1""").fetchone()
            if row is None:
                return None
            token = str(uuid4())
            connection.execute("""UPDATE jobs SET state='running', attempts=attempts+1,
                lease_until=?, lease_token=?, updated_at=? WHERE file_id=?""",
                (now + self.options["timeout"] + 30, token, now, row["file_id"]))
            return {**dict(row), "token": token}

    @staticmethod
    def terminate(process):
        if process.poll() is None:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        process.communicate()

    def parse(self, job):
        path = self.storage.raw_path(job["file_id"])
        if not path.is_file():
            return {"status": "storage_missing", "error_code": "original_missing", "schema": {"candidates": []}}
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen([sys.executable, "-m", "backend.extraction", str(path), json.dumps(self.options)],
                                       cwd=ROOT, env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
                                       stdout=output, stderr=subprocess.DEVNULL, start_new_session=os.name == "posix")
            deadline = time.monotonic() + self.options["timeout"]
            code, output_limit = "parser_timeout", self.options.get("output_limit", 2 * 1024 * 1024)
            while not self.stop.is_set() and time.monotonic() < deadline:
                if os.fstat(output.fileno()).st_size > output_limit:
                    code = "output_limit"
                    break
                try:
                    process.wait(timeout=.2)
                    if process.returncode != 0:
                        return {"status": "resource_limit", "error_code": "parser_exit", "schema": {"candidates": []}}
                    if os.fstat(output.fileno()).st_size > output_limit:
                        code = "output_limit"
                        break
                    output.seek(0)
                    try:
                        return json.load(output)
                    except ValueError:
                        return {"status": "reader_error", "error_code": "invalid_reader_response", "schema": {"candidates": []}}
                except subprocess.TimeoutExpired:
                    continue
            self.terminate(process)
            if self.stop.is_set():
                return None
            return {"status": "resource_limit", "error_code": code, "schema": {"candidates": []}}

    def _postprocess_workbench(self, file_id: str, result: dict):
        file_record = self.storage.get_file(file_id)
        if not file_record or not isinstance(result, dict):
            return

        workbench = result.get("workbench") if isinstance(result.get("workbench"), dict) else None
        stored_items: list[dict] = []
        if workbench is not None:
            raw_items = workbench.get("memory_items")
            if workbench.get("memory_items_truncated"):
                reverse_info = workbench.get("reverse") if isinstance(workbench.get("reverse"), dict) else {}
                cache_path_str = reverse_info.get("cache_path")
                effective_path = (
                    Path(cache_path_str)
                    if cache_path_str and Path(cache_path_str).is_file()
                    else self.storage.raw_path(file_id)
                )
                if effective_path.is_file():
                    try:
                        extracted = extract_json_memories(effective_path)
                        raw_items = extracted.get("items") or []
                    except Exception:
                        logger.exception("Failed streaming truncated JSON memories for %s", file_id)
            if isinstance(raw_items, list) and (
                raw_items or workbench.get("detected_type") in {"json", "jsonl"}
            ):
                stored_items = self.storage.replace_memory_items(file_id, raw_items)

        rule_overrides = self.storage.list_rule_overrides(enabled_only=True)
        existing_phashes = self.storage.list_all_image_phashes()
        induced_schemas = self.storage.list_induced_schemas()
        file_clauses = generate_file_clauses(
            file_record,
            result,
            rule_overrides=rule_overrides,
            existing_phashes=existing_phashes,
            induced_topic_schema=induced_schemas.get("topic"),
            induced_task_schema=induced_schemas.get("task"),
        )
        self.storage.upsert_item_clauses("file", file_id, file_clauses)

        for item in stored_items:
            item_clauses = generate_memory_item_clauses(
                item,
                parent_file_record=file_record,
                rule_overrides=rule_overrides,
                induced_topic_schema=induced_schemas.get("topic"),
                induced_task_schema=induced_schemas.get("task"),
            )
            self.storage.upsert_item_clauses("memory_item", item["id"], item_clauses)

    def _latest_analysis_for_sha(self, sha256: str) -> dict | None:
        with self.storage.connect() as connection:
            row = connection.execute(
                "SELECT result FROM analyses WHERE sha256 = ? AND policy_key = ?",
                (sha256, self.policy_key),
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "SELECT result FROM analyses WHERE sha256 = ? ORDER BY created_at DESC LIMIT 1",
                    (sha256,),
                ).fetchone()
        return json.loads(row[0]) if row else None

    def induce_classification_schemas(self, axes: tuple[str, ...] = ("topic", "task")) -> dict:
        """Run 3-pass programmatic screening across all analyzed files & memory items to induce new schemas."""
        valid_axes = tuple(ax for ax in axes if ax in {"topic", "task"})
        if not valid_axes:
            valid_axes = ("topic", "task")

        corpus: list[dict] = []
        file_entries: list[tuple[dict, dict]] = []
        memory_entries: list[tuple[dict, dict | None]] = []

        with self.storage.connect() as connection:
            file_rows = connection.execute("SELECT id FROM files ORDER BY created_at ASC, id ASC").fetchall()
            mem_rows = connection.execute(
                "SELECT id, parent_file_id FROM memory_items ORDER BY created_at ASC, item_index ASC"
            ).fetchall()

        files_by_id: dict[str, dict] = {}
        for row in file_rows:
            file_record = self.storage.get_file(row["id"])
            if not file_record:
                continue
            files_by_id[file_record["id"]] = file_record
            analysis = self._latest_analysis_for_sha(file_record["sha256"])
            if analysis is None:
                continue
            file_entries.append((file_record, analysis))
            wb = analysis.get("workbench") if isinstance(analysis.get("workbench"), dict) else {}
            detected_type = str(
                wb.get("detected_type") or analysis.get("format") or file_record.get("detected_type") or "unknown"
            ).lower()
            category = str(wb.get("category") or category_for_type(detected_type, analysis.get("family")))
            quality_flags = list(wb.get("quality_flags") or [])
            extracted_text, _src = _extract_file_text(analysis, wb, category)
            is_visual_only = category == "image" and (
                "visual_only_no_text" in quality_flags or not extracted_text.strip()
            )
            is_unreadable = (
                category in {"binary", "media"}
                or "binary_opaque" in quality_flags
                or "unreadable_binary" in quality_flags
                or "encrypted_pdf" in quality_flags
            ) and not extracted_text.strip()
            corpus.append({
                "target_type": "file",
                "target_id": file_record["id"],
                "title": file_record.get("original_name") or file_record["id"],
                "extracted_text": extracted_text,
                "is_unreadable": is_unreadable,
                "is_visual_only": is_visual_only,
                "metadata": wb.get("metadata") if isinstance(wb.get("metadata"), dict) else {},
            })

        for row in mem_rows:
            mem_item = self.storage.get_memory_item(row["id"])
            if not mem_item:
                continue
            parent_file = files_by_id.get(mem_item["parent_file_id"]) or self.storage.get_file(mem_item["parent_file_id"])
            memory_entries.append((mem_item, parent_file))
            corpus.append({
                "target_type": "memory_item",
                "target_id": mem_item["id"],
                "title": mem_item.get("title") or f"item #{mem_item.get('item_index', 0)}",
                "extracted_text": str(mem_item.get("extracted_text") or ""),
                "is_unreadable": False,
                "is_visual_only": False,
                "metadata": {"source_format": mem_item.get("source_format")},
            })

        # Pass 1 & Pass 2: Induce new schema per axis
        induced_map = self.storage.list_induced_schemas()
        for axis in valid_axes:
            schema_doc = induce_axis_schema(axis, corpus)
            induced_map[axis] = self.storage.save_induced_schema(axis, schema_doc)

        # Pass 3: Re-score and persist clauses across all targets using the newly induced schemas
        rule_overrides = self.storage.list_rule_overrides(enabled_only=True)
        existing_phashes = self.storage.list_all_image_phashes()
        topic_schema = induced_map.get("topic")
        task_schema = induced_map.get("task")

        pass3_stats: dict[str, dict] = {
            ax: {
                "targets_scored": 0,
                "certain_count": 0,
                "conflicting_count": 0,
                "uncertain_count": 0,
                "unsupported_count": 0,
                "assigned_by_code": {},
            }
            for ax in valid_axes
        }

        clauses_updated = 0

        def _record_pass3(clauses: list[dict]):
            for c in clauses:
                ck = c.get("clause_key")
                axis = "topic" if ck == "topic.classification" else ("task" if ck == "task.classification" else None)
                if axis not in pass3_stats:
                    continue
                st = pass3_stats[axis]
                st["targets_scored"] += 1
                cert = c.get("certainty") or "uncertain"
                key_name = f"{cert}_count"
                if key_name in st:
                    st[key_name] += 1
                val = c.get("value") if isinstance(c.get("value"), dict) else {}
                if cert == "certain" and val.get("primary"):
                    code = str(val["primary"])
                    st["assigned_by_code"][code] = st["assigned_by_code"].get(code, 0) + 1

        for file_record, analysis in file_entries:
            new_clauses = generate_file_clauses(
                file_record,
                analysis,
                rule_overrides=rule_overrides,
                existing_phashes=existing_phashes,
                induced_topic_schema=topic_schema,
                induced_task_schema=task_schema,
            )
            stored = self.storage.upsert_item_clauses("file", file_record["id"], new_clauses)
            clauses_updated += len(stored)
            _record_pass3(stored)

        for mem_item, parent_file in memory_entries:
            new_clauses = generate_memory_item_clauses(
                mem_item,
                parent_file_record=parent_file,
                rule_overrides=rule_overrides,
                induced_topic_schema=topic_schema,
                induced_task_schema=task_schema,
            )
            stored = self.storage.upsert_item_clauses("memory_item", mem_item["id"], new_clauses)
            clauses_updated += len(stored)
            _record_pass3(stored)

        # Update Pass 3 stats & assigned_count in stored induced schemas
        for axis in valid_axes:
            schema_doc = induced_map.get(axis)
            if not isinstance(schema_doc, dict):
                continue
            st = pass3_stats[axis]
            assigned_map = st["assigned_by_code"]
            for cat in schema_doc.get("categories") or []:
                if isinstance(cat, dict) and cat.get("code"):
                    cat["assigned_count"] = int(assigned_map.get(str(cat["code"]), 0))
            passes = list(schema_doc.get("passes") or [])
            if len(passes) >= 3 and isinstance(passes[2], dict):
                passes[2] = {
                    **passes[2],
                    "targets_scored": st["targets_scored"],
                    "certain_count": st["certain_count"],
                    "conflicting_count": st["conflicting_count"],
                    "uncertain_count": st["uncertain_count"],
                    "unsupported_count": st["unsupported_count"],
                }
                schema_doc["passes"] = passes
            schema_doc["categories_by_code"] = {
                c["code"]: c for c in (schema_doc.get("categories") or []) if isinstance(c, dict) and c.get("code")
            }
            induced_map[axis] = self.storage.save_induced_schema(axis, schema_doc)

        return {
            "topic": induced_map.get("topic"),
            "task": induced_map.get("task"),
            "files_processed": len(file_entries),
            "memory_items_processed": len(memory_entries),
            "clauses_updated": clauses_updated,
        }

    def rerun_clauses(self, only_uncertain: bool = True, override: dict | None = None) -> dict:
        """Re-evaluate clauses from stored analyses & memory_items without re-running OCR or touching reviews."""
        rule_overrides = self.storage.list_rule_overrides(enabled_only=True)
        existing_phashes = self.storage.list_all_image_phashes()
        induced_schemas = self.storage.list_induced_schemas()

        if only_uncertain:
            candidates = self.storage.list_uncertain_targets_for_rerun()
            if override is not None:
                filtered = []
                for cand in candidates:
                    if cand.get("extracted_text") is None or target_affected_by_override(
                        override, cand.get("extracted_text"), cand.get("clauses") or []
                    ):
                        filtered.append(cand)
                candidates = filtered
        else:
            candidates = []
            with self.storage.connect() as connection:
                for row in connection.execute("SELECT id FROM files ORDER BY created_at ASC, id ASC").fetchall():
                    candidates.append({"target_type": "file", "target_id": row["id"], "clauses": self.storage.get_target_clauses("file", row["id"])})
                for row in connection.execute("SELECT id, parent_file_id FROM memory_items ORDER BY created_at ASC, item_index ASC").fetchall():
                    candidates.append({
                        "target_type": "memory_item",
                        "target_id": row["id"],
                        "parent_file_id": row["parent_file_id"],
                        "clauses": self.storage.get_target_clauses("memory_item", row["id"]),
                    })

        rerun_files = 0
        rerun_memory_items = 0
        clauses_updated = 0
        resolved_to_certain = 0

        for cand in candidates:
            target_type = cand["target_type"]
            target_id = cand["target_id"]
            prior_clauses = cand.get("clauses") or self.storage.get_target_clauses(target_type, target_id)
            prior_uncertain_keys = {
                c["clause_key"]
                for c in prior_clauses
                if c.get("certainty") in {"uncertain", "conflicting"} and not c.get("active_review")
            }

            if target_type == "file":
                file_record = self.storage.get_file(target_id)
                if not file_record:
                    continue
                analysis = self._latest_analysis_for_sha(file_record["sha256"])
                if analysis is None:
                    continue
                new_clauses = generate_file_clauses(
                    file_record,
                    analysis,
                    rule_overrides=rule_overrides,
                    existing_phashes=existing_phashes,
                    induced_topic_schema=induced_schemas.get("topic"),
                    induced_task_schema=induced_schemas.get("task"),
                )
                stored = self.storage.upsert_item_clauses("file", target_id, new_clauses)
                rerun_files += 1
            elif target_type == "memory_item":
                mem_item = self.storage.get_memory_item(target_id)
                if not mem_item:
                    continue
                parent_file = self.storage.get_file(mem_item["parent_file_id"])
                new_clauses = generate_memory_item_clauses(
                    mem_item,
                    parent_file_record=parent_file,
                    rule_overrides=rule_overrides,
                    induced_topic_schema=induced_schemas.get("topic"),
                    induced_task_schema=induced_schemas.get("task"),
                )
                stored = self.storage.upsert_item_clauses("memory_item", target_id, new_clauses)
                rerun_memory_items += 1
            else:
                continue

            clauses_updated += len(stored)
            for clause in stored:
                if clause["clause_key"] in prior_uncertain_keys and clause.get("certainty") == "certain":
                    resolved_to_certain += 1

        return {
            "rerun_targets": rerun_files + rerun_memory_items,
            "rerun_files": rerun_files,
            "rerun_memory_items": rerun_memory_items,
            "clauses_updated": clauses_updated,
            "resolved_to_certain": resolved_to_certain,
        }

    def run_once(self):
        job = self.claim()
        if not job:
            return False
        with self.storage.connect() as connection:
            cached = connection.execute("SELECT result FROM analyses WHERE sha256=? AND policy_key=?",
                                        (job["sha256"], self.policy_key)).fetchone()
        result = json.loads(cached[0]) if cached else self.parse(job)
        with self.storage.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # An explicit reprocess or another worker may have acquired the job.
            current = connection.execute("SELECT lease_token FROM jobs WHERE file_id=?", (job["file_id"],)).fetchone()
            if current is None or current[0] != job["token"]:
                return True
            if result is None:
                connection.execute("""UPDATE jobs SET state='pending', attempts=MAX(0,attempts-1),
                    lease_until=0, lease_token=NULL WHERE file_id=?""", (job["file_id"],))
                return False
            if result.get("error_code") == "original_missing":
                connection.execute("""UPDATE jobs SET state='failed', lease_until=0, lease_token=NULL,
                    error_code='original_missing', updated_at=? WHERE file_id=?""", (time.time(), job["file_id"]))
                return True
            if "classification" not in result:
                result["classification"] = classify_topic(None, kind=result.get("format", "sample_text"))
            connection.execute("INSERT OR IGNORE INTO analyses VALUES (?, ?, ?, ?)",
                               (job["sha256"], self.policy_key, json.dumps(result, ensure_ascii=False),
                                datetime.now(timezone.utc).isoformat()))
            connection.execute("""UPDATE jobs SET state='completed', lease_until=0, lease_token=NULL,
                error_code=NULL, updated_at=? WHERE file_id=?""", (time.time(), job["file_id"]))
        self._postprocess_workbench(job["file_id"], result)
        self._needs_schema_induction = True
        return True

    def run(self):
        while not self.stop.is_set():
            try:
                if not self.run_once():
                    if self._needs_schema_induction:
                        self._needs_schema_induction = False
                        try:
                            self.induce_classification_schemas()
                        except Exception:
                            logger.exception("Automatic 3-pass schema induction failed")
                    self.stop.wait(.5)
            except Exception:
                logger.exception("Content worker failed; durable lease will be retried")
                self.stop.wait(1)
