# Resumable upload and file analysis

This extends the existing private Sites Worker and its D1/R2 storage. It does not upload the local `ai` directory automatically. Choose files or a folder in the browser to transmit them to the existing private site.

## Upload contract

1. `POST /uploads` with JSON `{filename,size,mapped_name?,batch_id?}` creates a durable D1 session and R2 multipart upload. `filename` is the original uploaded basename. `mapped_name` is an optional display/download name; both are retained independently.
2. `PUT /uploads/{upload_id}/parts/{part_number}` sends one part, numbered from 1. Each nonfinal part is exactly 8 MiB; the last part is the remaining bytes. Include `X-Chunk-SHA256` as lowercase SHA-256 hex. Different bytes cannot replace a recorded part. Matching repeated parts return success. `GET /uploads/{upload_id}` reports accepted part checksums for resume; the browser rechecks selected chunk bytes before skipping them.
3. `POST /uploads/{upload_id}/complete` requires all parts and verifies the stored file size. It streams the completed R2 original through SHA-256, retains a 64 KiB prefix for analysis, and atomically registers the file and its batch membership. Repeated completion returns the same record. An interrupted finalizer can be reclaimed after two minutes. `DELETE /uploads/{upload_id}` aborts an incomplete upload; completed originals cannot be deleted through this endpoint.

The hosted limit is 256 MiB per file, with no application file-count limit. Browser transfers use two files concurrently and sequential 8 MiB chunks within each file. Browser memory scales with concurrent chunks rather than the entire selected batch. The final full-file SHA-256 is streamed with bounded memory; CPU/runtime limits can still affect files near the cap. Tested sizes must be read from the verification record rather than inferred from this configured cap.

The compatibility raw-stream `POST /files` endpoint accepts at most 8 MiB; larger tools should use the resumable API. `/config` advertises these limits. Empty files use an empty R2 object and still receive a SHA-256 and analysis record.

## Schema, criteria and source contracts

`GET /files/{id}/schemas?download=1` returns the observed Draft 2020-12 JSON Schema, per-file criteria, results, byte-range evidence, coverage, source SHA-256 and pending review/classification status. Full small JSON can generate nested field/type schemas. CSV/TSV inference excludes incomplete trailing sampled rows, reports inconsistent widths, malformed quoting and duplicate/blank headers, and retains string cell types. Plain text has a string schema and stores a short preview. Binary formats have a **metadata envelope schema**, not a schema for unparsed PDF/image/archive contents.

Inspection is limited to 64 KiB. JSON larger than that has explicit prefix-only coverage and does not receive a complete inferred JSON object schema. The Worker applies topic rules to readable samples. Image OCR, PDF reading and archive sampling can supply extracted evidence from the private runner. Signature matches identify probable containers and do not verify their integrity.

Each schema criterion has a stable rule ID, target field, operator, expected condition, `pass`/`fail`/`unknown`, reason and byte range. Schemas are grouped by SHA-256 of canonical schema JSON, so differing types/nesting do not merge merely because column names match. `/schemas` lists at most 200 groups; `/files?schema={fingerprint}` filters matching files, and `/files?type={type}` filters by detected format.

`site/taxonomy.json` contains the existing v1.1.0 vocabulary and `site/topic-rules.json` contains the versioned executable topics. `GET /files?topic=CODE` filters topic candidates. `pending`, `unclassified` and `unsupported` filter classification states. File evidence keeps the `file-analysis-1.0.0` envelope and the chat schema's user-only boundary. Topic candidates may have `classified` status while review stays `pending`; task tags remain empty.

`GET /files/{id}/download` returns the exact original bytes, with the mapped name when supplied. `?name=detected` offers a recognized extension for `.dat`/extensionless names while keeping unknown or ambiguous containers unchanged. This is byte-preserving naming, not decryption or reconstruction. Original basename and mapped basename are visible separately; duplicate names retain distinct IDs.

`GET /files/{id}/preview` returns the original bytes for supported raster images or PDF up to 20 MiB, or up to 64 KiB of original text. The body is an attachment over the same private access boundary. The UI uses the preview metadata headers to display a typed image or PDF, or render the text literally. Missing originals return `410`, oversized media returns `413`, and unsupported types return `415`. The download route remains available for saved originals.

`POST /files/{id}/reprocess` applies the current inspection and schema rules to the first 64 KiB of the saved R2 original. It refreshes the analysis under the same file ID and keeps the stored name, bytes and SHA-256. Older records can use this route to obtain analysis under the current rules.

`POST /files/{id}/topic-evidence` accepts `{source_sha256, text, extractor, scope:"sampled"}` on the private site. It checks that the digest belongs to the saved file and computes topic matches on the server. Only matched terms and evidence metadata are persisted. The original, schema and other analysis fields are retained. See [the classification workflow](model-free-classification.md) for supported extractors.

## Verification

Run `npm run build`, `npm run verify`, and `node scripts/test-site.mjs`. The integration script uses actual local Miniflare D1 and R2 with synthetic fixtures only, writes results under ignored `test-results/`, and disposes its runtime. It tests file hashes, type/schema evidence, name mapping, large multipart transfers, retries, conflict/checksum rejection, incomplete completion, aborts and query validation.

No original personal files, contents, mapping records or credentials belong in this source checkout. Unfinished upload sessions remain available for explicit resume/abort; automatic expired-session garbage collection is not implemented.
