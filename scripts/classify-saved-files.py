"""Sample the contents of saved originals through the configured private DAT Lab site.

The access token is read from stdin. Only matched rule evidence is kept by the site.
Use a private, temporary directory for the optional two-phase sample file.
"""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

import httpx


ROOT = Path(__file__).resolve().parent.parent
NATIVE = {'text', 'json', 'csv', 'tsv', 'html', 'xml', 'empty'}
SUPPORTED = {'pdf', 'png', 'jpeg', 'gif', 'webp', 'bmp', 'zip', 'ole', 'unknown'}
TEXT_EXTENSIONS = {'.txt', '.md', '.html', '.xml', '.json', '.jsonl', '.csv', '.tsv', '.dat'}
OPTIONS = {'bytes': 65536, 'rows': 200, 'pages': 3, 'ocr_languages': 'eng+chi_sim+chi_tra',
           'timeout': 35, 'memory_mb': 768, 'tika_url': ''}
TEXT_LIMIT = 12000
MIB = 1024 * 1024


def requests(client, method, path, **kwargs):
    for attempt in range(3):
        try:
            response = client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            if error.response.status_code not in {408, 429, 500, 502, 503, 504} or attempt == 2:
                raise
        except httpx.TransportError:
            if attempt == 2:
                raise
        time.sleep(attempt + 1)


def saved_records(client):
    records = {}
    offset = 0
    while True:
        page = requests(client, 'GET', '/files', params={'limit': 200, 'offset': offset})
        for row in page['files']:
            if re.fullmatch(r'[a-f0-9-]{36}', row['id']) and re.fullmatch(r'[a-f0-9]{64}', row['sha256']):
                records[row['id']] = {key: row[key] for key in ('id', 'sha256', 'detected_type', 'file_size')}
        offset += len(page['files'])
        if offset >= page['total'] or not page['files']:
            return list(records.values())


def parse_file(path, options):
    environment = {**os.environ, 'OMP_THREAD_LIMIT': '1', 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'}
    with tempfile.TemporaryFile() as output:
        command = [sys.executable, '-m', 'backend.extraction', str(path), json.dumps(options)]
        with subprocess.Popen(command, cwd=ROOT, stdout=output, stderr=subprocess.DEVNULL,
                              start_new_session=True, env=environment) as process:
            try:
                process.wait(timeout=options['timeout'] + 3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                return {}
        output.seek(0)
        data = output.read(2 * MIB + 1)
        if not data or len(data) > 2 * MIB:
            return {}
        try:
            return json.loads(data)
        except ValueError:
            return {}


def values(item, depth=0):
    if depth > 12:
        return
    if isinstance(item, str):
        if item.strip():
            yield item
    elif isinstance(item, list):
        for child in item:
            yield from values(child, depth + 1)
    elif isinstance(item, dict):
        author = item.get('author')
        role = item.get('role') or (author.get('role') if isinstance(author, dict) else None)
        if isinstance(role, str) and role.lower() not in {'user', 'human'}:
            return
        keys = {'content', 'body', 'message', 'parts', 'text'} if role else item.keys() - {'id', 'filename', 'file_name', 'url', 'path', 'role', 'author', 'type'}
        for key, child in item.items():
            if key in keys:
                yield from values(child, depth + 1)


def bounded_text(parts):
    snippets, used = [], 0
    for part in parts:
        selected = part.strip()[:TEXT_LIMIT - used]
        if selected:
            snippets.append(selected)
            used += len(selected) + 1
        if used >= TEXT_LIMIT:
            break
    return '\n'.join(snippets)


def parsed_text(analysis):
    sample, metadata = analysis.get('sample', []), analysis.get('metadata', {})
    if analysis.get('format') == 'pdf':
        ocr = {row['page']: row.get('ocr_mean_word_confidence') or 0 for row in metadata.get('ocr_pages', [])}
        parts = [row.get('text', '') for row in sample if ocr.get(row['page'], 100) >= 60]
        return bounded_text(parts), 'pdf_sample'
    if analysis.get('status') != 'sampled':
        return '', None
    if (metadata.get('ocr_mean_word_confidence') or 0) >= 60:
        return bounded_text(row.get('ocr_text', '') for row in sample), 'image_ocr'
    if analysis.get('family') == 'document':
        return bounded_text(row.get('text', '') for row in sample), 'document_sample'
    if analysis.get('family') == 'tabular':
        return bounded_text(values(sample)), 'document_sample'
    return '', None


def archive_text(path, directory, options):
    parts, size, count = [], 0, 0
    try:
        with ZipFile(path) as archive:
            for member in archive.infolist():
                if member.is_dir() or member.flag_bits & 1 or Path(member.filename).suffix.lower() not in TEXT_EXTENSIONS:
                    continue
                if not 0 < member.file_size <= MIB or member.file_size > 100 * max(1, member.compress_size):
                    continue
                count += 1
                size += member.file_size
                if count > 5 or size > 3 * MIB:
                    break
                target = directory / 'member.dat'
                try:
                    with archive.open(member) as raw:
                        data = raw.read(MIB + 1)
                    if len(data) != member.file_size:
                        continue
                    target.write_bytes(data)
                    text, _ = parsed_text(parse_file(target, {**options, 'pages': 1, 'timeout': 8}))
                    parts.append(text)
                except (BadZipFile, OSError, RuntimeError, NotImplementedError):
                    continue
                finally:
                    target.unlink(missing_ok=True)
    except (BadZipFile, OSError):
        pass
    return bounded_text(parts)


def prepare_sample(client, file, options):
    if file['detected_type'] in NATIVE or file['detected_type'] not in SUPPORTED:
        return {}, 'worker_sample'
    if file['file_size'] > 40 * MIB:
        return {}, 'sample_limit'
    with tempfile.TemporaryDirectory(prefix='dat-topic-original-') as temp:
        directory = Path(temp)
        original = directory / 'original.dat'
        digest, size = sha256(), 0
        with client.stream('GET', f"/files/{file['id']}/download") as response, original.open('wb') as output:
            response.raise_for_status()
            for chunk in response.iter_bytes(65536):
                size += len(chunk)
                if size > file['file_size']:
                    return {}, 'integrity_error'
                digest.update(chunk)
                output.write(chunk)
        if size != file['file_size'] or digest.hexdigest() != file['sha256']:
            return {}, 'integrity_error'
        analysis = parse_file(original, options)
        text, extractor = parsed_text(analysis)
        if analysis.get('format') == 'zip':
            text, extractor = archive_text(original, directory, options), 'archive_sample'
        if not text:
            return {}, 'no_extracted_text'
        return {'source_sha256': file['sha256'], 'text': text, 'extractor': extractor,
                'scope': 'sampled'}, extractor


def stage_samples(client, path, workers, languages):
    grouped = defaultdict(list)
    for row in saved_records(client):
        grouped[row['sha256']].append(row)
    summary = Counter()

    def collect(group):
        try:
            return prepare_sample(client, group[0], {**OPTIONS, 'ocr_languages': languages})
        except (OSError, httpx.HTTPError, ValueError):
            return {}, 'extract_error'

    with open(path, 'x', encoding='utf-8', opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for group, (evidence, status) in zip(grouped.values(), pool.map(collect, grouped.values())):
                summary[status] += len(group)
                for file in group:
                    output.write(json.dumps({'id': file['id'], 'evidence': evidence}, ensure_ascii=False) + '\n')
                if sum(summary.values()) % 25 == 0:
                    print(f'Sampled or queued {sum(summary.values())} files', flush=True)
    print(json.dumps({'sample_preparation': dict(summary)}, ensure_ascii=False), flush=True)


def apply_samples(client, path, workers):
    summary = Counter()
    methods = Counter()

    def apply(row):
        file_id, evidence = row['id'], row['evidence']
        if not re.fullmatch(r'[a-f0-9-]{36}', file_id):
            return 'invalid_id', 'error'
        try:
            if evidence:
                result = requests(client, 'POST', f'/files/{file_id}/topic-evidence', json=evidence)
            else:
                result = requests(client, 'POST', f'/files/{file_id}/reprocess')
            return result['analysis']['classification']['status'], evidence.get('extractor', 'worker_sample')
        except (httpx.HTTPError, KeyError, ValueError) as error:
            status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else type(error).__name__
            return f'error:{status}', 'error'

    with path.open(encoding='utf-8') as source, ThreadPoolExecutor(max_workers=workers) as pool:
        for status, method in pool.map(apply, (json.loads(line) for line in source)):
            summary[status] += 1
            methods[method] += 1
            if sum(summary.values()) % 50 == 0:
                print(f'Applied {sum(summary.values())} classifications', flush=True)
    print(json.dumps({'results': dict(summary), 'methods': dict(methods)}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['prepare', 'apply'])
    parser.add_argument('site')
    parser.add_argument('sample_file', type=Path)
    parser.add_argument('--workers', type=int, default=4, choices=range(1, 9))
    parser.add_argument('--languages', default=OPTIONS['ocr_languages'])
    args = parser.parse_args()
    site = urlsplit(args.site)
    if site.scheme != 'https' or not (site.hostname or '').endswith('.chatgpt.site') or site.path not in {'', '/'} or site.port or site.username:
        parser.error('Specify an HTTPS chatgpt.site origin.')
    token = sys.stdin.readline().strip()
    if not token:
        parser.error('Pass the Sites access token on stdin.')
    with httpx.Client(base_url=args.site, timeout=45, follow_redirects=False,
                      headers={'OAI-Sites-Authorization': 'Bearer ' + token}) as client:
        if args.operation == 'prepare':
            stage_samples(client, args.sample_file, args.workers, args.languages)
        else:
            apply_samples(client, args.sample_file, args.workers)


if __name__ == '__main__':
    main()
