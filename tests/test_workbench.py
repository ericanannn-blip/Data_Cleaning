"""Comprehensive blueprint & end-to-end verification suite for the Model-Free Memory Workbench.

Covers Phases 1-5 of docs/DESIGN_BLUEPRINT.md:
- Original file immutability (byte-identical raw uploads across reverse, extraction, preview, review, rerun, export)
- Phase 1: Multi-conversation JSON/JSONL streaming split (ChatGPT branching mapping DAG, messages[], JSONL, generic_array)
- Phase 2: Safe reverse cache (single-byte XOR, GZIP/BZIP2/XZ/ZLIB decompression) & all-format rich previews
- Phase 3: Modular extractors & deterministic image heuristics (EXIF photo, screenshot, OCR scan, textless visual, QR, pHash)
- Phase 4: Draft 2020-12 Clause Schema Engine (universal + type-specific clauses, evidence, 4 certainty states)
- Phase 5: Split-screen review API, audit history chain (superseded_by), batch review, rule overrides & dual-track export
- Security & Auth: Bearer auth on all protected routes, XSS/HTML escaping, zip-slip/bomb bounds, zero-LLM/VLM codebase audit
"""

from __future__ import annotations

import ast
import bz2
from dataclasses import replace
import gzip
import hashlib
import io
import json
import lzma
import math
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import tempfile
import unittest
import wave
import xml.sax.saxutils as saxutils
import zipfile
import zlib

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

REPO_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Pure-Python Deterministic Synthetic Binary & Document Fixture Generators
# ---------------------------------------------------------------------------

def make_qr_v1_l_png(payload: bytes) -> bytes:
    """Synthesize a valid Version 1-L (21x21) QR code PNG in pure Python + Pillow."""
    if len(payload) > 17:
        raise ValueError("Version 1-L byte mode supports at most 17 bytes")

    exp = [0] * 512
    log = [0] * 256
    val = 1
    for idx in range(255):
        exp[idx] = val
        log[val] = idx
        val <<= 1
        if val & 0x100:
            val ^= 0x11D
    for idx in range(255, 512):
        exp[idx] = exp[idx - 255]

    def gf_mul(a: int, b: int) -> int:
        return 0 if (a == 0 or b == 0) else exp[log[a] + log[b]]

    gen = [1]
    for idx in range(7):
        nxt = [0] * (len(gen) + 1)
        root = exp[idx]
        for j, coef in enumerate(gen):
            nxt[j] ^= coef
            nxt[j + 1] ^= gf_mul(coef, root)
        gen = nxt

    bits = "0100" + f"{len(payload):08b}" + "".join(f"{b:08b}" for b in payload) + "0000"
    while len(bits) % 8:
        bits += "0"
    data = [int(bits[i : i + 8], 2) for i in range(0, len(bits), 8)]
    pad_bytes = (0xEC, 0x11)
    base_len = len(data)
    while len(data) < 19:
        data.append(pad_bytes[(len(data) - base_len) % 2])

    msg = data + [0] * 7
    for idx in range(19):
        coef = msg[idx]
        if coef != 0:
            for j in range(1, 8):
                msg[idx + j] ^= gf_mul(gen[j], coef)
    codewords = data + msg[19:]
    stream = [int(bit) for cw in codewords for bit in f"{cw:08b}"]

    size_n = 21
    mat: list[list[int | None]] = [[None] * size_n for _ in range(size_n)]

    def place_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = r0 + dr, c0 + dc
                if 0 <= rr < size_n and 0 <= cc < size_n:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_inner = 2 <= dr <= 4 and 2 <= dc <= 4
                    mat[rr][cc] = 1 if (in_outer and (on_border or in_inner)) else 0

    place_finder(0, 0)
    place_finder(0, size_n - 7)
    place_finder(size_n - 7, 0)
    for idx in range(8, size_n - 8):
        mat[6][idx] = 1 if idx % 2 == 0 else 0
        mat[idx][6] = 1 if idx % 2 == 0 else 0
    mat[13][8] = 1

    fmt_bits = [int(ch) for ch in "111011111000100"]  # Level L, Mask 0
    fmt_coords_1 = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    fmt_coords_2 = [
        (20, 8), (19, 8), (18, 8), (17, 8), (16, 8), (15, 8), (14, 8),
        (8, 13), (8, 14), (8, 15), (8, 16), (8, 17), (8, 18), (8, 19), (8, 20),
    ]
    for (rr, cc), bit in zip(fmt_coords_1, fmt_bits):
        mat[rr][cc] = bit
    for (rr, cc), bit in zip(fmt_coords_2, fmt_bits):
        mat[rr][cc] = bit

    bit_idx = 0
    col = size_n - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size_n - 1, -1, -1) if upward else range(size_n)
        for rr in rows:
            for cc in (col, col - 1):
                if mat[rr][cc] is None:
                    bit = stream[bit_idx] if bit_idx < len(stream) else 0
                    bit_idx += 1
                    if (rr + cc) % 2 == 0:
                        bit ^= 1
                    mat[rr][cc] = bit
        upward = not upward
        col -= 2

    scale = 10
    quiet = 4
    img_px = (size_n + 2 * quiet) * scale
    img = Image.new("RGB", (img_px, img_px), "white")
    pixels = img.load()
    for rr in range(size_n):
        for cc in range(size_n):
            if mat[rr][cc]:
                for dy in range(scale):
                    for dx in range(scale):
                        pixels[(cc + quiet) * scale + dx, (rr + quiet) * scale + dy] = (0, 0, 0)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def make_camera_exif_jpeg(width: int = 640, height: int = 480) -> bytes:
    """Continuous-tone RGB camera photo with authentic EXIF Make/Model/ISO/DateTimeOriginal."""
    img = Image.new("RGB", (width, height))
    px = img.load()
    for y in range(height):
        for x in range(width):
            r = (x * 210) // width + int(25 * math.sin(y / 19.0))
            g = (y * 190) // height + int(25 * math.cos(x / 23.0))
            b = ((x + y) * 160) // (width + height) + 40
            px[x, y] = (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))
    exif = img.getexif()
    exif[0x010F] = "Canon"
    exif[0x0110] = "Canon EOS R5"
    exif[0x0132] = "2026:10:15 14:22:10"
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[0x9003] = "2026:10:15 14:22:10"  # DateTimeOriginal
    exif_ifd[0x8827] = 200  # ISOSpeedRatings
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90, exif=exif.tobytes())
    return buf.getvalue()


def make_screenshot_png(width: int = 1280, height: int = 720) -> bytes:
    """Synthetic flat-palette desktop UI screenshot (16:9) with PNG tEXt/iTXt chunks."""
    img = Image.new("RGB", (width, height), (246, 248, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width, 44], fill=(30, 41, 59))
    draw.rectangle([0, 45, 240, height], fill=(226, 232, 240))
    draw.rectangle([270, 80, width - 40, 320], fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    draw.rectangle([270, 350, width - 40, height - 40], fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    draw.rectangle([300, 120, 560, 260], fill=(59, 130, 246))
    draw.rectangle([600, 160, 860, 260], fill=(16, 185, 129))

    png_info = PngImagePlugin.PngInfo()
    png_info.add_text("Software", "Screenshot Utility")
    png_info.add_itxt("Comment", "UI Workbench Capture")
    buf = io.BytesIO()
    img.save(buf, format="PNG", pnginfo=png_info)
    return buf.getvalue()


def _load_font(size: int = 44):
    for candidate in (
        "DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_scanned_text_png(lines: list[str]) -> bytes:
    """High-contrast black-on-white scanned document PNG readable by Tesseract OCR."""
    img = Image.new("RGB", (1100, 120 + 80 * len(lines)), "white")
    draw = ImageDraw.Draw(img)
    font = _load_font(42)
    for idx, line in enumerate(lines):
        draw.text((40, 45 + idx * 75), line, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_pure_visual_image_png(variant: str = "base") -> bytes:
    """Pure-visual textless image for testing zero-hallucination & pHash clustering.

    - 'base': distinct asymmetric smooth gradient + circles (zero text, zero QR)
    - 'near_dup': identical visual scene with tiny 2-pixel perturbation (distinct SHA-256, near-0 pHash distance)
    - 'distinct': completely different frequency pattern (high pHash Hamming distance)
    """
    width, height = 320, 240
    img = Image.new("RGB", (width, height))
    px = img.load()
    if variant in ("base", "near_dup"):
        for y in range(height):
            for x in range(width):
                r = 40 + (180 if x < width // 2 and y < height * 2 // 3 else 30)
                g = 60 + (y * 140) // height
                b = 90 + (x * 130) // width
                px[x, y] = (r, g, b)
        draw = ImageDraw.Draw(img)
        draw.ellipse([170, 110, 290, 220], fill=(230, 150, 60))
        if variant == "near_dup":
            px[5, 5] = (41, 61, 91)
            px[315, 235] = (39, 199, 219)
    else:
        for y in range(height):
            for x in range(width):
                checker = ((x // 28) + (y // 28)) % 2
                val = 235 if checker == 0 else 25
                px[x, y] = (val, 255 - val, (val + 90) % 256)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_pdf_bytes(lines: list[str]) -> bytes:
    """Create a valid PDF with real extractable text streams via pypdf."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=420, height=300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    ops = ["BT /F1 14 Tf 30 250 Td"]
    for idx, line in enumerate(lines):
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx > 0:
            ops.append("0 -24 Td")
        ops.append(f"({safe}) Tj")
    ops.append("ET")
    stream = DecodedStreamObject()
    stream.set_data("\n".join(ops).encode("latin-1", errors="replace"))
    page[NameObject("/Contents")] = stream
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def make_docx_bytes(heading: str, paragraphs: list[str], table_rows: list[list[str]]) -> bytes:
    """Create a valid Word .docx container with Heading, paragraphs, and a table."""
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body_parts = [
        f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{saxutils.escape(heading)}</w:t></w:r></w:p>'
    ]
    for para in paragraphs:
        body_parts.append(f"<w:p><w:r><w:t>{saxutils.escape(para)}</w:t></w:r></w:p>")
    if table_rows:
        tr_xml = []
        for row in table_rows:
            tcs = "".join(
                f"<w:tc><w:p><w:r><w:t>{saxutils.escape(str(cell))}</w:t></w:r></w:p></w:tc>"
                for cell in row
            )
            tr_xml.append(f"<w:tr>{tcs}</w:tr>")
        body_parts.append(f"<w:tbl>{''.join(tr_xml)}</w:tbl>")

    doc_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w_ns}"><w:body>{"".join(body_parts)}</w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{saxutils.escape(heading)}</dc:title>"
        "<dc:creator>DAT Lab Synthetic Suite</dc:creator>"
        "</cp:coreProperties>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("docProps/core.xml", core_xml)
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def make_xlsx_bytes(sheets: dict[str, list[list[object]]]) -> bytes:
    """Create a valid Excel .xlsx workbook via openpyxl."""
    import openpyxl

    wb = openpyxl.Workbook()
    default_ws = wb.active
    for idx, (sheet_name, rows) in enumerate(sheets.items()):
        if idx == 0:
            ws = default_ws
            ws.title = sheet_name
        else:
            ws = wb.create_sheet(title=sheet_name)
        for row in rows:
            ws.append(list(row))
    out = io.BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()


def make_pptx_bytes(slides: list[tuple[str, list[str]]]) -> bytes:
    """Create a valid PowerPoint .pptx container with slide XML text runs."""
    a_ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    p_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        zf.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{p_ns}"/>')
        for idx, (title, bullets) in enumerate(slides, start=1):
            paragraphs = [f"<a:p><a:r><a:t>{saxutils.escape(title)}</a:t></a:r></a:p>"]
            for line in bullets:
                paragraphs.append(f"<a:p><a:r><a:t>{saxutils.escape(line)}</a:t></a:r></a:p>")
            slide_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<p:sld xmlns:p="{p_ns}" xmlns:a="{a_ns}">'
                f"<p:cSld><p:spTree><p:sp><p:txBody>{''.join(paragraphs)}</p:txBody></p:sp></p:spTree></p:cSld>"
                f"</p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml)
    return buf.getvalue()


def make_wav_bytes(duration_sec: float = 0.4, sample_rate: int = 8000) -> bytes:
    """Create a valid PCM 16-bit mono WAV audio buffer."""
    buf = io.BytesIO()
    frame_count = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        frames = b"".join(
            struct.pack("<h", int(10000 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate)))
            for i in range(frame_count)
        )
        wav_file.writeframes(frames)
    return buf.getvalue()


def make_chatgpt_conversations_json() -> tuple[bytes, dict[str, str]]:
    """Build multi-conversation ChatGPT export JSON with a branching mapping DAG + current_node."""
    u1_text = "请帮我检查这段以太坊智能合约 Solidity 代码的链上交易重入风险"
    u2_text = "请继续修复这个区块链合约函数并给出排错步骤"
    abandoned_marker = "ABANDONED_BRANCH_SHOULD_NEVER_BE_IN_ACTIVE_PATH_99182"

    conversations = [
        {
            "id": "conv-branch-001",
            "title": "以太坊智能合约排错",
            "create_time": 1760000000.0,
            "current_node": "node-a2",
            "mapping": {
                "node-root": {
                    "id": "node-root",
                    "parent": None,
                    "children": ["node-u1"],
                    "message": None,
                },
                "node-u1": {
                    "id": "node-u1",
                    "parent": "node-root",
                    "children": ["node-abandoned", "node-a1"],
                    "message": {
                        "id": "msg-u1",
                        "author": {"role": "user"},
                        "create_time": 1760000010.0,
                        "content": {"content_type": "text", "parts": [u1_text]},
                    },
                },
                "node-abandoned": {
                    "id": "node-abandoned",
                    "parent": "node-u1",
                    "children": [],
                    "message": {
                        "id": "msg-abandoned",
                        "author": {"role": "assistant"},
                        "create_time": 1760000020.0,
                        "content": {"content_type": "text", "parts": [abandoned_marker]},
                    },
                },
                "node-a1": {
                    "id": "node-a1",
                    "parent": "node-u1",
                    "children": ["node-u2"],
                    "message": {
                        "id": "msg-a1",
                        "author": {"role": "assistant"},
                        "create_time": 1760000030.0,
                        "content": {"content_type": "text", "parts": ["检测到外部调用先于状态更新。"]},
                    },
                },
                "node-u2": {
                    "id": "node-u2",
                    "parent": "node-a1",
                    "children": ["node-a2"],
                    "message": {
                        "id": "msg-u2",
                        "author": {"role": "user"},
                        "create_time": 1760000040.0,
                        "content": {"content_type": "text", "parts": [u2_text]},
                    },
                },
                "node-a2": {
                    "id": "node-a2",
                    "parent": "node-u2",
                    "children": [],
                    "message": {
                        "id": "msg-a2",
                        "author": {"role": "assistant"},
                        "create_time": 1760000050.0,
                        "content": {"content_type": "text", "parts": ["已采用 Checks-Effects-Interactions 模式修复。"]},
                    },
                },
            },
        },
        {
            "id": "conv-college-002",
            "title": "本科大学申请文书规划",
            "create_time": 1760001000.0,
            "current_node": "c2-a1",
            "mapping": {
                "c2-root": {"id": "c2-root", "parent": None, "children": ["c2-u1"], "message": None},
                "c2-u1": {
                    "id": "c2-u1",
                    "parent": "c2-root",
                    "children": ["c2-a1"],
                    "message": {
                        "id": "c2-msg-u1",
                        "author": {"role": "user"},
                        "create_time": 1760001010.0,
                        "content": {
                            "content_type": "text",
                            "parts": ["请帮我制定大学申请 college application 和申请文书 admissions essay 的日程规划。"],
                        },
                    },
                },
                "c2-a1": {
                    "id": "c2-a1",
                    "parent": "c2-u1",
                    "children": [],
                    "message": {
                        "id": "c2-msg-a1",
                        "author": {"role": "assistant"},
                        "create_time": 1760001020.0,
                        "content": {"content_type": "text", "parts": ["这是按月拆解的申请准备计划。"]},
                    },
                },
            },
        },
        {
            "id": "conv-nocurrent-003",
            "title": "无 current_node 拓扑回退测试",
            "create_time": 1760002000.0,
            "mapping": {
                "c3-u1": {
                    "id": "c3-u1",
                    "parent": None,
                    "children": ["c3-a1"],
                    "message": {
                        "id": "c3-msg-u1",
                        "author": {"role": "user"},
                        "create_time": 1760002010.0,
                        "content": {"content_type": "text", "parts": ["请把这段微积分导数定义翻译成英文。"]},
                    },
                },
                "c3-a1": {
                    "id": "c3-a1",
                    "parent": "c3-u1",
                    "children": [],
                    "message": {
                        "id": "c3-msg-a1",
                        "author": {"role": "assistant"},
                        "create_time": 1760002020.0,
                        "content": {"content_type": "text", "parts": ["Here is the calculus derivative definition."]},
                    },
                },
            },
        },
    ]
    meta = {
        "u1_text": u1_text,
        "u2_text": u2_text,
        "abandoned_marker": abandoned_marker,
        "expected_conv1_user_chars": str(len(u1_text) + len(u2_text)),
    }
    return json.dumps(conversations, ensure_ascii=False).encode("utf-8"), meta


# ---------------------------------------------------------------------------
# Base Test Harness
# ---------------------------------------------------------------------------

class WorkbenchTestBase(unittest.TestCase):
    """Shared test harness setting up isolated SQLite WAL, raw upload_dir, and reverse_cache_dir."""

    def setUp(self) -> None:
        from fastapi.testclient import TestClient
        from backend.config import Settings
        from backend.main import create_app

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = Settings(
            self.root / "metadata" / "app.db",
            self.root / "private" / "raw",
            worker_enabled=False,
        )
        self.app = create_app(self.settings)
        self.client = self.enterContext(TestClient(self.app))
        self.storage = self.app.state.storage
        self.worker = self.app.state.worker

    def upload_files(self, entries: list[tuple[str, bytes]], headers: dict[str, str] | None = None) -> list[dict]:
        resp = self.client.post(
            "/files",
            headers=headers or {},
            files=[("files", (name, payload, "application/octet-stream")) for name, payload in entries],
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["files"]

    def drain_worker(self, max_steps: int = 50) -> int:
        processed = 0
        while processed < max_steps and self.worker.run_once():
            processed += 1
        return processed

    def snapshot_raw_uploads(self) -> dict[str, tuple[str, bytes, int, int]]:
        """Capture (sha256, bytes, st_size, st_mtime_ns) for every file in upload_dir."""
        snap: dict[str, tuple[str, bytes, int, int]] = {}
        for path in sorted(self.settings.upload_dir.iterdir()):
            self.assertTrue(path.is_file(), f"Unexpected non-file in upload_dir: {path}")
            stat = path.stat()
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            snap[path.name] = (digest, raw, stat.st_size, stat.st_mtime_ns)
        return snap

    def assert_raw_uploads_unchanged(self, before: dict[str, tuple[str, bytes, int, int]]) -> None:
        after = self.snapshot_raw_uploads()
        self.assertEqual(
            set(before.keys()),
            set(after.keys()),
            "Set of files in upload_dir changed — reverse/export artifacts must never touch upload_dir!",
        )
        for name, (sha_before, bytes_before, size_before, mtime_before) in before.items():
            sha_after, bytes_after, size_after, mtime_after = after[name]
            self.assertEqual(sha_before, sha_after, f"SHA-256 mutated for {name}")
            self.assertEqual(bytes_before, bytes_after, f"Raw bytes mutated for {name}")
            self.assertEqual(size_before, size_after, f"File size mutated for {name}")
            self.assertEqual(mtime_before, mtime_after, f"File mtime_ns mutated for {name}")


# ---------------------------------------------------------------------------
# 0. Strict Zero-LLM/VLM Codebase Audit & Schema v3 Contract
# ---------------------------------------------------------------------------

class ZeroModelAndSchemaAuditTests(WorkbenchTestBase):
    FORBIDDEN_LLM_PACKAGES = {
        "openai",
        "anthropic",
        "google.genai",
        "google.generativeai",
        "vertexai",
        "litellm",
        "langchain",
        "langchain_core",
        "langchain_openai",
        "llama_index",
        "ollama",
        "transformers",
        "torch",
        "torchvision",
        "cohere",
        "mistralai",
        "groq",
        "deepseek",
        "vllm",
        "huggingface_hub",
    }
    FORBIDDEN_API_DOMAINS = (
        "api.openai.com",
        "api.anthropic.com",
        "generativelanguage.googleapis.com",
        "openrouter.ai",
        "api.deepseek.com",
        "api.groq.com",
        "api.together.xyz",
        "api.cohere.ai",
        "api.mistral.ai",
    )

    def test_strict_zero_llm_vlm_in_backend_and_requirements(self) -> None:
        backend_dir = REPO_ROOT / "backend"
        py_files = sorted(backend_dir.rglob("*.py"))
        self.assertGreaterEqual(len(py_files), 8)

        for py_path in py_files:
            source = py_path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, self.FORBIDDEN_LLM_PACKAGES, f"Forbidden LLM import in {py_path}: {alias.name}")
                        self.assertNotIn(alias.name, self.FORBIDDEN_LLM_PACKAGES, f"Forbidden LLM import in {py_path}: {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertNotIn(top, self.FORBIDDEN_LLM_PACKAGES, f"Forbidden LLM import in {py_path}: {node.module}")
                    self.assertNotIn(node.module, self.FORBIDDEN_LLM_PACKAGES, f"Forbidden LLM import in {py_path}: {node.module}")
            lowered = source.lower()
            for domain in self.FORBIDDEN_API_DOMAINS:
                self.assertNotIn(domain, lowered, f"Forbidden LLM API endpoint {domain} found in {py_path}")

        for req_name in ("requirements.txt", "requirements-lock.txt", "requirements-science.txt"):
            req_text = (REPO_ROOT / req_name).read_text(encoding="utf-8").lower()
            for pkg in self.FORBIDDEN_LLM_PACKAGES:
                self.assertNotRegex(req_text, rf"(?m)^{re.escape(pkg)}\b", f"Forbidden package {pkg} in {req_name}")

    def test_sqlite_wal_schema_v3_tables_and_backward_compatible_file_responses(self) -> None:
        self.assertIsNotNone(self.settings.reverse_cache_dir)
        self.assertTrue(Path(self.settings.reverse_cache_dir).is_dir())
        with sqlite3.connect(self.settings.database_path) as conn:
            journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
            user_ver = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            self.assertEqual(journal.lower(), "wal")
            self.assertEqual(user_ver, 4)
            for expected_table in (
                "files",
                "batches",
                "batch_items",
                "jobs",
                "analyses",
                "memory_items",
                "item_clauses",
                "clause_reviews",
                "rule_overrides",
                "induced_schemas",
            ):
                self.assertIn(expected_table, tables)

            for table_name, required_cols in (
                (
                    "memory_items",
                    {
                        "id", "parent_file_id", "item_index", "external_id", "title",
                        "source_format", "created_time", "turn_count", "user_char_count",
                        "content_sha256", "preview_json", "extracted_text",
                    },
                ),
                (
                    "item_clauses",
                    {
                        "id", "target_type", "target_id", "clause_key", "clause_group",
                        "value_json", "certainty", "rule_id", "rule_version", "evidence_json", "updated_at",
                    },
                ),
                (
                    "clause_reviews",
                    {
                        "id", "clause_id", "target_type", "target_id", "clause_key",
                        "decision", "final_value_json", "reviewer_note", "batch_group_key",
                        "reviewed_at", "superseded_by",
                    },
                ),
                (
                    "rule_overrides",
                    {
                        "id", "axis", "code", "strength", "term",
                        "enabled", "created_from_review_id", "created_at",
                    },
                ),
            ):
                cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})")}
                self.assertTrue(required_cols.issubset(cols), f"{table_name} missing {required_cols - cols}")

        cfg = self.client.get("/config").json()
        self.assertTrue(cfg.get("memory_workbench"))
        self.assertTrue(cfg.get("review_queue"))
        self.assertTrue(cfg.get("dual_export"))

        uploaded = self.upload_files([("sample.dat", b'{"hello": "world"}')])[0]
        self.drain_worker()
        default_detail = self.client.get(f'/files/{uploaded["id"]}').json()
        self.assertNotIn("workbench_summary", default_detail)
        wb_detail = self.client.get(f'/files/{uploaded["id"]}?include_workbench=true').json()
        self.assertIn("workbench_summary", wb_detail)
        for key in ("real_type", "reverse_status", "memory_item_count", "pending_clause_count", "review_status"):
            self.assertIn(key, wb_detail["workbench_summary"])


# ---------------------------------------------------------------------------
# 1. Original Immutability End-to-End Lifecycle Test
# ---------------------------------------------------------------------------

class OriginalImmutabilityTests(WorkbenchTestBase):
    def test_raw_uploads_remain_100_percent_byte_identical_across_entire_workbench_lifecycle(self) -> None:
        from backend.manage import verify

        png_bytes = make_scanned_text_png(["BLOCKCHAIN ETHEREUM SMART CONTRACT"])
        xor_png = bytes(b ^ 0x5A for b in png_bytes)
        gz_pdf = gzip.compress(make_pdf_bytes(["College application admissions essay"]))
        docx_dat = make_docx_bytes("系统架构方案", ["人工智能与机器学习工程设计。"], [["组件", "状态"], ["Extractor", "OK"]])
        chat_json, _ = make_chatgpt_conversations_json()
        visual_png = make_pure_visual_image_png("base")

        files = self.upload_files(
            [
                ("xor_image.dat", xor_png),
                ("compressed_paper.dat", gz_pdf),
                ("disguised_word.dat", docx_dat),
                ("conversations.json", chat_json),
                ("pure_visual.dat", visual_png),
            ]
        )
        baseline = self.snapshot_raw_uploads()
        self.assertEqual(len(baseline), 5)

        # 1. Extraction, reverse caching, JSON memory splitting, clause generation
        self.assertEqual(self.drain_worker(), 5)
        self.assert_raw_uploads_unchanged(baseline)

        # 2. Raw preview, reversed preview, rich preview, clauses, memory endpoints
        for rec in files:
            fid = rec["id"]
            self.client.get(f"/files/{fid}/preview")
            self.client.get(f"/files/{fid}/preview?reversed=1")
            rich = self.client.get(f"/files/{fid}/rich-preview")
            self.assertEqual(rich.status_code, 200, rich.text)
            clauses = self.client.get(f"/files/{fid}/clauses")
            self.assertEqual(clauses.status_code, 200, clauses.text)
            self.client.get(f"/files/{fid}/memories")
        self.assert_raw_uploads_unchanged(baseline)

        # 3. Review queue, decision + learn_rule + rerun, reprocess
        queue = self.client.get("/reviews/queue").json()
        if queue.get("items"):
            first_item = queue["items"][0]
            decision_resp = self.client.post(
                "/reviews/decision",
                json={
                    "target_type": first_item["target_type"],
                    "target_id": first_item["target_id"],
                    "clause_key": first_item["clause_key"],
                    "decision": "unclassifiable",
                    "reviewer_note": "Immutability audit check",
                },
            )
            self.assertIn(decision_resp.status_code, (200, 201), decision_resp.text)

        rule_resp = self.client.post(
            "/rules/overrides",
            json={"axis": "topic", "code": "STEM", "strength": "strong", "term": "超导量子比特"},
        )
        self.assertIn(rule_resp.status_code, (200, 201), rule_resp.text)
        self.assert_raw_uploads_unchanged(baseline)

        reproc = self.client.post(f'/files/{files[0]["id"]}/reprocess')
        self.assertEqual(reproc.status_code, 202)
        self.drain_worker()
        self.assert_raw_uploads_unchanged(baseline)

        # 4. Dual-track exports (JSONL, JSON, and restored ZIP package)
        m_jsonl = self.client.get("/exports/manifest?format=jsonl")
        self.assertEqual(m_jsonl.status_code, 200, m_jsonl.text)
        m_json = self.client.get("/exports/manifest?format=json")
        self.assertEqual(m_json.status_code, 200, m_json.text)
        pkg = self.client.get("/exports/package")
        self.assertEqual(pkg.status_code, 200)
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(pkg.content)))

        self.assert_raw_uploads_unchanged(baseline)
        self.assertTrue(verify(self.storage)["ok"])


# ---------------------------------------------------------------------------
# 2. Phase 1 — Multi-Conversation JSON / JSONL Streaming Split
# ---------------------------------------------------------------------------

class Phase1MultiConversationJsonTests(WorkbenchTestBase):
    def test_chatgpt_mapping_dag_reconstruction_memories_api_and_reprocess_stability(self) -> None:
        chat_bytes, meta = make_chatgpt_conversations_json()
        uploaded = self.upload_files([("conversations.json", chat_bytes)])[0]
        self.drain_worker()

        # Verify file-scoped and global /memories listing
        by_file = self.client.get(f'/files/{uploaded["id"]}/memories').json()
        all_mem = self.client.get("/memories?source_format=chatgpt_mapping").json()
        self.assertEqual(by_file["total"], 3)
        self.assertEqual(all_mem["total"], 3)

        items = sorted(by_file["items"], key=lambda it: it["item_index"])
        conv1 = items[0]
        self.assertEqual(conv1["source_format"], "chatgpt_mapping")
        self.assertEqual(conv1["title"], "以太坊智能合约排错")
        self.assertEqual(conv1["turn_count"], 4)
        self.assertEqual(conv1["user_char_count"], int(meta["expected_conv1_user_chars"]))
        self.assertTrue(conv1["content_sha256"])

        # Inspect full conversation preview cards via /memories/{id}
        detail = self.client.get(f'/memories/{conv1["id"]}').json()
        detail_dump = json.dumps(detail, ensure_ascii=False)
        self.assertIn(meta["u1_text"], detail_dump)
        self.assertIn(meta["u2_text"], detail_dump)
        self.assertNotIn(
            meta["abandoned_marker"],
            detail_dump,
            "Linear turn reconstruction from current_node must exclude abandoned sibling branches!",
        )
        preview = detail.get("preview") or json.loads(detail.get("preview_json", "{}"))
        messages = preview.get("messages", [])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user", "assistant"])

        # Fallback conversation without current_node also reconstructed 2 turns
        conv3_detail = self.client.get(f'/memories/{items[2]["id"]}').json()
        self.assertEqual(conv3_detail["turn_count"], 2)

        # Search filtering on /memories
        filtered = self.client.get("/memories", params={"q": "智能合约"}).json()
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["items"][0]["id"], conv1["id"])

        # Reprocess stability: memory_item IDs remain stable across parent file reprocess
        original_ids = [it["id"] for it in items]
        self.assertEqual(self.client.post(f'/files/{uploaded["id"]}/reprocess').status_code, 202)
        self.drain_worker()
        after_items = sorted(
            self.client.get(f'/files/{uploaded["id"]}/memories').json()["items"],
            key=lambda it: it["item_index"],
        )
        self.assertEqual([it["id"] for it in after_items], original_ids)

    def test_claude_openai_messages_array_jsonl_and_generic_array_formats(self) -> None:
        claude_export = json.dumps(
            [
                {
                    "uuid": "claude-001",
                    "name": "睡眠健康咨询",
                    "created_at": "2026-10-10T08:00:00Z",
                    "chat_messages": [
                        {"sender": "human", "text": "如何改善睡眠卫生与均衡饮食习惯？"},
                        {"sender": "assistant", "text": "建议保持固定作息与膳食营养均衡。"},
                    ],
                },
                {
                    "uuid": "openai-002",
                    "title": "Python 排错记录",
                    "messages": [
                        {"role": "user", "content": "请帮我修复这个 Python 数据库迁移报错。"},
                        {"role": "assistant", "content": "请检查连接配置和迁移脚本版本。"},
                    ],
                },
            ],
            ensure_ascii=False,
        ).encode("utf-8")

        jsonl_export = "\n".join(
            [
                json.dumps(
                    {
                        "id": "jl-1",
                        "title": "微积分练习",
                        "messages": [
                            {"role": "user", "content": "求二次函数与微积分导数极值"},
                            {"role": "assistant", "content": "令导数为零求解驻点。"},
                        ],
                    },
                    ensure_ascii=False,
                ),
                json.dumps(
                    {
                        "id": "jl-2",
                        "title": "社团招新公告",
                        "messages": [
                            {"role": "user", "content": "起草一份学生会社团招新会议公告"},
                            {"role": "assistant", "content": "以下是学生会招新通知草稿。"},
                        ],
                    },
                    ensure_ascii=False,
                ),
            ]
        ).encode("utf-8")

        generic_array = json.dumps(
            [
                {"id": "note-1", "title": "宏观经济笔记", "body": "通货膨胀与利率对股票市场及财务报表的影响分析。"},
                {"id": "note-2", "title": "文学修辞摘录", "body": "现代文学分析中的人物塑造与修辞手法总结。"},
            ],
            ensure_ascii=False,
        ).encode("utf-8")

        f_msgs, f_jsonl, f_gen = self.upload_files(
            [
                ("claude_conversations.json", claude_export),
                ("memories.jsonl", jsonl_export),
                ("notes_array.dat", generic_array),
            ]
        )
        self.drain_worker()

        m_msgs = self.client.get(f'/files/{f_msgs["id"]}/memories').json()
        self.assertEqual(m_msgs["total"], 2)
        self.assertTrue(all(it["source_format"] == "messages_array" for it in m_msgs["items"]))
        self.assertTrue(all(it["turn_count"] == 2 for it in m_msgs["items"]))
        self.assertTrue(all(it["user_char_count"] > 0 for it in m_msgs["items"]))

        m_jsonl = self.client.get(f'/files/{f_jsonl["id"]}/memories').json()
        self.assertEqual(m_jsonl["total"], 2)
        self.assertTrue(all(it["source_format"] == "jsonl" for it in m_jsonl["items"]))

        m_gen = self.client.get(f'/files/{f_gen["id"]}/memories').json()
        self.assertEqual(m_gen["total"], 2)
        self.assertTrue(all(it["source_format"] == "generic_array" for it in m_gen["items"]))


# ---------------------------------------------------------------------------
# 3. Phase 2 — Safe Reverse Cache & All-Format Rich Previews
# ---------------------------------------------------------------------------

class Phase2SafeReverseAndPreviewsTests(WorkbenchTestBase):
    def test_single_byte_xor_png_and_jpeg_reverse_cache_and_preview_without_mutating_raw(self) -> None:
        raw_png = make_scanned_text_png(["ETHEREUM BLOCKCHAIN 98765"])
        raw_jpg = make_camera_exif_jpeg(320, 240)
        xor_png = bytes(b ^ 0x73 for b in raw_png)
        xor_jpg = bytes(b ^ 0xA5 for b in raw_jpg)

        f_png, f_jpg = self.upload_files([("secret_png.dat", xor_png), ("secret_jpg.dat", xor_jpg)])
        snap = self.snapshot_raw_uploads()
        self.drain_worker()
        self.assert_raw_uploads_unchanged(snap)

        # Verify reverse cache has materialized artifacts
        cache_files = list(Path(self.settings.reverse_cache_dir).glob("*"))
        self.assertGreaterEqual(len(cache_files), 2)

        for rec, expected_bytes, expected_mime in (
            (f_png, raw_png, "image/png"),
            (f_jpg, raw_jpg, "image/jpeg"),
        ):
            prev = self.client.get(f'/files/{rec["id"]}/preview?reversed=1')
            self.assertEqual(prev.status_code, 200, prev.text)
            self.assertEqual(prev.headers.get("x-preview-kind"), "image")
            self.assertEqual(prev.headers.get("x-preview-mime"), expected_mime)
            self.assertEqual(prev.content, expected_bytes)
            with Image.open(io.BytesIO(prev.content)) as decoded_img:
                decoded_img.verify()

            rich = self.client.get(f'/files/{rec["id"]}/rich-preview').json()
            self.assertTrue(rich["reverse"]["applied"])
            self.assertTrue(any("xor" in str(step).lower() for step in rich["reverse"]["steps"]))

    def test_compressed_gzip_bzip2_xz_zlib_dat_files_bounded_decompression(self) -> None:
        inner_pdf = make_pdf_bytes(["Calculus linear algebra probability distribution"])
        inner_json = json.dumps(
            [{"id": "gz-conv", "messages": [{"role": "user", "content": "区块链与比特币链上交易解释"}]}],
            ensure_ascii=False,
        ).encode("utf-8")
        inner_csv = b"sensor,reading\n001,42.5\n002,43.1\n"

        f_gz_pdf, f_gz_json, f_bz2, f_xz, f_zlib = self.upload_files(
            [
                ("archive_pdf.dat", gzip.compress(inner_pdf)),
                ("archive_json.dat", gzip.compress(inner_json)),
                ("archive_bz2.dat", bz2.compress(inner_csv)),
                ("archive_xz.dat", lzma.compress(inner_csv)),
                ("archive_zlib.dat", zlib.compress(inner_csv)),
            ]
        )
        snap = self.snapshot_raw_uploads()
        self.drain_worker()
        self.assert_raw_uploads_unchanged(snap)

        pdf_prev = self.client.get(f'/files/{f_gz_pdf["id"]}/preview?reversed=1')
        self.assertEqual(pdf_prev.status_code, 200)
        self.assertEqual(pdf_prev.headers.get("x-preview-kind"), "pdf")
        self.assertEqual(pdf_prev.headers.get("x-preview-mime"), "application/pdf")
        self.assertEqual(pdf_prev.content, inner_pdf)

        rich_pdf = self.client.get(f'/files/{f_gz_pdf["id"]}/rich-preview').json()
        self.assertTrue(rich_pdf["reverse"]["applied"])
        self.assertIn("pdf", str(rich_pdf["detected_type"]).lower())

        rich_json = self.client.get(f'/files/{f_gz_json["id"]}/rich-preview').json()
        self.assertTrue(rich_json["reverse"]["applied"])
        self.assertIn("json", str(rich_json["detected_type"]).lower())

        for compressed_rec in (f_bz2, f_xz, f_zlib):
            rich_c = self.client.get(f'/files/{compressed_rec["id"]}/rich-preview').json()
            self.assertTrue(rich_c["reverse"]["applied"], f'Expected reverse applied for {compressed_rec["original_name"]}')

    def test_all_format_rich_previews_docx_xlsx_pptx_zip_audio_and_opaque_hex(self) -> None:
        docx_bytes = make_docx_bytes(
            "课程教学设计总览",
            ["第一课时：微积分导数教学目标与课堂流程。"],
            [["阶段", "时长"], ["导入", "10min"], ["探究", "30min"]],
        )
        xlsx_bytes = make_xlsx_bytes(
            {
                "财务报表": [["科目", "金额"], ["营业收入", 128000], ["研发支出", 45000]],
                "明细": [["编号", "备注"], ["A-01", "正常"]],
            }
        )
        pptx_bytes = make_pptx_bytes(
            [
                ("第一页：系统架构", ["无大模型确定性提取流水线", "原件只读保护"]),
                ("第二页：审核闭环", ["支持 pHash 聚类批量裁决"]),
            ]
        )
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("readme.txt", "Archive overview")
            zf.writestr("nested/data.csv", "a,b\n1,2\n")
        wav_bytes = make_wav_bytes(0.5, 8000)
        opaque_bytes = bytes((idx * 73 + 0x81) % 256 for idx in range(192))

        f_docx, f_xlsx, f_pptx, f_zip, f_wav, f_hex = self.upload_files(
            [
                ("word_disguised.dat", docx_bytes),
                ("excel_disguised.dat", xlsx_bytes),
                ("ppt_disguised.dat", pptx_bytes),
                ("bundle_disguised.dat", zip_buf.getvalue()),
                ("audio_disguised.dat", wav_bytes),
                ("opaque_binary.dat", opaque_bytes),
            ]
        )
        self.drain_worker()

        # 1. Word (.docx)
        r_docx = self.client.get(f'/files/{f_docx["id"]}/rich-preview').json()
        self.assertEqual(r_docx["detected_type"], "docx")
        docx_dump = json.dumps(r_docx["structured_preview"], ensure_ascii=False)
        self.assertIn("课程教学设计总览", docx_dump)
        self.assertIn("30min", docx_dump)

        # 2. Excel (.xlsx)
        r_xlsx = self.client.get(f'/files/{f_xlsx["id"]}/rich-preview').json()
        self.assertEqual(r_xlsx["detected_type"], "xlsx")
        sp_xlsx = r_xlsx["structured_preview"]
        self.assertIn(sp_xlsx.get("kind"), {"excel", "spreadsheet"})
        self.assertEqual(len(sp_xlsx.get("sheets", [])), 2)
        self.assertIn("128000", json.dumps(sp_xlsx, ensure_ascii=False))

        # 3. PowerPoint (.pptx)
        r_pptx = self.client.get(f'/files/{f_pptx["id"]}/rich-preview').json()
        self.assertEqual(r_pptx["detected_type"], "pptx")
        sp_pptx = r_pptx["structured_preview"]
        self.assertIn(sp_pptx.get("kind"), {"ppt", "presentation"})
        self.assertEqual(len(sp_pptx.get("slides", [])), 2)
        self.assertIn("无大模型确定性提取流水线", json.dumps(sp_pptx, ensure_ascii=False))

        # 4. ZIP Archive tree
        r_zip = self.client.get(f'/files/{f_zip["id"]}/rich-preview').json()
        sp_zip = r_zip["structured_preview"]
        self.assertEqual(sp_zip.get("kind"), "archive")
        entry_paths = {e["path"] for e in sp_zip.get("entries", [])}
        self.assertIn("readme.txt", entry_paths)
        self.assertIn("nested/data.csv", entry_paths)

        # 5. Audio WAV media preview & ffprobe metadata
        r_wav = self.client.get(f'/files/{f_wav["id"]}/rich-preview').json()
        self.assertEqual(r_wav["category"], "media")
        sp_wav = r_wav["structured_preview"]
        self.assertEqual(sp_wav.get("kind"), "media")
        if shutil.which("ffprobe"):
            self.assertIn("pcm", json.dumps(r_wav).lower())
        wav_stream = self.client.get(f'/files/{f_wav["id"]}/preview?reversed=1')
        self.assertEqual(wav_stream.status_code, 200)
        self.assertEqual(wav_stream.headers.get("x-preview-kind"), "audio")
        self.assertEqual(wav_stream.content, wav_bytes)

        # 6. Unknown Opaque Binary Hex + ASCII preview
        r_hex = self.client.get(f'/files/{f_hex["id"]}/rich-preview').json()
        sp_hex = r_hex["structured_preview"]
        self.assertEqual(sp_hex.get("kind"), "hex")
        rows = sp_hex.get("rows") or sp_hex.get("lines") or []
        self.assertGreaterEqual(len(rows), 12)
        self.assertIn("offset", rows[0])
        self.assertIn("hex", rows[0])
        self.assertIn("ascii", rows[0])


# ---------------------------------------------------------------------------
# 4. Phase 3 — Modular Extractors & Image Heuristics (Strictly Zero LLM/VLM)
# ---------------------------------------------------------------------------

class Phase3ImageHeuristicsAndClusteringTests(WorkbenchTestBase):
    def test_camera_photo_vs_screenshot_vs_ocr_scan_vs_pure_visual_vs_qr_and_phash_clustering(self) -> None:
        from backend.clauses import hamming_distance_hex

        photo_jpg = make_camera_exif_jpeg()
        screenshot_png = make_screenshot_png()
        scan_png = make_scanned_text_png(["BLOCKCHAIN SMART CONTRACT ETHEREUM", "ON-CHAIN TRANSACTION AUDIT"])
        visual_a = make_pure_visual_image_png("base")
        visual_b = make_pure_visual_image_png("near_dup")
        visual_c = make_pure_visual_image_png("distinct")
        qr_png = make_qr_v1_l_png(b"https://dat.lab")

        self.assertNotEqual(hashlib.sha256(visual_a).hexdigest(), hashlib.sha256(visual_b).hexdigest())

        f_photo, f_screen, f_scan, f_vis_a, f_vis_b, f_vis_c, f_qr = self.upload_files(
            [
                ("camera.dat", photo_jpg),
                ("screen.dat", screenshot_png),
                ("scanned_doc.dat", scan_png),
                ("visual_dup_1.dat", visual_a),
                ("visual_dup_2.dat", visual_b),
                ("visual_other.dat", visual_c),
                ("qrcode.dat", qr_png),
            ]
        )
        self.drain_worker()

        def clauses_by_key(file_id: str) -> dict[str, dict]:
            bundle = self.client.get(f"/files/{file_id}/clauses").json()
            return {c["clause_key"]: c for c in bundle["clauses"]}

        # 1. Camera EXIF photo
        photo_clauses = clauses_by_key(f_photo["id"])
        photo_sub = photo_clauses["image.subtype"]["value"]
        photo_sub_str = photo_sub.get("subtype") if isinstance(photo_sub, dict) else photo_sub
        self.assertEqual(photo_sub_str, "photo")
        photo_rich = self.client.get(f'/files/{f_photo["id"]}/rich-preview').json()
        self.assertIn("Canon", json.dumps(photo_rich))

        # 2. Synthetic screenshot / UI chart
        screen_clauses = clauses_by_key(f_screen["id"])
        screen_sub = screen_clauses["image.subtype"]["value"]
        screen_sub_str = screen_sub.get("subtype") if isinstance(screen_sub, dict) else screen_sub
        self.assertIn(screen_sub_str, {"screenshot", "chart_or_whiteboard", "graphic_or_icon"})
        screen_rich = self.client.get(f'/files/{f_screen["id"]}/rich-preview').json()
        self.assertIn("Screenshot Utility", json.dumps(screen_rich))

        # 3. Scanned text image -> Tesseract OCR -> CRYPTO_BLOCKCHAIN topic
        scan_clauses = clauses_by_key(f_scan["id"])
        ocr_val = scan_clauses["image.ocr_quality"]["value"]
        self.assertGreater(ocr_val["word_count"], 2)
        topic_val = scan_clauses["topic.classification"]["value"]
        primary_topic = topic_val.get("primary") if isinstance(topic_val, dict) else topic_val
        if isinstance(primary_topic, dict):
            primary_topic = primary_topic.get("code")
        self.assertEqual(primary_topic, "CRYPTO_BLOCKCHAIN")

        # 4. Pure-visual textless image -> ZERO fabricated semantic caption + enters review queue
        vis_clauses = clauses_by_key(f_vis_a["id"])
        vis_ocr = vis_clauses["image.ocr_quality"]
        self.assertEqual(vis_ocr["value"]["word_count"], 0)
        self.assertIn(vis_ocr["certainty"], {"uncertain", "unsupported"})
        vis_topic = vis_clauses["topic.classification"]
        self.assertEqual(
            vis_topic["certainty"],
            "uncertain",
            "Pure-visual textless image must never invent a certain topic!",
        )
        vis_analysis = self.client.get(f'/files/{f_vis_a["id"]}/analysis').json()["analysis"]
        wb_text = (vis_analysis.get("workbench") or {}).get("extracted_text") or ""
        self.assertEqual(wb_text.strip(), "", "Must not fabricate semantic text on pure-visual image!")

        queue = self.client.get("/reviews/queue").json()
        queued_target_ids = {item["target_id"] for item in queue["items"]}
        self.assertIn(f_vis_a["id"], queued_target_ids)

        # 5. QR code image -> zbarimg decode
        qr_clauses = clauses_by_key(f_qr["id"])
        qr_clause = qr_clauses["image.qr_detected"]
        if shutil.which("zbarimg"):
            self.assertTrue(qr_clause["value"]["detected"])
            self.assertIn("https://dat.lab", json.dumps(qr_clause["value"]))

        # 6. 64-bit pHash Hamming distance & near-duplicate clustering
        ph_a = clauses_by_key(f_vis_a["id"])["image.phash_cluster"]
        ph_b = clauses_by_key(f_vis_b["id"])["image.phash_cluster"]
        ph_c = clauses_by_key(f_vis_c["id"])["image.phash_cluster"]
        hash_a = ph_a["value"]["phash"]
        hash_b = ph_b["value"]["phash"]
        hash_c = ph_c["value"]["phash"]
        self.assertEqual(len(hash_a), 16)
        dist_ab = hamming_distance_hex(hash_a, hash_b)
        dist_ac = hamming_distance_hex(hash_a, hash_c)
        self.assertIsNotNone(dist_ab)
        self.assertLessEqual(dist_ab, 8)
        self.assertGreater(dist_ac, 8)
        self.assertEqual(ph_a["value"]["cluster_id"], ph_b["value"]["cluster_id"])
        self.assertNotEqual(ph_a["value"]["cluster_id"], ph_c["value"]["cluster_id"])
        self.assertEqual(ph_b["certainty"], "uncertain", "Near-duplicate image cluster should enter uncertain review!")


# ---------------------------------------------------------------------------
# 5. Phase 4 — Draft 2020-12 Clause Schema Engine
# ---------------------------------------------------------------------------

class Phase4ClauseSchemaTests(WorkbenchTestBase):
    UNIVERSAL_KEYS = {
        "source.file_type",
        "source.reverse_status",
        "content.readability",
        "topic.classification",
        "task.classification",
    }

    def test_draft_2020_12_schema_validation_universal_type_specific_and_four_certainty_states(self) -> None:
        from jsonschema import Draft202012Validator
        from backend.clauses import CLAUSE_JSON_SCHEMA

        self.assertEqual(CLAUSE_JSON_SCHEMA.get("$schema"), "https://json-schema.org/draft/2020-12/schema")
        Draft202012Validator.check_schema(CLAUSE_JSON_SCHEMA)
        validator = Draft202012Validator(CLAUSE_JSON_SCHEMA)

        # Fixtures triggering all 4 certainty states + image, document, spreadsheet, binary, conversation targets
        certain_text = "请将以下以太坊区块链智能合约与比特币链上交易说明翻译成英文 Translate this paragraph into English.".encode("utf-8")
        second_cluster_text = (
            "准备大学申请留学申请大学招生申请文书 college application admissions essay personal statement."
        ).encode("utf-8")
        conflicting_text = (
            "区块链以太坊智能合约比特币链上交易；同时准备大学申请留学申请大学招生申请文书 college application admissions essay。"
        ).encode("utf-8")
        uncertain_text = b"Brief neutral memo for Tuesday afternoon."
        opaque_bin = b"\x00\xff\x81\xfe\x02\x99\xaa\xbb"
        img_bytes = make_camera_exif_jpeg(320, 240)
        xlsx_bytes = make_xlsx_bytes({"Sheet1": [["col_a", "col_b"], ["1", "2"]]})
        chat_bytes, _ = make_chatgpt_conversations_json()

        uploaded = self.upload_files(
            [
                ("certain.dat", certain_text),
                ("cluster2.dat", second_cluster_text),
                ("conflicting.dat", conflicting_text),
                ("uncertain.dat", uncertain_text),
                ("opaque.dat", opaque_bin),
                ("photo.dat", img_bytes),
                ("table.dat", xlsx_bytes),
                ("chats.json", chat_bytes),
            ]
        )
        self.drain_worker()
        induce_resp = self.client.post("/schemas/classification/induce")
        self.assertEqual(induce_resp.status_code, 200, induce_resp.text)

        observed_certainties: set[str] = set()
        for rec in uploaded:
            resp = self.client.get(f'/files/{rec["id"]}/clauses')
            self.assertEqual(resp.status_code, 200, resp.text)
            bundle = resp.json()
            validator.validate(bundle)
            self.assertIn("classification_summary", bundle)
            self.assertIn("topic", bundle["classification_summary"])
            self.assertIn("task", bundle["classification_summary"])

            keys = {c["clause_key"] for c in bundle["clauses"]}
            self.assertTrue(self.UNIVERSAL_KEYS.issubset(keys), f'Missing universal keys in {rec["original_name"]}: {self.UNIVERSAL_KEYS - keys}')
            for clause in bundle["clauses"]:
                self.assertIn(clause["certainty"], {"certain", "uncertain", "conflicting", "unsupported"})
                observed_certainties.add(clause["certainty"])
                self.assertTrue(clause["rule_id"])
                self.assertTrue(clause["rule_version"])
                self.assertIsNotNone(clause["evidence"])
                self.assertIn("value", clause)

        # Check type-specific keys on image, spreadsheet, and memory_item
        img_keys = {c["clause_key"] for c in self.client.get(f'/files/{uploaded[5]["id"]}/clauses').json()["clauses"]}
        self.assertTrue({"image.subtype", "image.ocr_quality", "image.qr_detected", "image.phash_cluster"}.issubset(img_keys))

        xlsx_keys = {c["clause_key"] for c in self.client.get(f'/files/{uploaded[6]["id"]}/clauses').json()["clauses"]}
        self.assertTrue({"document.structure", "table.quality"}.issubset(xlsx_keys))

        memories = self.client.get(f'/files/{uploaded[7]["id"]}/memories').json()["items"]
        self.assertGreaterEqual(len(memories), 1)
        mem_bundle = self.client.get(f'/memories/{memories[0]["id"]}/clauses').json()
        validator.validate(mem_bundle)
        mem_keys = {c["clause_key"] for c in mem_bundle["clauses"]}
        self.assertTrue(self.UNIVERSAL_KEYS.issubset(mem_keys))
        self.assertTrue({"conversation.format", "conversation.turns", "conversation.role_scope"}.issubset(mem_keys))

        # Confirm all 4 certainty states were observed across our deterministic fixtures
        self.assertEqual(observed_certainties, {"certain", "uncertain", "conflicting", "unsupported"})

    def test_three_pass_schema_induction_replaces_predefined_schema_and_exposes_detail_summary(self) -> None:
        docs = [
            ("bio_1.dat", "请总结这段单细胞测序与基因表达谱分析报告，提炼关键实验结论。".encode("utf-8")),
            ("bio_2.dat", "请帮我总结基因表达谱与单细胞测序的差异分析结果并提取要点。".encode("utf-8")),
            ("fin_1.dat", "请将这份季度财报资产负债表与现金流量表翻译成英文。".encode("utf-8")),
            ("fin_2.dat", "帮我把资产负债表和现金流量表的财务附注翻译成英文。".encode("utf-8")),
            ("opaque.dat", b"\x00\xff\x81\xfe\x02\x99\xaa\xbb"),
        ]
        uploaded = self.upload_files(docs)
        self.drain_worker()

        # Before 3-pass induction, NO predefined taxonomy codes (like STEM / TRANSLATE) should be assigned
        pre_bundle = self.client.get(f'/files/{uploaded[0]["id"]}/clauses').json()
        pre_summary = pre_bundle["classification_summary"]
        self.assertFalse(pre_summary["topic"]["classified"])
        self.assertFalse(pre_summary["task"]["classified"])
        self.assertEqual(pre_summary["topic"]["status"], "pending_induction")
        self.assertEqual(pre_summary["task"]["status"], "pending_induction")

        # Run 3-pass programmatic screening for both topic and task
        induce = self.client.post("/schemas/classification/induce")
        self.assertEqual(induce.status_code, 200, induce.text)
        payload = induce.json()
        self.assertEqual(payload["topic"]["pass_count"], 3)
        self.assertEqual(payload["task"]["pass_count"], 3)
        self.assertEqual(len(payload["topic"]["passes"]), 3)
        self.assertEqual(len(payload["task"]["passes"]), 3)
        self.assertGreaterEqual(len(payload["topic"]["categories"]), 2)
        self.assertGreaterEqual(len(payload["task"]["categories"]), 2)

        # Verify induced codes are corpus-discovered (TOPIC_Sxx / TASK_Sxx), never predefined static codes
        topic_codes = {c["code"] for c in payload["topic"]["categories"]}
        task_codes = {c["code"] for c in payload["task"]["categories"]}
        self.assertTrue(all(code.startswith("TOPIC_S") for code in topic_codes))
        self.assertTrue(all(code.startswith("TASK_S") for code in task_codes))
        self.assertNotIn("STEM", topic_codes)
        self.assertNotIn("TRANSLATE", task_codes)

        # GET /schemas/classification returns the persisted induced schemas
        fetched = self.client.get("/schemas/classification").json()
        self.assertEqual(fetched["topic"]["schema_version"], payload["topic"]["schema_version"])
        self.assertEqual(fetched["task"]["schema_version"], payload["task"]["schema_version"])

        # File detail clauses endpoint exposes explicit classification_summary for both topic & task
        bio_bundle = self.client.get(f'/files/{uploaded[0]["id"]}/clauses').json()
        bio_summary = bio_bundle["classification_summary"]
        self.assertTrue(bio_summary["topic"]["classified"])
        self.assertTrue(bio_summary["task"]["classified"])
        self.assertEqual(bio_summary["topic"]["status"], "classified")
        self.assertEqual(bio_summary["task"]["status"], "classified")
        self.assertIn(bio_summary["topic"]["schema_code"], topic_codes)
        self.assertIn(bio_summary["task"]["schema_code"], task_codes)
        self.assertEqual(bio_summary["topic"]["decision_source"], "machine_induced")
        self.assertEqual(bio_summary["task"]["decision_source"], "machine_induced")

        # Opaque binary file clearly reports not classified / unsupported
        opaque_bundle = self.client.get(f'/files/{uploaded[4]["id"]}/clauses').json()
        opaque_summary = opaque_bundle["classification_summary"]
        self.assertFalse(opaque_summary["topic"]["classified"])
        self.assertEqual(opaque_summary["topic"]["status"], "unsupported")
        self.assertIsNone(opaque_summary["topic"]["schema_code"])

        # Human override updates classification_summary cleanly
        ov_resp = self.client.post(
            "/reviews/decision",
            json={
                "target_type": "file",
                "target_id": uploaded[0]["id"],
                "clause_key": "topic.classification",
                "decision": "overridden",
                "final_value": "CUSTOM_BIO_SCHEMA",
                "reviewer_note": "人工指定生物学自定义 Schema",
            },
        )
        self.assertEqual(ov_resp.status_code, 200, ov_resp.text)
        updated_summary = ov_resp.json()["clause_bundle"]["classification_summary"]["topic"]
        self.assertTrue(updated_summary["classified"])
        self.assertEqual(updated_summary["schema_code"], "CUSTOM_BIO_SCHEMA")
        self.assertEqual(updated_summary["decision_source"], "human_overridden")


# ---------------------------------------------------------------------------
# 6. Phase 5 — Review Queue, Audit Chain, Batch Adjudication, Rule Overrides & Dual Export
# ---------------------------------------------------------------------------

class Phase5ReviewAuditOverridesAndExportTests(WorkbenchTestBase):
    def test_review_decisions_preserve_machine_clauses_and_maintain_superseded_by_audit_chain(self) -> None:
        ambiguous = self.upload_files([("ambiguous_note.dat", "关于跨学科研讨的简短记录。".encode("utf-8"))])[0]
        self.drain_worker()

        # Snapshot original machine clause row in SQLite
        with sqlite3.connect(self.settings.database_path) as conn:
            conn.row_factory = sqlite3.Row
            machine_before = dict(
                conn.execute(
                    "SELECT id, value_json, certainty, rule_id FROM item_clauses "
                    "WHERE target_type='file' AND target_id=? AND clause_key='topic.classification'",
                    (ambiguous["id"],),
                ).fetchone()
            )
        self.assertEqual(machine_before["certainty"], "uncertain")

        # First human review: overridden -> HUMANITIES_SOCIAL_SCIENCE
        r1 = self.client.post(
            "/reviews/decision",
            json={
                "target_type": "file",
                "target_id": ambiguous["id"],
                "clause_key": "topic.classification",
                "decision": "overridden",
                "final_value": {"primary": "HUMANITIES_SOCIAL_SCIENCE"},
                "reviewer_note": "初审归入人文社科",
            },
        )
        self.assertIn(r1.status_code, (200, 201), r1.text)

        # Second human review on SAME clause: overridden -> EDUCATION_TEACHING
        r2 = self.client.post(
            "/reviews/decision",
            json={
                "target_type": "file",
                "target_id": ambiguous["id"],
                "clause_key": "topic.classification",
                "decision": "overridden",
                "final_value": {"primary": "EDUCATION_TEACHING"},
                "reviewer_note": "复审改判为教学研讨",
            },
        )
        self.assertIn(r2.status_code, (200, 201), r2.text)

        # Third review on task.classification: approved, and another on opaque binary: unclassifiable
        r3 = self.client.post(
            "/reviews/decision",
            json={
                "target_type": "file",
                "target_id": ambiguous["id"],
                "clause_key": "task.classification",
                "decision": "unclassifiable",
                "reviewer_note": "文本过短无法判定任务",
            },
        )
        self.assertIn(r3.status_code, (200, 201), r3.text)

        # Verify SQLite item_clauses machine value & certainty were NEVER overwritten, and superseded_by links r1 -> r2
        with sqlite3.connect(self.settings.database_path) as conn:
            conn.row_factory = sqlite3.Row
            machine_after = dict(
                conn.execute(
                    "SELECT id, value_json, certainty, rule_id FROM item_clauses "
                    "WHERE target_type='file' AND target_id=? AND clause_key='topic.classification'",
                    (ambiguous["id"],),
                ).fetchone()
            )
            self.assertEqual(machine_before, machine_after, "Machine item_clauses row must remain untouched by human reviews!")

            reviews = [
                dict(row)
                for row in conn.execute(
                    "SELECT id, decision, final_value_json, reviewer_note, superseded_by "
                    "FROM clause_reviews WHERE target_type='file' AND target_id=? AND clause_key='topic.classification' "
                    "ORDER BY rowid ASC",
                    (ambiguous["id"],),
                ).fetchall()
            ]
            self.assertEqual(len(reviews), 2)
            self.assertEqual(reviews[0]["superseded_by"], reviews[1]["id"])
            self.assertIsNone(reviews[1]["superseded_by"])

        # Verify /files/{id}/clauses surfaces active_review, effective_value, and 2-entry review_history
        bundle = self.client.get(f'/files/{ambiguous["id"]}/clauses').json()
        topic_clause = next(c for c in bundle["clauses"] if c["clause_key"] == "topic.classification")
        self.assertEqual(len(topic_clause.get("review_history", [])), 2)
        self.assertEqual(topic_clause["active_review"]["id"], reviews[1]["id"])
        self.assertIn("EDUCATION_TEACHING", json.dumps(topic_clause["effective_value"]))

    def test_batch_review_by_phash_cluster_and_rule_group(self) -> None:
        vis_1 = make_pure_visual_image_png("base")
        vis_2 = make_pure_visual_image_png("near_dup")
        note_1 = "简短待办记录 A。".encode("utf-8")
        note_2 = "简短待办记录 B。".encode("utf-8")

        self.upload_files(
            [
                ("dup_img_1.dat", vis_1),
                ("dup_img_2.dat", vis_2),
                ("memo_1.dat", note_1),
                ("memo_2.dat", note_2),
            ]
        )
        self.drain_worker()

        queue = self.client.get("/reviews/queue").json()
        groups = queue.get("groups", [])
        self.assertTrue(groups, f"Expected batch groups in /reviews/queue, got: {queue}")

        phash_groups = [g for g in groups if str(g.get("batch_group_key", "")).startswith("phash:")]
        rule_groups = [g for g in groups if str(g.get("batch_group_key", "")).startswith("rule:")]
        self.assertTrue(phash_groups, f"Expected a phash:<cluster> group in {groups}")
        self.assertTrue(rule_groups, f"Expected a rule:<key>:<rule> group in {groups}")

        # Batch adjudicate the pHash cluster
        ph_key = phash_groups[0]["batch_group_key"]
        b1 = self.client.post(
            "/reviews/batch",
            json={
                "batch_group_key": ph_key,
                "decision": "approved",
                "reviewer_note": "pHash 近重复图片批量确认",
            },
        )
        self.assertIn(b1.status_code, (200, 201), b1.text)
        remaining_ph = self.client.get("/reviews/queue", params={"batch_group_key": ph_key, "status": "pending"}).json()
        self.assertEqual(remaining_ph["total"], 0)

        # Batch adjudicate a rule group
        rk = rule_groups[0]["batch_group_key"]
        b2 = self.client.post(
            "/reviews/batch",
            json={
                "batch_group_key": rk,
                "decision": "unclassifiable",
                "reviewer_note": "同规则不确定项批量标为无法分类",
            },
        )
        self.assertIn(b2.status_code, (200, 201), b2.text)
        remaining_rk = self.client.get("/reviews/queue", params={"batch_group_key": rk, "status": "pending"}).json()
        self.assertEqual(remaining_rk["total"], 0)

    def test_learn_rule_and_overrides_rerun_uncertain_without_overwriting_human_reviewed_items(self) -> None:
        # Three records sharing novel domain keyword '拓扑超导量子退火' absent from static topic-rules.json
        f_locked, f_teacher, f_peer = self.upload_files(
            [
                ("locked_by_human.dat", "拓扑超导量子退火研讨会场地签到安排".encode("utf-8")),
                ("review_source.dat", "拓扑超导量子退火相变测量数据记录".encode("utf-8")),
                ("unreviewed_peer.dat", "拓扑超导量子退火低温探针校准笔记".encode("utf-8")),
            ]
        )
        self.drain_worker()

        for rec in (f_locked, f_teacher, f_peer):
            bundle = self.client.get(f'/files/{rec["id"]}/clauses').json()
            t_clause = next(c for c in bundle["clauses"] if c["clause_key"] == "topic.classification")
            self.assertEqual(t_clause["certainty"], "uncertain")

        # 1. Human explicitly adjudicates f_locked as ORGANIZATION_ACTIVITIES before rule learning
        lock_resp = self.client.post(
            "/reviews/decision",
            json={
                "target_type": "file",
                "target_id": f_locked["id"],
                "clause_key": "topic.classification",
                "decision": "overridden",
                "final_value": {"primary": "ORGANIZATION_ACTIVITIES"},
                "reviewer_note": "该条仅涉及会务签到，锁定为组织活动",
            },
        )
        self.assertIn(lock_resp.status_code, (200, 201), lock_resp.text)

        # 2. Human adjudicates f_teacher as STEM AND precipitates keyword '拓扑超导量子退火' with targeted rerun
        learn_resp = self.client.post(
            "/reviews/decision",
            json={
                "target_type": "file",
                "target_id": f_teacher["id"],
                "clause_key": "topic.classification",
                "decision": "overridden",
                "final_value": {"primary": "STEM"},
                "reviewer_note": "沉淀量子退火关键词至 STEM",
                "learn_rule": {
                    "axis": "topic",
                    "code": "STEM",
                    "strength": "strong",
                    "term": "拓扑超导量子退火",
                    "rerun_uncertain": True,
                },
            },
        )
        self.assertIn(learn_resp.status_code, (200, 201), learn_resp.text)

        # Verify rule_overrides persisted with created_from_review_id
        overrides_body = self.client.get("/rules/overrides").json()
        overrides = overrides_body if isinstance(overrides_body, list) else overrides_body.get("overrides", [])
        matched_ov = next((ov for ov in overrides if ov["term"] == "拓扑超导量子退火"), None)
        self.assertIsNotNone(matched_ov)
        self.assertEqual(matched_ov["code"], "STEM")
        self.assertTrue(matched_ov["created_from_review_id"])

        # Verify unreviewed peer automatically became 'certain' STEM!
        peer_bundle = self.client.get(f'/files/{f_peer["id"]}/clauses').json()
        peer_topic = next(c for c in peer_bundle["clauses"] if c["clause_key"] == "topic.classification")
        self.assertEqual(peer_topic["certainty"], "certain")
        self.assertIn("STEM", json.dumps(peer_topic["value"]))

        # Verify human-reviewed f_locked was NOT overwritten (effective_value stays ORGANIZATION_ACTIVITIES)!
        locked_bundle = self.client.get(f'/files/{f_locked["id"]}/clauses').json()
        locked_topic = next(c for c in locked_bundle["clauses"] if c["clause_key"] == "topic.classification")
        self.assertIsNotNone(locked_topic["active_review"])
        self.assertIn("ORGANIZATION_ACTIVITIES", json.dumps(locked_topic["effective_value"]))

        # Verify PATCH /rules/overrides/{id} can disable the override
        patch_resp = self.client.patch(f'/rules/overrides/{matched_ov["id"]}', json={"enabled": False})
        self.assertEqual(patch_resp.status_code, 200, patch_resp.text)

    def test_dual_track_export_manifests_and_restored_zip_package(self) -> None:
        raw_png = make_scanned_text_png(["ETHEREUM SMART CONTRACT BLOCKCHAIN"])
        xor_png = bytes(b ^ 0x42 for b in raw_png)
        docx_bytes = make_docx_bytes("微积分讲义", ["三角函数与微积分线性代数推导。"], [["章节", "页码"], ["导数", "1"]])
        chat_bytes, _ = make_chatgpt_conversations_json()

        f_xor, f_docx, f_chat = self.upload_files(
            [
                ("attachment_01.dat", xor_png),
                ("lecture_02.dat", docx_bytes),
                ("conversations.json", chat_bytes),
            ]
        )
        snap = self.snapshot_raw_uploads()
        self.drain_worker()

        # Override lecture_02 topic explicitly to EDUCATION_TEACHING so export reflects human finalization
        self.client.post(
            "/reviews/decision",
            json={
                "target_type": "file",
                "target_id": f_docx["id"],
                "clause_key": "topic.classification",
                "decision": "overridden",
                "final_value": {"primary": "EDUCATION_TEACHING"},
                "reviewer_note": "人工确认讲义归入教学设计",
            },
        )

        # Track 1A: JSONL manifest (files + memory_items)
        resp_jsonl = self.client.get("/exports/manifest?format=jsonl&include_memories=true")
        self.assertEqual(resp_jsonl.status_code, 200, resp_jsonl.text)
        lines = [json.loads(line) for line in resp_jsonl.text.splitlines() if line.strip()]
        record_types = {rec["record_type"] for rec in lines}
        self.assertEqual(record_types, {"file", "memory_item"})
        self.assertEqual(sum(1 for rec in lines if rec["record_type"] == "file"), 3)
        self.assertEqual(sum(1 for rec in lines if rec["record_type"] == "memory_item"), 3)

        docx_manifest = next(rec for rec in lines if rec["id"] == f_docx["id"])
        self.assertEqual(docx_manifest["source_sha256"], f_docx["sha256"])
        self.assertIn("EDUCATION_TEACHING", json.dumps(docx_manifest["final_topic"]))

        # Track 1B: JSON manifest (files only)
        resp_json = self.client.get("/exports/manifest?format=json&include_memories=false")
        self.assertEqual(resp_json.status_code, 200, resp_json.text)
        parsed_json = resp_json.json()
        json_records = parsed_json if isinstance(parsed_json, list) else parsed_json.get("records", [])
        self.assertEqual(len(json_records), 3)

        # Track 2: Restored organized ZIP package
        resp_zip = self.client.get("/exports/package")
        self.assertEqual(resp_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(resp_zip.content), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("manifest.jsonl", names)
            self.assertIn("summary.json", names)
            summary = json.loads(zf.read("summary.json").decode("utf-8"))
            self.assertIsInstance(summary, dict)

            exported_files = [n for n in names if n.startswith("files/") and not n.endswith("/")]
            self.assertEqual(len(exported_files), 3)

            # XOR .dat attachment must be exported as a restored valid .png!
            png_entries = [n for n in exported_files if n.endswith(".png")]
            self.assertEqual(len(png_entries), 1, f"Expected restored .png in {exported_files}")
            self.assertEqual(zf.read(png_entries[0]), raw_png)

            # Disguised .dat Word document must be exported as .docx under EDUCATION_TEACHING topic folder!
            docx_entries = [n for n in exported_files if n.endswith(".docx")]
            self.assertEqual(len(docx_entries), 1, f"Expected restored .docx in {exported_files}")
            self.assertIn("EDUCATION_TEACHING", docx_entries[0])
            self.assertEqual(zf.read(docx_entries[0]), docx_bytes)

        self.assert_raw_uploads_unchanged(snap)


# ---------------------------------------------------------------------------
# 7. Security, Authentication, XSS Escaping & Archive/Bomb Bounds
# ---------------------------------------------------------------------------

class SecurityAndAuthComplianceTests(WorkbenchTestBase):
    def test_bearer_token_enforced_on_all_workbench_endpoints(self) -> None:
        from fastapi.testclient import TestClient
        from backend.main import create_app

        token = "strict-workbench-secret-token-998877"
        authed_settings = replace(self.settings, api_token=token)
        headers = {"Authorization": f"Bearer {token}"}
        bad_headers = {"Authorization": "Bearer wrong-token"}

        with TestClient(create_app(authed_settings)) as client:
            chat_bytes, _ = make_chatgpt_conversations_json()
            up = client.post(
                "/files",
                headers=headers,
                files=[("files", ("conversations.json", chat_bytes, "application/octet-stream"))],
            )
            self.assertEqual(up.status_code, 200, up.text)
            fid = up.json()["files"][0]["id"]
            while client.app.state.worker.run_once():
                pass
            mem_id = client.get(f"/files/{fid}/memories", headers=headers).json()["items"][0]["id"]

            protected_gets = [
                f"/files/{fid}/rich-preview",
                f"/files/{fid}/clauses",
                f"/files/{fid}/memories",
                "/memories",
                f"/memories/{mem_id}",
                f"/memories/{mem_id}/clauses",
                "/reviews/queue",
                "/rules/overrides",
                "/exports/manifest?format=jsonl",
                "/exports/package",
            ]
            for path in protected_gets:
                with self.subTest(method="GET", path=path):
                    self.assertEqual(client.get(path).status_code, 401)
                    self.assertEqual(client.get(path, headers=bad_headers).status_code, 401)
                    self.assertEqual(client.get(path, headers=headers).status_code, 200)

            protected_mutations = [
                (
                    "POST",
                    "/reviews/decision",
                    {
                        "target_type": "file",
                        "target_id": fid,
                        "clause_key": "topic.classification",
                        "decision": "approved",
                    },
                ),
                (
                    "POST",
                    "/reviews/batch",
                    {
                        "targets": [
                            {
                                "target_type": "file",
                                "target_id": fid,
                                "clause_key": "topic.classification",
                            }
                        ],
                        "decision": "approved",
                    },
                ),
                (
                    "POST",
                    "/rules/overrides",
                    {"axis": "topic", "code": "STEM", "strength": "support", "term": "测试词条"},
                ),
            ]
            override_id = None
            for method, path, payload in protected_mutations:
                with self.subTest(method=method, path=path):
                    self.assertEqual(client.request(method, path, json=payload).status_code, 401)
                    self.assertEqual(client.request(method, path, json=payload, headers=bad_headers).status_code, 401)
                    ok_resp = client.request(method, path, json=payload, headers=headers)
                    self.assertIn(ok_resp.status_code, (200, 201), ok_resp.text)
                    if path == "/rules/overrides":
                        body = ok_resp.json()
                        override_id = body.get("id") or (body.get("override") or {}).get("id")

            if override_id:
                self.assertEqual(client.patch(f"/rules/overrides/{override_id}", json={"enabled": False}).status_code, 401)
                self.assertEqual(
                    client.patch(f"/rules/overrides/{override_id}", json={"enabled": False}, headers=headers).status_code,
                    200,
                )

    def test_xss_html_escaping_in_docx_safe_html_and_malicious_filenames(self) -> None:
        xss_payload = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
        malicious_docx = make_docx_bytes(
            xss_payload,
            [f"正文包含恶意标签：{xss_payload}"],
            [["<svg onload=alert(1)>", xss_payload]],
        )
        uploaded = self.upload_files([("<img src=x onerror=alert(9)>.dat", malicious_docx)])[0]
        self.drain_worker()

        rich = self.client.get(f'/files/{uploaded["id"]}/rich-preview').json()
        safe_html = (rich.get("structured_preview") or {}).get("safe_html") or ""
        if safe_html:
            self.assertNotIn("<script", safe_html.lower())
            self.assertNotIn("<img", safe_html.lower())
            self.assertNotIn("<svg", safe_html.lower())
            for tag in re.findall(r"<[^>]+>", safe_html):
                self.assertNotIn("onerror=", tag.lower())
                self.assertNotIn("onload=", tag.lower())
            self.assertIn("&lt;script&gt;", safe_html)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", safe_html)

        root_resp = self.client.get("/")
        csp = root_resp.headers.get("content-security-policy", "")
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)

    def test_zip_slip_traversal_and_decompression_bomb_bounds(self) -> None:
        # 1. Zip-slip archive inspection must never write files to disk
        slip_buf = io.BytesIO()
        with zipfile.ZipFile(slip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("../../escaped_pwn.txt", "should never touch filesystem")
            zf.writestr("/etc/passwd_fake", "absolute path member")
            zf.writestr("safe/normal.txt", "normal member")

        # 2. Over-budget GZIP bomb (> 68 MiB uncompressed zeros compressed into ~68 KiB)
        # Exceeds 64 MiB safe reverse decompression cap!
        compressor = zlib.compressobj(level=9, wbits=16 + zlib.MAX_WBITS)
        chunk_1m = b"\x00" * (1024 * 1024)
        gz_bomb_parts = [compressor.compress(chunk_1m) for _ in range(68)]
        gz_bomb_parts.append(compressor.flush())
        gz_bomb = b"".join(gz_bomb_parts)
        self.assertLess(len(gz_bomb), 256 * 1024)

        f_slip, f_bomb = self.upload_files([("slip.dat", slip_buf.getvalue()), ("bomb.dat", gz_bomb)])
        snap = self.snapshot_raw_uploads()
        self.drain_worker()
        self.assert_raw_uploads_unchanged(snap)

        self.assertFalse((self.root / "escaped_pwn.txt").exists())
        self.assertFalse((self.root.parent / "escaped_pwn.txt").exists())
        rich_slip = self.client.get(f'/files/{f_slip["id"]}/rich-preview')
        self.assertEqual(rich_slip.status_code, 200)
        entries = rich_slip.json()["structured_preview"].get("entries", [])
        suspicious = [e for e in entries if e.get("suspicious") or e.get("suspicious_path")]
        self.assertGreaterEqual(len(suspicious), 1, "Expected suspicious=True on zip-slip entry!")

        # Verify no >64 MiB file was materialized in reverse_cache_dir
        for cached in Path(self.settings.reverse_cache_dir).glob("*"):
            if cached.is_file():
                self.assertLessEqual(cached.stat().st_size, 64 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
