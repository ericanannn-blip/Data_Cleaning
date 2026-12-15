"""Deterministic extractors for PDF, Word (.docx), Excel (.xlsx), and PowerPoint (.pptx).

All XML parsing uses defusedxml with forbid_dtd=True.
Excel workbooks are opened with read_only=True, data_only=True, keep_links=False.
Word HTML previews are strictly escaped via html.escape().
"""

from __future__ import annotations

import html
import itertools
import re
import zipfile
from pathlib import Path
from typing import Any

from .base import ExtractionBundle, category_for_type, make_reverse_info, sanitize_json_value
from .image import run_tesseract_tsv

DOC_TYPES = frozenset({"pdf", "docx", "xlsx", "pptx"})
LOW_TEXT_THRESHOLD = 20


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _spread_indices(total: int, budget: int) -> list[int]:
    if total <= 0:
        return []
    count = min(total, max(1, budget))
    if count == 1:
        return [0]
    return sorted({round(i * (total - 1) / (count - 1)) for i in range(count)})


def _extract_pdf(path: Path, options: dict[str, Any], reverse_info: dict[str, Any] | None) -> ExtractionBundle:
    from pypdf import PdfReader

    pages_budget = max(1, int(options.get("pages", 10)))
    pages_preview: list[dict[str, Any]] = []
    quality_flags: list[str] = []
    ocr_pages_count = 0
    pdf_info: dict[str, Any] = {}

    with path.open("rb") as stream:
        reader = PdfReader(stream, strict=False)
        if reader.is_encrypted:
            return ExtractionBundle(
                detected_type="pdf",
                category="pdf",
                sub_type="encrypted_pdf",
                reverse=reverse_info or make_reverse_info(mime_type="application/pdf", extension="pdf"),
                metadata={"encrypted": True, "page_count": 0},
                extracted_text="",
                structured_preview={"kind": "pdf", "encrypted": True, "page_count": 0, "pages_preview": []},
                quality_flags=["encrypted_pdf"],
                evidence={"encrypted": True},
            )

        total = len(reader.pages)
        if reader.metadata:
            for k, v in reader.metadata.items():
                clean_k = str(k).lstrip("/")
                if v is not None:
                    pdf_info[clean_k[:64]] = str(v)[:512]

        indices = _spread_indices(total, pages_budget)
        for index in indices:
            text = (reader.pages[index].extract_text() or "").strip()
            ocr_used = False
            ocr_word_count = 0
            ocr_mean_conf: float | None = None

            if len(text) < LOW_TEXT_THRESHOLD:
                try:
                    import pypdfium2

                    with pypdfium2.PdfDocument(path) as rendered:
                        page = rendered[index]
                        width, height = page.get_size()
                        scale = min(2.0, (20_000_000 / max(1, width * height)) ** 0.5)
                        bitmap = page.render(scale=scale)
                        try:
                            ocr = run_tesseract_tsv(bitmap.to_pil(), options)
                            if ocr["extracted_text"]:
                                text = ocr["extracted_text"]
                                ocr_used = True
                                ocr_pages_count += 1
                                ocr_word_count = ocr["word_count"]
                                ocr_mean_conf = ocr["mean_confidence"]
                                if ocr_mean_conf is not None and ocr_mean_conf < 60:
                                    quality_flags.append("low_ocr_confidence")
                            elif not ocr["available"]:
                                quality_flags.append("ocr_unavailable")
                        finally:
                            bitmap.close()
                            page.close()
                except ImportError:
                    quality_flags.append("pypdfium2_unavailable")
                except Exception:
                    quality_flags.append("pdf_render_error")

            pages_preview.append(
                {
                    "page": index + 1,
                    "text": text[:12000],
                    "char_count": len(text),
                    "ocr_used": ocr_used,
                    "ocr_word_count": ocr_word_count,
                    "ocr_mean_confidence": ocr_mean_conf,
                }
            )

    combined_text = "\n\n".join(
        f"[Page {p['page']}]\n{p['text']}" for p in pages_preview if p["text"]
    )[:65536]

    if not combined_text.strip():
        quality_flags.append("empty_document_text")
    elif ocr_pages_count > 0:
        quality_flags.append("scanned_pdf_ocr_applied")

    sub_type = "scanned_pdf" if ocr_pages_count > 0 and ocr_pages_count >= len(pages_preview) / 2 else "text_pdf"
    return ExtractionBundle(
        detected_type="pdf",
        category="pdf",
        sub_type=sub_type,
        reverse=reverse_info or make_reverse_info(mime_type="application/pdf", extension="pdf"),
        metadata={
            "page_count": total,
            "sampled_pages": len(pages_preview),
            "ocr_pages_count": ocr_pages_count,
            "encrypted": False,
            "pdf_info": pdf_info,
        },
        extracted_text=combined_text,
        structured_preview={
            "kind": "pdf",
            "page_count": total,
            "sampled_pages": len(pages_preview),
            "ocr_pages_count": ocr_pages_count,
            "pages_preview": pages_preview,
        },
        quality_flags=quality_flags,
        evidence={
            "page_count": total,
            "ocr_pages_count": ocr_pages_count,
            "text_chars": len(combined_text),
        },
    )


def _extract_docx(path: Path, options: dict[str, Any], reverse_info: dict[str, Any] | None) -> ExtractionBundle:
    from defusedxml import ElementTree

    blocks: list[dict[str, Any]] = []
    tables: list[list[list[str]]] = []
    text_parts: list[str] = []
    html_parts: list[str] = ['<div class="docx-preview">']
    heading_count = 0
    paragraph_count = 0
    list_item_count = 0
    quality_flags: list[str] = []

    def _paragraph_text(p_elem: Any) -> str:
        pieces: list[str] = []
        for elem in p_elem.iter():
            tag = _local_tag(elem.tag)
            if tag == "t" and elem.text:
                pieces.append(elem.text)
            elif tag == "tab":
                pieces.append("\t")
            elif tag in {"br", "cr"}:
                pieces.append("\n")
        return "".join(pieces).strip()

    def _paragraph_meta(p_elem: Any) -> tuple[int | None, bool]:
        heading_level: int | None = None
        is_list = False
        for child in p_elem:
            if _local_tag(child.tag) == "pPr":
                for prop in child:
                    ptag = _local_tag(prop.tag)
                    if ptag == "pStyle":
                        for attr_k, attr_v in prop.attrib.items():
                            if _local_tag(attr_k) == "val":
                                val = str(attr_v)
                                m = re.search(r"heading\s*([1-6])", val, re.IGNORECASE)
                                if m:
                                    heading_level = int(m.group(1))
                                elif val.lower() == "title":
                                    heading_level = 1
                    elif ptag == "numPr":
                        is_list = True
        return heading_level, is_list

    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            quality_flags.append("missing_document_xml")
            return ExtractionBundle(
                detected_type="docx",
                category="word",
                sub_type="docx",
                reverse=reverse_info
                or make_reverse_info(
                    mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    extension="docx",
                ),
                metadata={"paragraph_count": 0, "table_count": 0},
                extracted_text="",
                structured_preview={"kind": "word", "blocks": [], "tables": [], "safe_html": ""},
                quality_flags=quality_flags,
            )

        xml_bytes = zf.read("word/document.xml")
        root = ElementTree.fromstring(xml_bytes, forbid_dtd=True)

        body = None
        for child in root:
            if _local_tag(child.tag) == "body":
                body = child
                break
        container = body if body is not None else root

        for child in container:
            if len(blocks) >= 500:
                quality_flags.append("document_blocks_truncated")
                break
            tag = _local_tag(child.tag)
            if tag == "p":
                txt = _paragraph_text(child)
                if not txt:
                    continue
                h_level, is_list = _paragraph_meta(child)
                escaped = html.escape(txt)
                if h_level is not None:
                    heading_count += 1
                    blocks.append({"type": "heading", "level": h_level, "text": txt[:4096]})
                    html_parts.append(f"<h{h_level}>{escaped}</h{h_level}>")
                elif is_list:
                    list_item_count += 1
                    blocks.append({"type": "list_item", "text": txt[:4096]})
                    html_parts.append(f"<p class=\"docx-list-item\">&bull; {escaped}</p>")
                else:
                    paragraph_count += 1
                    blocks.append({"type": "paragraph", "text": txt[:4096]})
                    html_parts.append(f"<p>{escaped}</p>")
                text_parts.append(txt)
            elif tag == "tbl":
                rows_data: list[list[str]] = []
                for tr in child:
                    if _local_tag(tr.tag) != "tr":
                        continue
                    row_cells: list[str] = []
                    for tc in tr:
                        if _local_tag(tc.tag) != "tc":
                            continue
                        cell_paras = [
                            _paragraph_text(p)
                            for p in tc
                            if _local_tag(p.tag) == "p"
                        ]
                        cell_txt = " ".join(p for p in cell_paras if p).strip()
                        row_cells.append(cell_txt[:1024])
                    if row_cells:
                        rows_data.append(row_cells)
                    if len(rows_data) >= 100:
                        break
                if rows_data:
                    tables.append(rows_data)
                    blocks.append({"type": "table", "rows": rows_data[:50]})
                    html_parts.append('<table class="docx-table">')
                    for r_idx, row in enumerate(rows_data[:50]):
                        cell_tag = "th" if r_idx == 0 else "td"
                        cells_html = "".join(f"<{cell_tag}>{html.escape(c)}</{cell_tag}>" for c in row)
                        html_parts.append(f"<tr>{cells_html}</tr>")
                    html_parts.append("</table>")
                    for row in rows_data:
                        text_parts.append(" | ".join(row))

    html_parts.append("</div>")
    safe_html = "\n".join(html_parts)[:131072]
    extracted_text = "\n".join(text_parts)[:65536]
    if not extracted_text.strip():
        quality_flags.append("empty_document_text")

    return ExtractionBundle(
        detected_type="docx",
        category="word",
        sub_type="word_document",
        reverse=reverse_info
        or make_reverse_info(
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            extension="docx",
        ),
        metadata={
            "heading_count": heading_count,
            "paragraph_count": paragraph_count,
            "list_item_count": list_item_count,
            "table_count": len(tables),
            "block_count": len(blocks),
        },
        extracted_text=extracted_text,
        structured_preview={
            "kind": "word",
            "blocks": blocks[:200],
            "tables": tables[:20],
            "safe_html": safe_html,
            "heading_count": heading_count,
            "paragraph_count": paragraph_count,
            "list_item_count": list_item_count,
            "table_count": len(tables),
        },
        quality_flags=quality_flags,
        evidence={
            "heading_count": heading_count,
            "paragraph_count": paragraph_count,
            "table_count": len(tables),
            "text_chars": len(extracted_text),
        },
    )


def _extract_xlsx(path: Path, options: dict[str, Any], reverse_info: dict[str, Any] | None) -> ExtractionBundle:
    import openpyxl

    max_sheets = max(5, int(options.get("pages", 10)))
    max_preview_rows = min(100, max(20, int(options.get("rows", 100))))
    sheets_preview: list[dict[str, Any]] = []
    text_lines: list[str] = []
    quality_flags: list[str] = []
    total_rows_sampled = 0
    total_null_cells = 0
    total_cells = 0

    with path.open("rb") as source:
        workbook = openpyxl.load_workbook(source, read_only=True, data_only=True, keep_links=False)
        try:
            all_sheet_names = list(workbook.sheetnames)
            for sheet in workbook.worksheets[:max_sheets]:
                iterator = sheet.iter_rows(values_only=True)
                raw_header = next(iterator, None)
                if raw_header is None:
                    sheets_preview.append(
                        {
                            "name": sheet.title,
                            "headers": [],
                            "rows": [],
                            "row_count_sampled": 0,
                            "col_count": 0,
                            "null_cells": 0,
                            "total_cells": 0,
                            "null_ratio": 0.0,
                        }
                    )
                    continue

                headers = [
                    str(cell).strip() if cell is not None and str(cell).strip() else f"column_{i + 1}"
                    for i, cell in enumerate(raw_header)
                ]
                col_count = len(headers)
                preview_rows: list[list[Any]] = []
                sheet_nulls = 0
                sheet_cells = 0

                for row in itertools.islice(iterator, max_preview_rows):
                    padded = list(row)[:col_count]
                    if len(padded) < col_count:
                        padded.extend([None] * (col_count - len(padded)))
                    clean_row = [sanitize_json_value(v, max_str=512) for v in padded]
                    for v in clean_row:
                        sheet_cells += 1
                        if v is None or v == "":
                            sheet_nulls += 1
                    preview_rows.append(clean_row)

                total_rows_sampled += len(preview_rows)
                total_null_cells += sheet_nulls
                total_cells += sheet_cells
                null_ratio = round(sheet_nulls / max(1, sheet_cells), 4) if sheet_cells else 0.0

                sheets_preview.append(
                    {
                        "name": sheet.title,
                        "headers": headers[:100],
                        "rows": preview_rows,
                        "row_count_sampled": len(preview_rows),
                        "col_count": col_count,
                        "null_cells": sheet_nulls,
                        "total_cells": sheet_cells,
                        "null_ratio": null_ratio,
                    }
                )
                text_lines.append(f"[Sheet: {sheet.title}] " + ", ".join(headers[:30]))
                for r in preview_rows[:15]:
                    text_lines.append(" | ".join("" if v is None else str(v)[:120] for v in r[:20]))
        finally:
            workbook.close()

    overall_null_ratio = round(total_null_cells / max(1, total_cells), 4) if total_cells else 0.0
    if not sheets_preview or total_rows_sampled == 0:
        quality_flags.append("empty_spreadsheet")
    if overall_null_ratio > 0.5:
        quality_flags.append("high_null_ratio")

    return ExtractionBundle(
        detected_type="xlsx",
        category="excel",
        sub_type="spreadsheet",
        reverse=reverse_info
        or make_reverse_info(
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            extension="xlsx",
        ),
        metadata={
            "sheet_count": len(all_sheet_names),
            "sheet_names": all_sheet_names[:50],
            "sampled_sheets": len(sheets_preview),
            "total_rows_sampled": total_rows_sampled,
            "null_cells": total_null_cells,
            "total_cells": total_cells,
            "null_ratio": overall_null_ratio,
        },
        extracted_text="\n".join(text_lines)[:65536],
        structured_preview={
            "kind": "excel",
            "sheet_count": len(all_sheet_names),
            "sheets": sheets_preview,
            "null_ratio": overall_null_ratio,
        },
        quality_flags=quality_flags,
        evidence={
            "sheet_count": len(all_sheet_names),
            "total_rows_sampled": total_rows_sampled,
            "null_ratio": overall_null_ratio,
        },
    )


def _extract_pptx(path: Path, options: dict[str, Any], reverse_info: dict[str, Any] | None) -> ExtractionBundle:
    from defusedxml import ElementTree

    max_slides = max(10, int(options.get("pages", 30)))
    slides_preview: list[dict[str, Any]] = []
    text_parts: list[str] = []
    quality_flags: list[str] = []

    def _extract_xml_texts(xml_bytes: bytes) -> list[str]:
        root = ElementTree.fromstring(xml_bytes, forbid_dtd=True)
        texts: list[str] = []
        # Group text by paragraph (<a:p> or <p>) when possible
        paragraphs = [el for el in root.iter() if _local_tag(el.tag) == "p"]
        if paragraphs:
            for p in paragraphs:
                runs = [el.text for el in p.iter() if _local_tag(el.tag) == "t" and el.text]
                joined = "".join(runs).strip()
                if joined:
                    texts.append(joined)
        else:
            for el in root.iter():
                if _local_tag(el.tag) == "t" and el.text and el.text.strip():
                    texts.append(el.text.strip())
        return texts

    with zipfile.ZipFile(path, "r") as zf:
        all_names = set(zf.namelist())
        slide_entries: list[tuple[int, str]] = []
        for name in all_names:
            m = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
            if m:
                slide_entries.append((int(m.group(1)), name))
        slide_entries.sort(key=lambda pair: pair[0])

        for slide_num, slide_name in slide_entries[:max_slides]:
            slide_texts = _extract_xml_texts(zf.read(slide_name))
            notes_name = f"ppt/notesSlides/notesSlide{slide_num}.xml"
            notes_texts = _extract_xml_texts(zf.read(notes_name)) if notes_name in all_names else []

            title = slide_texts[0][:256] if slide_texts else f"Slide {slide_num}"
            slides_preview.append(
                {
                    "slide": slide_num,
                    "title": title,
                    "texts": [t[:2048] for t in slide_texts[:60]],
                    "notes": "\n".join(notes_texts)[:4096],
                }
            )
            block_lines = [f"[Slide {slide_num}]", *slide_texts]
            if notes_texts:
                block_lines.append("[Notes] " + " ".join(notes_texts))
            text_parts.append("\n".join(block_lines))

    extracted_text = "\n\n".join(text_parts)[:65536]
    if not extracted_text.strip():
        quality_flags.append("empty_presentation_text")

    return ExtractionBundle(
        detected_type="pptx",
        category="ppt",
        sub_type="presentation",
        reverse=reverse_info
        or make_reverse_info(
            mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            extension="pptx",
        ),
        metadata={
            "slide_count": len(slide_entries),
            "sampled_slides": len(slides_preview),
            "has_notes": any(bool(s["notes"]) for s in slides_preview),
        },
        extracted_text=extracted_text,
        structured_preview={
            "kind": "ppt",
            "slide_count": len(slide_entries),
            "slides": slides_preview,
        },
        quality_flags=quality_flags,
        evidence={
            "slide_count": len(slide_entries),
            "text_chars": len(extracted_text),
        },
    )


class DocumentExtractor:
    """Deterministic extractor for PDF, DOCX, XLSX, and PPTX documents."""

    name = "document"

    def can_handle(self, detected_type: str, category: str) -> bool:
        return detected_type in DOC_TYPES or category in {"pdf", "word", "excel", "ppt"}

    def extract(
        self,
        path: Path,
        options: dict[str, Any],
        *,
        detected_type: str,
        reverse_info: dict[str, Any] | None = None,
    ) -> ExtractionBundle:
        fmt = detected_type.lower()
        if fmt == "pdf":
            return _extract_pdf(path, options, reverse_info)
        if fmt == "docx":
            return _extract_docx(path, options, reverse_info)
        if fmt == "xlsx":
            return _extract_xlsx(path, options, reverse_info)
        if fmt == "pptx":
            return _extract_pptx(path, options, reverse_info)
        return ExtractionBundle(
            detected_type=fmt,
            category=category_for_type(fmt),
            sub_type=fmt,
            reverse=reverse_info or make_reverse_info(),
            quality_flags=["unsupported_document_variant"],
        )
