import io
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter

from backend.config import Settings
from backend.main import create_app


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.settings = Settings(root / "metadata" / "app.db", root / "private" / "raw", worker_enabled=False)
        self.app = create_app(self.settings)
        self.client = self.enterContext(TestClient(self.app))

    def post(self, entries):
        return self.client.post("/files", files=[("files", (name, data, "application/octet-stream")) for name, data in entries])

    def test_frontend_assets_health_and_config(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("DAT Lab · 文件工作台", response.text)
        for tab in ("tab-files", "tab-structure", "tab-taxonomy"):
            self.assertIn(f'id="{tab}"', response.text)
        self.assertIn("script-src 'self'", response.headers["content-security-policy"])
        self.assertIn("img-src 'self' data: blob:", response.headers["content-security-policy"])
        self.assertIn("frame-src blob:", response.headers["content-security-policy"])
        for asset in ("styles.css", "app.js", "favicon.svg"):
            self.assertEqual(self.client.get(f"/static/{asset}").status_code, 200)
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        self.assertIsNone(self.client.get("/config").json()["max_files"])
        self.assertTrue(self.client.get("/config").json()["original_preview"])

    def test_taxonomy_and_schema_workspace_match_the_authentication_contract(self):
        settings = replace(self.settings, api_token="sample-token")
        with TestClient(create_app(settings)) as client:
            self.assertEqual(client.get("/taxonomy").status_code, 401)
            self.assertEqual(client.get("/schemas").status_code, 401)
            headers = {"Authorization": "Bearer sample-token"}
            taxonomy = client.get("/taxonomy", headers=headers).json()
            self.assertTrue(taxonomy["topics"])
            self.assertTrue(taxonomy["tasks"])
            self.assertTrue(client.get("/config").json()["server_file_filters"])

    def test_local_schema_workspace_filters_and_downloads_evidence(self):
        first, duplicate, different = self.post([
            ("first.dat", b'{"amount": 12}'), ("duplicate.dat", b'{"amount": 12}'),
            ("different.dat", b'{"value": "text"}'),
        ]).json()["files"]
        worker = self.app.state.worker
        for _ in range(3):
            self.assertTrue(worker.run_once())
        groups = self.client.get("/schemas").json()["schemas"]
        group = next(group for group in groups if group["file_count"] == 2)
        self.assertEqual(group["schema_fingerprint"], group["fingerprint"])
        self.assertEqual(group["detected_type"], "json")
        matching = self.client.get(group["filter_url"]).json()
        self.assertEqual(matching["total"], 2)
        self.assertEqual({file["id"] for file in matching["files"]}, {first["id"], duplicate["id"]})
        self.assertEqual(self.client.get(group["filter_url"] + "&type=png").json()["total"], 0)
        self.assertEqual(self.client.get("/files?q=DIFFERENT&type=json").json()["files"],
                         [{**different, "topic_codes": [], "topic_status": "insufficient_evidence"}])
        path = f'/files/{first["id"]}'
        schema = self.client.get(path + "/schemas?download=1")
        self.assertTrue(schema.headers["content-disposition"].endswith(".schema.json"))
        self.assertEqual(schema.json()["source_sha256"], first["sha256"])
        self.assertEqual(schema.json()["evidence"]["coverage"], "whole_file")
        self.assertEqual(schema.json()["sampling"]["records_sampled"], 1)
        self.assertTrue(schema.json()["selection_criteria"])
        download = self.client.get(path + "/download?name=detected")
        self.assertEqual(download.content, b'{"amount": 12}')
        self.assertTrue(download.headers["content-disposition"].endswith("first.json"))
        self.assertEqual(download.headers["x-content-sha256"], first["sha256"])

    def test_original_preview_raster_and_pdf_signatures_from_dat_uploads(self):
        fixtures = []
        for fmt in ("PNG", "JPEG", "GIF", "WEBP", "BMP"):
            output = io.BytesIO()
            with Image.new("RGB", (3, 2), "white") as image:
                image.save(output, format=fmt)
            fixtures.append((output.getvalue(), "image", f"image/{fmt.lower()}"))
        writer = PdfWriter()
        writer.add_blank_page(width=20, height=20)
        output = io.BytesIO()
        writer.write(output)
        fixtures.append((output.getvalue(), "pdf", "application/pdf"))

        for index, (data, kind, mime) in enumerate(fixtures):
            with self.subTest(mime=mime):
                original = self.post([(f"original{index}.dat", data)]).json()["files"][0]
                path = f'/files/{original["id"]}'
                preview = self.client.get(path + "/preview")
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.content, data)
                self.assertEqual(preview.headers["content-type"], "application/octet-stream")
                self.assertTrue(preview.headers["content-disposition"].startswith("attachment;"))
                self.assertEqual(preview.headers["cache-control"], "no-store")
                self.assertEqual(preview.headers["x-content-type-options"], "nosniff")
                self.assertEqual(preview.headers["x-preview-kind"], kind)
                self.assertEqual(preview.headers["x-preview-mime"], mime)
                self.assertEqual(preview.headers["x-preview-truncated"], "0")
                self.assertNotIn("x-preview-encoding", preview.headers)
                self.assertEqual(self.client.get(path + "/download").content, data)

        with patch("backend.main.PREVIEW_MEDIA_BYTES", len(data) - 1):
            self.assertEqual(self.client.get(path + "/preview").status_code, 413)
            self.assertEqual(self.client.get(path + "/download").content, data)

    def test_original_preview_is_inert_bounded_and_authenticated(self):
        settings = replace(self.settings, api_token="preview-test-token")
        headers = {"Authorization": "Bearer preview-test-token"}
        text_limit = 64 * 1024
        large = b"a" * (text_limit - 1) + "界".encode() + b" then more"
        html = b"<html><script>document.body.dataset.test='executed'</script><p>preview</p></html>"
        utf16 = b"\xfe\xff" + "文本片段".encode("utf-16be")
        with TestClient(create_app(settings)) as client:
            files = client.post("/files", headers=headers, files=[
                ("files", ("disguised.png", html)), ("files", ("long.dat", large)),
                ("files", ("text.dat", utf16)), ("files", ("misleading.jpg", b"PK\x03\x04" + b"\0" * 18)),
            ]).json()["files"]
            markup, long, unicode, archive = (f'/files/{record["id"]}/preview' for record in files)
            self.assertEqual(client.get(markup).status_code, 401)
            response = client.get(markup, headers=headers)
            self.assertEqual(response.content, html)
            self.assertEqual(response.headers["content-type"], "application/octet-stream")
            self.assertEqual(response.headers["x-preview-kind"], "text")
            self.assertEqual(response.headers["x-preview-mime"], "text/plain")
            self.assertEqual(response.headers["x-preview-encoding"], "utf-8")
            response = client.get(long, headers=headers)
            self.assertEqual(response.content, large[:text_limit])
            self.assertEqual(response.headers["x-preview-truncated"], "1")
            response = client.get(unicode, headers=headers)
            self.assertEqual(response.content, utf16)
            self.assertEqual(response.headers["x-preview-encoding"], "utf-16be")
            self.assertEqual(client.get(archive, headers=headers).status_code, 415)
            self.assertEqual(client.get("/files/missing/preview", headers=headers).status_code, 404)
            client.app.state.storage.raw_path(files[0]["id"]).unlink()
            self.assertEqual(client.get(markup, headers=headers).status_code, 410)

    def test_local_topics_use_saved_content_and_support_filters_and_reprocessing(self):
        primary = "🙂区块链上的智能合约使用以太坊。"
        conversation = json.dumps({"records": [
            {"role": None, "author": {"role": "assistant"}, "content": "blockchain bitcoin"},
            {"role": "user", "content": "A college application and admissions essay."},
        ]}).encode()
        first, messages, weak, opaque = self.post([
            ("neutral.dat", primary.encode()), ("dialogue.dat", conversation),
            ("blockchain.dat", b"Only a passing reference to sleep."), ("unknown.dat", b"\x00\xff\x00\xff"),
        ]).json()["files"]
        config = self.client.get("/config").json()
        self.assertTrue(config["topic_classification"])
        self.assertIn("CRYPTO_BLOCKCHAIN", config["topic_labels"])
        self.assertEqual(self.client.get("/files?topic=pending").json()["total"], 4)

        worker = self.app.state.worker
        for _ in range(4):
            self.assertTrue(worker.run_once())
        self.assertEqual(self.client.get("/files?topic=pending").json()["total"], 0)
        crypto = self.client.get("/files?topic=CRYPTO_BLOCKCHAIN&q=neutral&type=text").json()["files"]
        self.assertEqual(crypto, [{**first, "topic_status": "classified", "topic_codes": ["CRYPTO_BLOCKCHAIN"]}])
        self.assertEqual(self.client.get("/files?topic=unclassified").json()["files"][0]["id"], weak["id"])
        self.assertEqual(self.client.get("/files?topic=unsupported").json()["files"][0]["id"], opaque["id"])
        self.assertEqual(self.client.get("/files?topic=unknown-code").status_code, 400)

        first_path = f'/files/{first["id"]}'
        analysis = self.client.get(first_path + "/analysis").json()["analysis"]["classification"]
        self.assertEqual(analysis["status"], "classified")
        self.assertEqual(analysis["reason"], "topic_rules_matched")
        self.assertEqual(analysis["label_evidence"][0]["start"], 2)
        self.assertEqual(analysis["label_evidence"][0]["term"], "区块链")
        self.assertEqual(self.client.get(first_path + "/schemas").json()["classification"], analysis)
        dialogue = self.client.get(f'/files/{messages["id"]}/analysis').json()["analysis"]["classification"]
        self.assertEqual([topic["code"] for topic in dialogue["topics"]], ["COLLEGE_APPLICATION"])
        self.assertEqual(self.client.post(first_path + "/reprocess").status_code, 202)
        self.assertEqual(self.client.get("/files?topic=pending").json()["total"], 1)
        self.assertTrue(worker.run_once())
        self.assertEqual(self.client.get(first_path + "/analysis").json()["analysis"]["classification"], analysis)
        self.assertEqual(self.client.get(first_path + "/download").content, primary.encode())

    def test_topic_rule_policy_requeues_existing_completed_files(self):
        original = b"A blockchain uses a smart contract."
        file = self.post([("old.dat", original)]).json()["files"][0]
        worker = self.app.state.worker
        with patch.object(worker, "policy_key", "old-policy"), patch.object(worker, "parse", return_value={"status": "sampled"}):
            self.assertTrue(worker.run_once())
        self.assertEqual(worker.analysis(file["id"])["job"]["state"], "completed")
        self.assertEqual(self.client.get("/files?topic=pending").json()["total"], 1)
        worker.refresh_policy()
        self.assertEqual(worker.analysis(file["id"])["job"]["state"], "pending")
        self.assertTrue(worker.run_once())
        self.assertEqual(self.client.get("/files?topic=CRYPTO_BLOCKCHAIN").json()["total"], 1)

    def test_raw_upload_returns_current_result_and_preserves_source_mapping(self):
        batch = self.client.post("/batches").json()["batch_id"]
        headers = {"Content-Type": "application/octet-stream"}
        response = self.client.post("/files", params={"batch_id": batch, "filename": "earlier.dat"},
                                    headers=headers, content=b"previous")
        earlier = response.json()["uploaded_file"]
        response = self.client.post("/files", params={"batch_id": batch, "filename": "来源%_A.dat",
                                                      "mapped_name": "标本.json"}, headers=headers, content=b'{"id":1}')
        body = response.json()
        uploaded = body["uploaded_file"]
        self.assertEqual(body["files"], [earlier, uploaded])
        self.assertEqual((uploaded["source_filename"], uploaded["original_name"], uploaded["mapped_name"]),
                         ("来源%_A.dat", "标本.json", "标本.json"))
        self.assertEqual(self.client.get(f'/files/{uploaded["id"]}').json(), uploaded)
        for query in ("来源%_a", "标本"):
            self.assertEqual(self.client.get("/files", params={"q": query}).json()["files"],
                             [{**uploaded, "topic_codes": [], "topic_status": "pending"}])
        self.assertEqual(self.client.get("/files", params={"q": "%_not"}).json()["total"], 0)
        compact = self.client.post("/files", params={"batch_id": batch, "include_batch": False}, headers=headers,
                                   content=b"current only").json()
        self.assertNotIn("files", compact)
        self.assertEqual(compact["batch_id"], batch)
        self.assertEqual(compact["uploaded_file"]["file_size"], len(b"current only"))
        self.assertEqual(self.client.get(f"/batches/{batch}").json()["succeeded"], 3)
        self.assertEqual(self.client.post("/files?batch_id=", headers=headers, content=b"discard").status_code, 404)

    def test_reprocess_invalidates_sibling_leases_and_reuses_the_new_result(self):
        first, second = self.post([("first.dat", b"same"), ("second.dat", b"same")]).json()["files"]
        worker = self.app.state.worker
        with patch.object(worker, "parse", return_value={"status": "sampled", "sample": ["before"]}):
            worker.run_once()
        active = worker.claim()
        self.assertEqual(active["file_id"], second["id"])
        response = self.client.post(f'/files/{first["id"]}/reprocess')
        self.assertEqual(response.status_code, 202)
        for record in (first, second):
            detail = worker.analysis(record["id"])
            self.assertEqual(detail["job"]["state"], "pending")
            self.assertIsNone(detail["analysis"])
        with patch.object(worker, "parse", return_value={"status": "sampled", "sample": ["after"]}) as parse:
            worker.run_once()
            worker.run_once()
        self.assertEqual(parse.call_count, 1)
        self.assertEqual(worker.analysis(second["id"])["analysis"]["sample"], ["after"])

    def test_missing_original_does_not_poison_the_shared_content_cache(self):
        first, second = self.post([("missing.dat", b"same"), ("present.dat", b"same")]).json()["files"]
        storage, worker = self.app.state.storage, self.app.state.worker
        storage.raw_path(first["id"]).unlink()
        self.assertTrue(worker.run_once())
        self.assertEqual(worker.analysis(first["id"])["job"]["error_code"], "original_missing")
        self.assertIsNone(worker.analysis(second["id"])["analysis"])
        self.assertTrue(worker.run_once())
        self.assertEqual(worker.analysis(second["id"])["analysis"]["status"], "sampled")

    def test_initialization_and_empty_list(self):
        self.assertTrue(self.settings.database_path.exists())
        self.assertTrue(self.settings.upload_dir.is_dir())
        self.assertEqual(self.client.get("/files").json()["files"], [])
        with sqlite3.connect(self.settings.database_path) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_multiple_upload_classification_list_and_detail(self):
        entries = [("text.dat", b"hello world"), ("data.DAT", b'{"answer":42}'),
                   ("image.dat", b"\x89PNG\r\n\x1a\n" + bytes(range(20))), ("paper.dat", b"%PDF-1.4\n")]
        response = self.post(entries)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["succeeded"], 4)
        self.assertEqual([item["detected_type"] for item in body["files"]], ["text", "json", "png", "pdf"])
        self.assertEqual([item["confidence"] for item in body["files"]], ["heuristic", "heuristic", "signature", "signature"])
        data = self.client.get("/files").json()
        self.assertEqual(data["summary"], {"total": 4, "signatures": 2, "review": 2})
        for result, (_, original) in zip(body["files"], entries):
            self.assertEqual(self.client.get(f'/files/{result["id"]}').json(), result)
            self.assertEqual((self.settings.upload_dir / f'{result["id"]}.dat').read_bytes(), original)
            self.assertNotIn(self.temp.name, json.dumps(result))

    def test_partial_invalid_files_keep_successes(self):
        body = self.post([("valid.dat", b"hello"), ("bad.txt", b"bad"), ("unknown.dat", b"\x00\x01\xff\x03")]).json()
        self.assertEqual((body["succeeded"], body["failed"]), (3, 0))
        self.assertEqual(body["files"][1]["detected_type"], "text")
        self.assertEqual(body["files"][2]["status"], "unsupported")
        self.assertEqual(self.client.get("/files").json()["total"], 3)

    def test_empty_and_unknown_are_persisted_for_review(self):
        body = self.post([("empty.dat", b""), ("binary.dat", b"\x00\x01\x02")]).json()
        self.assertEqual(body["succeeded"], 2)
        self.assertEqual([item["detected_type"] for item in body["files"]], ["empty", "unknown"])
        self.assertTrue(all(item["error_message"] for item in body["files"]))
        self.assertEqual(body["files"][0]["printable_ratio"], 0)

    def test_duplicate_names_do_not_overwrite(self):
        body = self.post([("same.dat", b"first"), ("same.dat", b"second")]).json()
        first, second = body["files"]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(list(self.settings.upload_dir.glob("*.dat"))), 2)
        self.assertEqual((self.settings.upload_dir / f'{first["id"]}.dat').read_bytes(), b"first")

    def test_filename_traversal_and_control_characters_are_metadata_only(self):
        response = self.post([("../../outside.dat", b"hello"), ("C:\\secret\\windows.dat", b"other"), ("<script>.dat", b"text")])
        self.assertEqual(response.json()["succeeded"], 3)
        names = [item["original_name"] for item in response.json()["files"]]
        self.assertEqual(names, ["outside.dat", "windows.dat", "<script>.dat"])
        self.assertFalse((Path(self.temp.name) / "outside.dat").exists())
        self.assertEqual(len(list(self.settings.upload_dir.glob("*.dat"))), 3)

    def test_no_public_raw_files_or_internal_paths(self):
        record = self.post([("private.dat", b"private")]).json()["files"][0]
        for path in (f'/data/raw/{record["id"]}.dat', f'/raw/{record["id"]}.dat', f'/static/../data/raw/{record["id"]}.dat'):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(set(record), {"id", "original_name", "extension", "file_size", "mime_type", "encoding", "magic_bytes", "printable_ratio", "sample_bytes", "detected_type", "confidence", "status", "created_at", "error_message", "sha256"})

    def test_archives_classify_without_extraction(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("../../danger.txt", "A" * 1_000_000)
        record = self.post([("archive.dat", buffer.getvalue())]).json()["files"][0]
        self.assertEqual(record["detected_type"], "zip")
        self.assertEqual(len(list(self.settings.upload_dir.iterdir())), 1)
        self.assertFalse((Path(self.temp.name) / "danger.txt").exists())

    def test_bounded_inspection_does_not_parse_partial_json(self):
        record = self.post([("large.dat", b'{"text":"' + b"a" * 70_000 + b'"}')]).json()["files"][0]
        self.assertEqual(record["sample_bytes"], self.settings.inspection_bytes)
        self.assertEqual(record["detected_type"], "text")
        self.assertEqual(record["confidence"], "heuristic")

    def test_configurable_per_file_limit_keeps_other_files(self):
        settings = Settings(self.settings.database_path, self.settings.upload_dir, max_file_bytes=4)
        with TestClient(create_app(settings)) as client:
            response = client.post("/files", files=[("files", ("too-big.dat", b"12345")), ("files", ("ok.dat", b"1234"))])
        self.assertEqual(response.json()["succeeded"], 1)
        self.assertEqual(response.json()["failed"], 1)
        self.assertFalse(list(self.settings.upload_dir.glob("*.part")))

    def test_declared_and_chunked_request_limits(self):
        settings = Settings(self.settings.database_path, self.settings.upload_dir, max_request_bytes=256)
        with TestClient(create_app(settings)) as client:
            response = client.post("/files", files={"files": ("big.dat", b"a" * 512)})
            self.assertEqual(response.status_code, 413)
            chunks = iter([b"--x\r\nContent-Disposition: form-data; name=\"files\"; filename=\"x.dat\"\r\n\r\n", b"a" * 512, b"\r\n--x--\r\n"])
            response = client.post("/files", content=chunks, headers={"Content-Type": "multipart/form-data; boundary=x"})
            self.assertEqual(response.status_code, 413)
        self.assertEqual(self.client.get("/files").json()["total"], 0)

    def test_storage_quota(self):
        settings = Settings(self.settings.database_path, self.settings.upload_dir, max_storage_bytes=5)
        with TestClient(create_app(settings)) as client:
            body = client.post("/files", files=[("files", ("a.dat", b"1234")), ("files", ("b.dat", b"12"))]).json()
        self.assertEqual((body["succeeded"], body["failed"]), (1, 1))
        self.assertIn("storage is full", body["files"][1]["error_message"])

    def test_malformed_wrong_field_and_missing_files(self):
        for response, status in [
            (self.client.post("/files", content=b"bad", headers={"Content-Type": "application/json"}), 415),
            (self.client.post("/files", content=b"bad", headers={"Content-Type": "multipart/form-data"}), 400),
            (self.client.post("/files", content=b"garbage", headers={"Content-Type": "multipart/form-data; boundary=x"}), 400),
            (self.client.post("/files", files={"wrong": ("a.dat", b"a")}), 422),
            (self.client.post("/files", content=b"--x--\r\n", headers={"Content-Type": "multipart/form-data; boundary=x"}), 422),
        ]:
            self.assertEqual(response.status_code, status, response.text)
            self.assertIn("detail", response.json())

    def test_unknown_detail_and_pagination(self):
        self.assertEqual(self.client.get("/files/not-a-record").status_code, 404)
        self.post([(f"{i}.dat", b"a") for i in range(3)])
        first = self.client.get("/files?limit=2").json()
        second = self.client.get("/files?limit=2&offset=2").json()
        self.assertEqual(len(first["files"]), 2)
        self.assertEqual(len(second["files"]), 1)
        self.assertEqual(first["total"], 3)
        self.assertEqual(self.client.get("/files?limit=0").status_code, 422)

    def test_metadata_and_raw_files_survive_new_application(self):
        record = self.post([("persist.dat", b"persistent bytes")]).json()["files"][0]
        with TestClient(create_app(self.settings)) as restarted:
            self.assertEqual(restarted.get("/files").json()["total"], 1)
            self.assertEqual(restarted.get(f'/files/{record["id"]}').json(), record)
        self.assertEqual((self.settings.upload_dir / f'{record["id"]}.dat').read_bytes(), b"persistent bytes")

    def test_database_failure_cleans_raw_upload_and_returns_safe_error(self):
        with self.assertLogs("backend.storage", level="ERROR"), patch("backend.storage.inspect_file", side_effect=OSError("/secret/internal/path")):
            body = self.post([("a.dat", b"a")]).json()
        self.assertEqual(body["failed"], 1)
        self.assertNotIn("/secret", body["files"][0]["error_message"])
        self.assertEqual(list(self.settings.upload_dir.iterdir()), [])

    def test_temporary_file_open_failure_keeps_other_batch_files(self):
        original = Path.open
        fail_first_upload = True

        def open_path(path, mode="r", *args, **kwargs):
            nonlocal fail_first_upload
            if fail_first_upload and mode == "xb" and path.suffix == ".part":
                fail_first_upload = False
                raise OSError("temporary storage unavailable")
            return original(path, mode, *args, **kwargs)

        with self.assertLogs("backend.storage", level="ERROR"), patch.object(Path, "open", open_path):
            body = self.post([("failed.dat", b"unique"), ("saved.dat", b"saved")]).json()
        self.assertEqual((body["failed"], body["succeeded"]), (1, 1))
        self.assertEqual(body["files"][0]["status"], "error")
        self.assertEqual(body["files"][1]["original_name"], "saved.dat")
        self.assertFalse(list(self.settings.upload_dir.glob("*.part")))

    def test_failed_metadata_commit_removes_renamed_raw_file(self):
        original = self.app.state.storage.connect

        @contextmanager
        def failing_connection():
            with original() as connection:
                class Proxy:
                    def execute(self, sql, *args):
                        if sql.startswith("INSERT INTO files"):
                            raise sqlite3.OperationalError("database is full")
                        return connection.execute(sql, *args)
                yield Proxy()

        with self.assertLogs("backend.storage", level="ERROR"), patch.object(self.app.state.storage, "connect", failing_connection):
            body = self.post([("commit-failure.dat", b"text")]).json()
        self.assertEqual(body["failed"], 1)
        self.assertEqual(list(self.settings.upload_dir.iterdir()), [])
        self.assertEqual(self.client.get("/files").json()["total"], 0)

    def test_startup_preserves_originals_and_recent_inflight_uploads(self):
        record = self.post([("saved.dat", b"keep")]).json()["files"][0]
        orphan = self.settings.upload_dir / f"{uuid4()}.dat"
        partial = self.settings.upload_dir / f"{uuid4()}.part"
        operator_file = self.settings.upload_dir / "operator.dat"
        orphan.write_bytes(b"orphan")
        partial.write_bytes(b"incomplete")
        operator_file.write_bytes(b"unrelated")
        with TestClient(create_app(self.settings)) as client:
            self.assertEqual(client.get("/files").json()["total"], 1)
        self.assertTrue(orphan.exists())
        self.assertTrue(partial.exists())
        self.assertTrue(operator_file.exists())
        self.assertEqual((self.settings.upload_dir / f'{record["id"]}.dat').read_bytes(), b"keep")

    def test_environment_storage_paths_and_invalid_limit(self):
        root = Path(self.temp.name)
        with patch.dict(os.environ, {"APP_DATA_DIR": str(root / "env"), "DATABASE_PATH": str(root / "custom" / "db.sqlite"), "UPLOAD_DIR": str(root / "custom" / "raw"), "MAX_FILES": "3", "WORKER_ENABLED": "0"}):
            settings = Settings.from_env()
            with TestClient(create_app(settings)) as client:
                self.assertIsNone(client.get("/config").json()["max_files"])
            self.assertTrue(settings.database_path.exists())
            self.assertTrue(settings.upload_dir.is_dir())
        with patch.dict(os.environ, {"MAX_FILE_BYTES": "-1"}):
            with self.assertRaises(ValueError):
                Settings.from_env()


if __name__ == "__main__":
    unittest.main()
