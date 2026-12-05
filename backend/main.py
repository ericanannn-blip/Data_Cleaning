"""One FastAPI service serving the UI and bounded ingestion API."""

import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlencode

from anyio import CancelScope
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from python_multipart.exceptions import MultipartParseError
from starlette.concurrency import run_in_threadpool

from .config import ROOT, Settings
from .inspection import decode_sample, reader
from .jobs import Worker
from .storage import TOPIC_STATUS_FILTERS, Storage, UploadWriter
from .topic_classification import LABELS
from .uploads import StreamingUpload

STATIC = Path(__file__).resolve().parent / "static"
TAXONOMY = ROOT / "site" / "taxonomy.json"
PROTECTED_PATHS = ("/files", "/batches", "/schemas", "/taxonomy")
EXTENSION_ALIASES = {"jpeg": "jpg", "gzip": "gz", "bzip2": "bz2", "text": "txt"}
AMBIGUOUS_TYPES = {"unknown", "empty", "mp4", "iso_media", "ole"}
PREVIEW_MEDIA_BYTES = 20 * 1024 * 1024
PREVIEW_TEXT_BYTES = 64 * 1024
PREVIEW_MEDIA = {"png": "image", "jpeg": "image", "gif": "image", "webp": "image", "bmp": "image", "pdf": "pdf"}
PREVIEW_ENCODINGS = {"utf-8": "utf-8", "utf-8-sig": "utf-8"}


def protected_path(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in PROTECTED_PATHS)


def attachment_headers(filename: str) -> dict:
    return {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")}


def analysis_view(analysis: dict, record: dict) -> dict:
    sampled, size = record["sample_bytes"], record["file_size"]
    complete = sampled == size
    evidence = {"byte_start": 0, "byte_end": sampled, "file_bytes": size,
                "coverage": "whole_file" if complete else "prefix_only", "scope": "format_inspection"}
    confidence = record["confidence"]
    return {**analysis, "extraction_status": analysis.get("status"), "evidence": evidence,
            "selection_criteria": [
                {"rule_id": "format-v1", "target": "detected_type", "operator": "recognized", "expected": True,
                 "result": "pass" if confidence == "signature" else "unknown",
                 "reason": f"{record['detected_type']} ({confidence})", "evidence": evidence},
                {"rule_id": "coverage-v1", "target": "sample_bytes", "operator": "equals", "expected": size,
                 "result": "pass" if complete else "fail", "reason": f"{sampled} / {size} bytes", "evidence": evidence},
            ], "classification": analysis.get("classification") or {"status": "pending", "topics": [], "tasks": []},
            "review": {"status": "pending"}}


class BodyTooLarge(Exception):
    pass


class RequestLimitMiddleware:
    """Bound multipart bodies before parsing, including chunked requests."""

    def __init__(self, app, max_bytes: int):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        length = headers.get(b"content-length")
        if length is not None:
            try:
                declared = int(length)
                if declared < 0:
                    raise ValueError
            except ValueError:
                return await JSONResponse({"detail": "Invalid request size."}, 400)(scope, receive, send)
            if self.max_bytes and declared > self.max_bytes:
                return await JSONResponse({"detail": "Request exceeds the batch upload limit."}, 413)(scope, receive, send)
        consumed = 0

        async def bounded_receive():
            nonlocal consumed
            message = await receive()
            consumed += len(message.get("body", b""))
            if self.max_bytes and consumed > self.max_bytes:
                raise BodyTooLarge
            return message

        try:
            await self.app(scope, bounded_receive, send)
        except BodyTooLarge:
            await JSONResponse({"detail": "Request exceeds the batch upload limit."}, 413)(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def secured_send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                    (b"cache-control", b"no-store"),
                ])
                if scope.get("path") == "/":
                    headers.append((b"content-security-policy", b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; frame-src blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"))
                message["headers"] = headers
            await send(message)
        await self.app(scope, receive, secured_send)


class AuthenticationMiddleware:
    def __init__(self, app, token):
        self.app, self.token = app, token

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if self.token and scope["type"] == "http" and protected_path(path):
            supplied = dict(scope.get("headers", [])).get(b"authorization", b"")
            if not secrets.compare_digest(supplied, ("Bearer " + self.token).encode("utf-8")):
                return await JSONResponse({"detail": "Authentication required."}, 401)(scope, receive, send)
        return await self.app(scope, receive, send)


def create_app(settings: Settings | None = None):
    settings = settings or Settings.from_env()
    storage = Storage(settings)
    worker = Worker(storage)

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(storage.initialize)
        if settings.worker_enabled:
            worker.start()
        try:
            yield
        finally:
            if settings.worker_enabled:
                await run_in_threadpool(worker.close)

    app = FastAPI(title="Persistent Content Ingestion", version="2.0.0", lifespan=lifespan)
    app.state.storage = storage
    app.state.worker = worker
    app.add_middleware(RequestLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(AuthenticationMiddleware, token=settings.api_token)
    app.add_middleware(SecurityHeadersMiddleware)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(MultipartParseError)
    async def malformed_multipart(request, exc):
        return JSONResponse({"detail": "Invalid multipart upload. Select your files and try again."}, 400)

    @app.get("/", include_in_schema=False)
    def frontend():
        return FileResponse(STATIC / "index.html")

    @app.get("/health")
    def health():
        with storage.connect() as connection:
            connection.execute("SELECT 1").fetchone()
        return {"status": "ok"}

    @app.get("/config")
    def public_config():
        return {"max_file_bytes": settings.max_file_bytes, "max_request_bytes": settings.max_request_bytes,
                "max_files": None, "authentication_required": bool(settings.api_token),
                "server_file_filters": True, "reprocess": settings.worker_enabled,
                "topic_classification": True, "topic_labels": LABELS, "original_preview": True}

    @app.get("/taxonomy")
    def taxonomy():
        return FileResponse(TAXONOMY, media_type="application/json")

    @app.get("/schemas")
    def schema_catalog(limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0)):
        with storage.connect() as connection:
            rows = connection.execute("""WITH groups AS (
                SELECT json_extract(a.result, '$.schema.schema_fingerprint') fingerprint,
                    COUNT(f.id) uploaded_files, MIN(f.detected_type) detected_type, MIN(f.sha256) representative
                FROM analyses a JOIN files f ON f.sha256=a.sha256
                WHERE a.policy_key=? AND json_extract(a.result, '$.schema.schema_fingerprint') IS NOT NULL
                GROUP BY fingerprint ORDER BY fingerprint LIMIT ? OFFSET ?
                ) SELECT groups.*, analyses.result FROM groups
                JOIN analyses ON analyses.sha256=groups.representative AND analyses.policy_key=?
                ORDER BY groups.fingerprint""", (worker.policy_key, limit, offset, worker.policy_key)).fetchall()
        return {"schemas": [{"fingerprint": row["fingerprint"], "uploaded_files": row["uploaded_files"],
                             "schema_fingerprint": row["fingerprint"], "file_count": row["uploaded_files"],
                             "detected_type": row["detected_type"],
                             "filter_url": "/files?" + urlencode({"schema": row["fingerprint"]}),
                             "representative_schema": json.loads(row["result"])["schema"]} for row in rows],
                "limit": limit, "offset": offset}

    @app.post("/batches")
    def create_batch():
        return {"batch_id": storage.create_batch()}

    @app.get("/batches/{batch_id}")
    def batch_results(batch_id: str, limit: int = Query(200, ge=1, le=200), after: int = Query(0, ge=0)):
        if not storage.batch_exists(batch_id):
            raise HTTPException(404, "Batch not found.")
        return storage.batch_results(batch_id, limit, after)

    @app.get("/files")
    def list_files(limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0),
                   q: str | None = Query(None, max_length=255), type: str | None = Query(None, max_length=32),
                   schema: str | None = Query(None, pattern=r"^[a-f0-9]{64}$"), topic: str | None = Query(None, max_length=40)):
        if topic is not None and topic not in LABELS and topic not in TOPIC_STATUS_FILTERS:
            raise HTTPException(400, "Invalid topic filter.")
        return storage.list_files(limit, offset, query=q, detected_type=type,
                                  fingerprint=schema, policy_key=worker.policy_key, topic=topic)

    @app.get("/files/{file_id}")
    def file_detail(file_id: str):
        record = storage.get_file(file_id)
        if record is None:
            raise HTTPException(404, "File record not found.")
        return record

    def require_file(file_id):
        record = storage.get_file(file_id)
        if record is None:
            raise HTTPException(404, "File record not found.")
        return record

    @app.get("/files/{file_id}/analysis")
    def file_analysis(file_id: str):
        record = require_file(file_id)
        detail = worker.analysis(file_id)
        if detail["analysis"] is not None:
            detail["analysis"] = analysis_view(detail["analysis"], record)
        return detail

    @app.get("/files/{file_id}/schemas")
    def file_schemas(file_id: str, download: bool = False):
        record = require_file(file_id)
        detail = worker.analysis(file_id)
        analysis = analysis_view(detail["analysis"] or {}, record)
        fields = ("schema", "sampling", "selection_criteria", "evidence", "classification", "review", "extraction_status")
        body = {"file_id": file_id, "job": detail["job"], "source_sha256": record["sha256"],
                **{key: analysis.get(key) for key in fields}}
        return JSONResponse(body, headers=attachment_headers(f"{file_id}.schema.json") if download else None)

    @app.post("/files/{file_id}/reprocess", status_code=202)
    def reprocess(file_id: str):
        require_file(file_id)
        worker.reprocess(file_id)
        return {"file_id": file_id, "state": "pending", "job": {"state": "pending"}, "analysis": None}

    @app.get("/files/{file_id}/preview", response_class=Response)
    def preview(file_id: str):
        record = require_file(file_id)
        path = storage.raw_path(record["id"])
        try:
            with path.open("rb") as source:
                original = os.fstat(source.fileno())
                sample = source.read(PREVIEW_TEXT_BYTES)
        except (FileNotFoundError, IsADirectoryError):
            raise HTTPException(410, "Original bytes are missing; restore from backup.") from None

        headers = attachment_headers(record["original_name"])
        signature = reader.detect_format(sample)
        if signature:
            detected, mime, _ = signature
            kind = PREVIEW_MEDIA.get(detected)
            if not kind:
                raise HTTPException(415, "Original format is not available for preview.")
            if original.st_size > PREVIEW_MEDIA_BYTES:
                raise HTTPException(413, "Image and PDF previews are limited to 20 MiB.")
            headers.update({"X-Preview-Kind": kind, "X-Preview-Mime": mime, "X-Preview-Truncated": "0"})
            return FileResponse(path, media_type="application/octet-stream", headers=headers, stat_result=original)

        truncated = original.st_size > len(sample)
        decoded = decode_sample(sample, complete=not truncated)
        encoding = decoded[1] if decoded and "\0" not in decoded[0] else None
        if encoding == "utf-16":
            encoding = "utf-16le" if sample.startswith(b"\xff\xfe") else "utf-16be"
        else:
            encoding = PREVIEW_ENCODINGS.get(encoding)
        if not encoding:
            raise HTTPException(415, "Original format is not available for preview.")
        headers.update({"X-Preview-Kind": "text", "X-Preview-Mime": "text/plain", "X-Preview-Encoding": encoding,
                        "X-Preview-Truncated": "1" if truncated else "0"})
        return Response(sample, media_type="application/octet-stream", headers=headers)

    @app.get("/files/{file_id}/download")
    def download(file_id: str, name: str | None = None):
        record = require_file(file_id)
        path = storage.raw_path(record["id"])
        if not path.is_file():
            raise HTTPException(410, "Original bytes are missing; restore from backup.")
        filename = record["original_name"]
        detected = record["detected_type"]
        if name == "detected" and record["extension"] in {"", ".dat"} and detected not in AMBIGUOUS_TYPES:
            suffix = EXTENSION_ALIASES.get(detected, detected)
            if detected == "text":
                analysis = worker.analysis(file_id)["analysis"] or {}
                delimiter = analysis.get("metadata", {}).get("delimiter")
                if analysis.get("format") == "table":
                    suffix = {",": "csv", "\t": "tsv"}.get(delimiter, suffix)
                elif analysis.get("format") == "jsonl":
                    suffix = "jsonl"
            filename = f"{Path(filename).stem}.{suffix}"
        headers = {**attachment_headers(filename), "X-Content-SHA256": record["sha256"]}
        return FileResponse(path, media_type="application/octet-stream", headers=headers)

    @app.post("/files", openapi_extra={
        "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
            "type": "object", "required": ["files"], "properties": {
                "files": {"type": "array", "items": {"type": "string", "format": "binary"}}
            }
        }}, "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}
    })
    async def upload_files(request: Request, filename: str = "unnamed.dat", batch_id: str | None = None,
                           mapped_name: str | None = Query(None, min_length=1, max_length=255),
                           include_batch: bool = True):
        content_type = request.headers.get("content-type", "")
        media_type = content_type.split(";", 1)[0].lower()
        if media_type not in {"multipart/form-data", "application/octet-stream"}:
            raise HTTPException(415, "Use multipart/form-data files fields or application/octet-stream with filename.")
        supplied_batch = batch_id is not None
        if supplied_batch and not await run_in_threadpool(storage.batch_exists, batch_id):
            raise HTTPException(404, "Batch not found.")
        if mapped_name is not None and media_type != "application/octet-stream":
            raise HTTPException(422, "Use mapped_name with an application/octet-stream upload.")
        batch_id = batch_id or await run_in_threadpool(storage.create_batch)
        uploader = None
        try:
            uploader = (StreamingUpload(storage, batch_id, content_type) if media_type == "multipart/form-data"
                        else await run_in_threadpool(UploadWriter, storage, filename, batch_id, mapped_name))
            async for chunk in request.stream():
                for offset in range(0, len(chunk), 65536):
                    await run_in_threadpool(uploader.write, chunk[offset:offset + 65536])
            uploaded_file = await run_in_threadpool(uploader.finish)
            if not supplied_batch:
                await run_in_threadpool(storage.batch_state, batch_id, "completed")
            if media_type == "application/octet-stream" and not include_batch:
                return {"batch_id": batch_id, "uploaded_file": uploaded_file}
            response = await run_in_threadpool(storage.batch_results, batch_id)
            if media_type == "application/octet-stream":
                response["uploaded_file"] = uploaded_file
            return response
        except BaseException:
            if not supplied_batch:
                with CancelScope(shield=True):
                    await run_in_threadpool(storage.batch_state, batch_id, "interrupted")
            raise
        finally:
            if uploader:
                with CancelScope(shield=True):
                    await run_in_threadpool(uploader.abort)

    def openapi():
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            if settings.api_token:
                schema.setdefault("components", {}).setdefault("securitySchemes", {})["BearerAuth"] = {
                    "type": "http", "scheme": "bearer"}
                for path, operations in schema["paths"].items():
                    if protected_path(path):
                        for operation in operations.values():
                            operation["security"] = [{"BearerAuth": []}]
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi

    return app


app = create_app()
