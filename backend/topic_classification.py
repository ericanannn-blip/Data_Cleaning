"""Deterministic topic candidates from bounded, extracted file content."""

import hashlib
import json
import re
import unicodedata

from .config import ROOT

RULES_BYTES = (ROOT / "site" / "topic-rules.json").read_bytes()
TAXONOMY_BYTES = (ROOT / "site" / "taxonomy.json").read_bytes()
RULES = json.loads(RULES_BYTES)
TAXONOMY = json.loads(TAXONOMY_BYTES)
VERSION = RULES["version"]
POLICY_FINGERPRINT = hashlib.sha256(RULES_BYTES + b"\0" + TAXONOMY_BYTES).hexdigest()
LABELS = {code: topic["label_zh"] for code, topic in TAXONOMY["topics"].items()}

TEXT_LIMIT = 65536
SKIP_KEYS = frozenset({"id", "filename", "file_name", "path", "url", "mimetype", "mime_type",
                       "role", "author", "type"})
MESSAGE_KEYS = frozenset({"content", "text", "message", "parts", "body"})
HAN = r"[\u2e80-\u2eff\u2f00-\u2fdf\u3005\u3007\u3021-\u3029\u3038-\u303b\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
HAN_SPACES = re.compile(rf"(?<={HAN})[\t ]+(?={HAN})")


def normalize(value):
    value = unicodedata.normalize("NFKC", value).lower()
    return re.sub(r"\s+", " ", HAN_SPACES.sub("", value))


def term_pattern(term):
    pattern = re.escape(normalize(term))
    if re.search(r"[a-z0-9]", term, re.IGNORECASE | re.ASCII):
        pattern = rf"(?<![a-z0-9]){pattern}(?![a-z0-9])"
    return re.compile(pattern)


DICTIONARY = {
    code: (
        [(term, strength, points, term_pattern(term))
         for strength, points in (("strong", 4), ("support", 2)) for term in rule[strength]],
        rule.get("suppress_when_strong_and_weak_only", []),
    )
    for code, rule in RULES["topics"].items()
}


def utf16_length(value):
    return len(value.encode("utf-16-le", errors="surrogatepass")) // 2


def classify_topic(text, *, kind="sample_text", coverage="sampled", extractor=None):
    evidence_input = {"kind": kind, "coverage": coverage}
    if extractor:
        evidence_input["extractor"] = extractor
    base = {"classifier_version": VERSION, "input": evidence_input, "topics": [], "tasks": [],
            "label_evidence": [], "taxonomy_reference": TAXONOMY["reference"]}
    if text is None:
        return {**base, "status": "unsupported", "reason": "no_readable_sample"}

    source = text[:TEXT_LIMIT].encode("utf-16-le", errors="surrogatepass")[:2 * TEXT_LIMIT]
    normalized = normalize(source.decode("utf-16-le", errors="surrogatepass"))
    candidates = []
    for code, (terms, suppressed_by) in DICTIONARY.items():
        matches = []
        for term, strength, points, pattern in terms:
            hit = pattern.search(normalized)
            if hit and not any(start <= hit.start() and end >= hit.end() for _, _, _, start, end in matches):
                matches.append((term, strength, points, hit.start(), hit.end()))
        score = sum(match[2] for match in matches)
        strong = any(match[1] == "strong" for match in matches)
        candidates.append((code, score, strong, matches, suppressed_by))

    strong_codes = {code for code, _, strong, _, _ in candidates if strong}
    eligible = [candidate for candidate in candidates if candidate[1] >= 4
                and (candidate[2] or not strong_codes.intersection(candidate[4]))]
    eligible.sort(key=lambda candidate: (-candidate[1], -candidate[2], candidate[0]))
    if not eligible:
        return {**base, "status": "insufficient_evidence", "reason": "below_rule_threshold"}
    if len(eligible) > 1 and not eligible[0][2] and eligible[0][1] == eligible[1][1]:
        return {**base, "status": "insufficient_evidence", "reason": "conflicting_weak_matches"}

    selected = [candidate for index, candidate in enumerate(eligible) if index == 0 or candidate[2]][:3]
    return {**base, "status": "classified", "reason": "topic_rules_matched",
            "topics": [{"code": code, "score": score} for code, score, _, _, _ in selected],
            "label_evidence": [
                {"code": code, "rule_id": f"topic:{code}", "rule_version": VERSION,
                 "term": term, "strength": strength, "start": utf16_length(normalized[:start]),
                 "end": utf16_length(normalized[:end])}
                for code, _, _, matches, _ in selected for term, strength, _, start, end in matches[:6]
            ]}


def text_values(value, depth=0):
    if depth > 15:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from text_values(child, depth + 1)
    elif isinstance(value, dict):
        author = value.get("author")
        role = value.get("role")
        if role is None and isinstance(author, dict):
            role = author.get("role")
        if isinstance(role, str) and role.lower() not in {"user", "human"}:
            return
        for key, child in value.items():
            if key.lower() not in SKIP_KEYS and (not role or key in MESSAGE_KEYS):
                yield from text_values(child, depth + 1)


def bounded_text(parts):
    strings, used = [], 0
    for part in parts:
        selected = part.strip()[:TEXT_LIMIT - used]
        if selected:
            strings.append(selected)
            used += len(selected) + 1
        if used >= TEXT_LIMIT:
            break
    return "\n".join(strings) or None


def classify_records(fmt, family, status, metadata, records):
    parts, extractor = (), None
    if fmt == "pdf" and status in {"sampled", "needs_review", "needs_ocr"}:
        ocr = {page["page"]: page.get("ocr_mean_word_confidence") or 0 for page in metadata.get("ocr_pages", [])}
        parts = (row.get("text", "") for row in records if ocr.get(row["page"], 100) >= 60)
        extractor = "pdf_sample"
    elif status == "sampled":
        if family == "media_asset" and (metadata.get("ocr_mean_word_confidence") or 0) >= 60:
            parts = (row.get("ocr_text", "") for row in records)
            extractor = "image_ocr"
        elif family == "document":
            parts = (row.get("text", "") for row in records)
            extractor = "document_sample"
        elif family == "tabular":
            if fmt in {"xlsx", "sqlite", "xml"}:
                records = [{key: value for key, value in row.items() if key != "tag" and
                            not key.startswith(("_sheet", "_table"))} for row in records]
            parts = text_values(records)
            extractor = "tabular_sample"

    return classify_topic(bounded_text(parts), kind=fmt, extractor=extractor)
