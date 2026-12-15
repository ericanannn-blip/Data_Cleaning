"""Streaming deterministic extractor for multi-conversation JSON and JSONL memory exports.

Supports:
- chatgpt_mapping: ChatGPT conversations.json with `mapping` node tree + `current_node`
- messages_array: Claude (`chat_messages`) and OpenAI/generic (`messages`) conversation arrays
- jsonl: Line-delimited JSON objects (streamed line by line)
- generic_array: Arbitrary top-level JSON arrays or wrapped record arrays
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .base import ExtractionBundle, make_reverse_info, sanitize_json_value

WRAPPER_ARRAY_KEYS = ("conversations", "records", "rows", "data", "events", "items", "messages")
SMALL_JSON_THRESHOLD_BYTES = 8 * 1024 * 1024  # 8 MiB
MAX_ITEM_TEXT_CHARS = 65536
MAX_PREVIEW_TURNS = 40
MAX_PREVIEW_TURN_CHARS = 1500


def _format_timestamp(raw: Any) -> str | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        # Handle millisecond epoch timestamps as well as seconds
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000.0
        if 0 < ts < 4_102_444_800:  # up to year 2100
            try:
                return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            except (OverflowError, OSError, ValueError):
                return str(raw)
        return str(raw)
    if isinstance(raw, str):
        return raw.strip()[:64] or None
    return str(raw)[:64]


def _extract_content_text(content: Any) -> str:
    """Deterministically flatten message content strings, parts lists, or typed blocks."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        pieces: list[str] = []
        for part in content:
            text = _extract_content_text(part)
            if text:
                pieces.append(text)
        return "\n".join(pieces).strip()
    if isinstance(content, dict):
        if "parts" in content and isinstance(content["parts"], list):
            return _extract_content_text(content["parts"])
        for key in ("text", "content", "value", "result"):
            val = content.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, (list, dict)):
                nested = _extract_content_text(val)
                if nested:
                    return nested
        # Avoid dumping huge raw binary/asset pointer dicts; keep compact label if present
        ctype = content.get("content_type") or content.get("type")
        if isinstance(ctype, str) and ctype not in {"text", "multimodal_text"}:
            return f"[{ctype}]"
        return ""
    return str(content).strip()


def _normalize_role(raw_role: Any) -> str:
    if not isinstance(raw_role, str):
        return "unknown"
    role = raw_role.strip().lower()
    if role in {"human", "user", "sender"}:
        return "user"
    if role in {"assistant", "ai", "bot", "model", "chatgpt", "claude"}:
        return "assistant"
    if role in {"system", "developer"}:
        return "system"
    if role in {"tool", "function"}:
        return "tool"
    return role or "unknown"


def _extract_chatgpt_turns(obj: dict[str, Any]) -> list[dict[str, Any]]:
    """Reconstruct linear chronological turns from ChatGPT `mapping` tree.

    Walks `current_node` -> `parent` back to root, then reverses.
    Falls back to topological/child traversal from root nodes if `current_node` is absent or invalid.
    """
    mapping = obj.get("mapping")
    if not isinstance(mapping, dict) or not mapping:
        return []

    node_ids: list[str] = []
    current = obj.get("current_node")
    if isinstance(current, str) and current in mapping:
        visited: set[str] = set()
        cursor: str | None = current
        while cursor and cursor in mapping and cursor not in visited:
            visited.add(cursor)
            node_ids.append(cursor)
            node = mapping.get(cursor)
            parent = node.get("parent") if isinstance(node, dict) else None
            cursor = parent if isinstance(parent, str) else None
        node_ids.reverse()
    else:
        # Fallback: find roots (parent is None or not in mapping) and traverse depth-first
        roots = [
            nid
            for nid, node in mapping.items()
            if isinstance(node, dict) and (node.get("parent") is None or node.get("parent") not in mapping)
        ]
        if not roots:
            roots = list(mapping.keys())[:1]
        visited = set()
        stack = list(reversed(roots))
        while stack:
            nid = stack.pop()
            if nid in visited or nid not in mapping:
                continue
            visited.add(nid)
            node_ids.append(nid)
            node = mapping.get(nid)
            children = node.get("children") if isinstance(node, dict) else None
            if isinstance(children, list):
                for child_id in reversed(children):
                    if isinstance(child_id, str) and child_id not in visited:
                        stack.append(child_id)
        # Append any disconnected nodes ordered by message create_time
        remaining = [nid for nid in mapping if nid not in visited]
        if remaining:
            def _sort_key(nid: str) -> float:
                n = mapping.get(nid)
                msg = n.get("message") if isinstance(n, dict) else None
                ct = msg.get("create_time") if isinstance(msg, dict) else None
                return float(ct) if isinstance(ct, (int, float)) else float("inf")
            remaining.sort(key=_sort_key)
            node_ids.extend(remaining)

    turns: list[dict[str, Any]] = []
    for nid in node_ids:
        node = mapping.get(nid)
        if not isinstance(node, dict):
            continue
        msg = node.get("message")
        if not isinstance(msg, dict):
            continue
        author = msg.get("author")
        raw_role = author.get("role") if isinstance(author, dict) else msg.get("role")
        role = _normalize_role(raw_role)
        text = _extract_content_text(msg.get("content"))
        if not text:
            continue
        turns.append(
            {
                "role": role,
                "text": text,
                "created_time": _format_timestamp(msg.get("create_time")),
            }
        )
    return turns


def _extract_messages_array_turns(messages: list[Any]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for entry in messages:
        if not isinstance(entry, dict):
            text = _extract_content_text(entry)
            if text:
                turns.append({"role": "unknown", "text": text, "created_time": None})
            continue
        raw_role = (
            entry.get("role")
            or entry.get("sender")
            or entry.get("author")
            or (entry.get("author", {}).get("role") if isinstance(entry.get("author"), dict) else None)
        )
        if isinstance(raw_role, dict):
            raw_role = raw_role.get("role") or raw_role.get("name")
        role = _normalize_role(raw_role)
        text = _extract_content_text(
            entry.get("content") if "content" in entry else entry.get("text")
        )
        if not text:
            continue
        created = _format_timestamp(
            entry.get("created_at") or entry.get("create_time") or entry.get("timestamp")
        )
        turns.append({"role": role, "text": text, "created_time": created})
    return turns


def _is_chatgpt_mapping_obj(obj: Any) -> bool:
    return isinstance(obj, dict) and isinstance(obj.get("mapping"), dict) and len(obj["mapping"]) > 0


def _messages_list_from_obj(obj: Any) -> list[Any] | None:
    if not isinstance(obj, dict):
        return None
    for key in ("chat_messages", "messages"):
        val = obj.get(key)
        if isinstance(val, list) and val and all(isinstance(x, dict) for x in val[:5]):
            return val
    return None


def _normalize_item(raw_obj: Any, item_index: int, default_format: str) -> dict[str, Any]:
    """Convert one parsed JSON object/record into the standardized memory_item schema."""
    source_format = default_format
    turns: list[dict[str, Any]] = []
    external_id: str | None = None
    title: str | None = None
    created_time: str | None = None

    if _is_chatgpt_mapping_obj(raw_obj):
        if default_format != "jsonl":
            source_format = "chatgpt_mapping"
        turns = _extract_chatgpt_turns(raw_obj)
        external_id = str(raw_obj.get("id") or raw_obj.get("conversation_id") or "") or None
        title = str(raw_obj.get("title") or "").strip() or None
        created_time = _format_timestamp(raw_obj.get("create_time") or raw_obj.get("created_at"))
    elif (msg_list := _messages_list_from_obj(raw_obj)) is not None:
        if default_format != "jsonl":
            source_format = "messages_array"
        turns = _extract_messages_array_turns(msg_list)
        external_id = str(
            raw_obj.get("uuid") or raw_obj.get("id") or raw_obj.get("conversation_id") or ""
        ) or None
        title = str(raw_obj.get("name") or raw_obj.get("title") or "").strip() or None
        created_time = _format_timestamp(
            raw_obj.get("created_at") or raw_obj.get("create_time") or raw_obj.get("updated_at")
        )
    elif isinstance(raw_obj, dict):
        external_id = str(
            raw_obj.get("id") or raw_obj.get("uuid") or raw_obj.get("external_id") or ""
        ) or None
        title = str(
            raw_obj.get("title") or raw_obj.get("name") or raw_obj.get("subject") or ""
        ).strip() or None
        created_time = _format_timestamp(
            raw_obj.get("created_at")
            or raw_obj.get("create_time")
            or raw_obj.get("timestamp")
            or raw_obj.get("date")
        )
        # Check if this single dict looks like a single message turn
        if any(k in raw_obj for k in ("role", "sender")) and any(k in raw_obj for k in ("content", "text")):
            turns = _extract_messages_array_turns([raw_obj])

    if turns:
        lines = [f"[{t['role']}] {t['text']}" for t in turns]
        extracted_text = "\n\n".join(lines)[:MAX_ITEM_TEXT_CHARS]
        turn_count = len(turns)
        user_char_count = sum(len(t["text"]) for t in turns if t["role"] == "user")
        roles = sorted({t["role"] for t in turns})
        if not title:
            first_user = next((t["text"] for t in turns if t["role"] == "user"), turns[0]["text"])
            title = first_user.splitlines()[0].strip()[:80] or f"Conversation #{item_index + 1}"
        if not created_time:
            created_time = next((t["created_time"] for t in turns if t.get("created_time")), None)
        preview = {
            "kind": "conversation",
            "title": title,
            "source_format": source_format,
            "turn_count": turn_count,
            "user_char_count": user_char_count,
            "roles": roles,
            "messages": [
                {
                    "role": t["role"],
                    "text": t["text"][:MAX_PREVIEW_TURN_CHARS],
                    "created_time": t["created_time"],
                }
                for t in turns[:MAX_PREVIEW_TURNS]
            ],
            "messages_truncated": len(turns) > MAX_PREVIEW_TURNS,
        }
    else:
        # Generic record / non-conversation object
        if isinstance(raw_obj, dict):
            text_parts = []
            for k, v in list(raw_obj.items())[:64]:
                if isinstance(v, (str, int, float, bool)):
                    text_parts.append(f"{k}: {v}")
                elif v is not None:
                    text_parts.append(f"{k}: {json.dumps(sanitize_json_value(v, max_str=512), ensure_ascii=False)}")
            extracted_text = "\n".join(text_parts)[:MAX_ITEM_TEXT_CHARS]
            preview_fields = sanitize_json_value(raw_obj, max_str=1024)
        else:
            extracted_text = str(raw_obj)[:MAX_ITEM_TEXT_CHARS]
            preview_fields = {"value": sanitize_json_value(raw_obj, max_str=1024)}
        turn_count = 0
        user_char_count = len(extracted_text)
        if not title:
            title = f"Record #{item_index + 1}"
        preview = {
            "kind": "record",
            "title": title,
            "source_format": source_format,
            "fields": preview_fields,
        }

    content_sha256 = hashlib.sha256(extracted_text.encode("utf-8")).hexdigest()
    return {
        "item_index": item_index,
        "external_id": external_id[:256] if external_id else None,
        "title": title[:256],
        "source_format": source_format,
        "created_time": created_time,
        "turn_count": turn_count,
        "user_char_count": user_char_count,
        "content_sha256": content_sha256,
        "preview": preview,
        "extracted_text": extracted_text,
    }


def _detect_jsonl_prefix(path: Path) -> bool:
    with path.open("rb") as fh:
        sample = fh.read(65536)
    try:
        text = sample.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = sample.decode("gb18030")
        except UnicodeDecodeError:
            return False
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return False
    if not (lines[0].startswith("{") and lines[1].startswith("{")):
        return False
    try:
        first = json.loads(lines[0])
        return isinstance(first, dict)
    except (ValueError, RecursionError):
        return False


def _iter_jsonl_objects(path: Path) -> Iterator[tuple[Any, bool]]:
    """Yield (parsed_object, ok) for each non-empty line in a JSONL file."""
    with path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                yield json.loads(stripped), True
            except (ValueError, RecursionError):
                yield None, False


def _iter_json_elements(path: Path) -> tuple[str, Iterator[Any]]:
    """Stream top-level or wrapper array elements from a JSON file using ijson for large files."""
    size = path.stat().st_size
    if size <= SMALL_JSON_THRESHOLD_BYTES:
        text = path.read_text(encoding="utf-8-sig")
        data = json.loads(text)
        if isinstance(data, list):
            return "generic_array", iter(data)
        if isinstance(data, dict):
            if _is_chatgpt_mapping_obj(data):
                return "chatgpt_mapping", iter([data])
            if _messages_list_from_obj(data) is not None:
                return "messages_array", iter([data])
            for key in WRAPPER_ARRAY_KEYS:
                if isinstance(data.get(key), list):
                    return "generic_array", iter(data[key])
            return "generic_array", iter([data])
        return "generic_array", iter([data])

    # Large JSON file (> 8 MiB): stream with ijson without loading into RAM
    import ijson

    with path.open("rb") as fh:
        head = fh.read(4096).lstrip(b"\xef\xbb\xbf \t\r\n")

    if head.startswith(b"["):
        def _gen_array() -> Iterator[Any]:
            with path.open("rb") as stream:
                for item in ijson.items(stream, "item", use_float=True):
                    yield item
        return "generic_array", _gen_array()

    # Top-level object: inspect first-level array keys
    found_key: str | None = None
    with path.open("rb") as stream:
        try:
            for prefix, event, _ in ijson.parse(stream, use_float=True):
                if event == "start_array" and prefix in WRAPPER_ARRAY_KEYS:
                    found_key = prefix
                    break
                if event == "start_map" and prefix == "mapping":
                    # Single huge ChatGPT conversation object
                    break
        except ijson.JSONError:
            pass

    if found_key:
        def _gen_wrapped() -> Iterator[Any]:
            with path.open("rb") as stream:
                for item in ijson.items(stream, f"{found_key}.item", use_float=True):
                    yield item
        return "generic_array", _gen_wrapped()

    # Fallback: parse single object if not a wrapper array
    text = path.read_text(encoding="utf-8-sig")
    data = json.loads(text)
    if _is_chatgpt_mapping_obj(data):
        return "chatgpt_mapping", iter([data])
    if _messages_list_from_obj(data) is not None:
        return "messages_array", iter([data])
    return "generic_array", iter([data])


def extract_json_memories(path: Path, max_items: int = 5000) -> dict[str, Any]:
    """Streamingly extract normalized conversation / memory items from a JSON or JSONL file."""
    path = Path(path)
    items: list[dict[str, Any]] = []
    parse_errors = 0
    total_seen = 0
    truncated = False
    roles_seen: set[str] = set()
    format_counts: dict[str, int] = {}
    total_turns = 0

    if _detect_jsonl_prefix(path):
        default_format = "jsonl"
        for obj, ok in _iter_jsonl_objects(path):
            if not ok:
                parse_errors += 1
                continue
            total_seen += 1
            if len(items) < max_items:
                normalized = _normalize_item(obj, len(items), default_format)
                items.append(normalized)
                fmt = normalized["source_format"]
                format_counts[fmt] = format_counts.get(fmt, 0) + 1
                total_turns += normalized["turn_count"]
                for r in normalized["preview"].get("roles", []):
                    roles_seen.add(r)
            else:
                truncated = True
    else:
        try:
            default_format, iterator = _iter_json_elements(path)
            for obj in iterator:
                total_seen += 1
                if len(items) < max_items:
                    normalized = _normalize_item(obj, len(items), default_format)
                    items.append(normalized)
                    fmt = normalized["source_format"]
                    format_counts[fmt] = format_counts.get(fmt, 0) + 1
                    total_turns += normalized["turn_count"]
                    for r in normalized["preview"].get("roles", []):
                        roles_seen.add(r)
                else:
                    truncated = True
        except Exception as exc:
            parse_errors += 1
            return {
                "source_format": "generic_array",
                "items": items,
                "total_items": total_seen,
                "truncated": truncated,
                "parse_errors": parse_errors,
                "error": f"{type(exc).__name__}: {exc}",
                "roles_seen": sorted(roles_seen),
                "total_turns": total_turns,
            }

    if format_counts:
        dominant_format = max(format_counts.items(), key=lambda kv: kv[1])[0]
    else:
        dominant_format = default_format

    return {
        "source_format": dominant_format,
        "items": items,
        "total_items": total_seen,
        "truncated": truncated,
        "parse_errors": parse_errors,
        "roles_seen": sorted(roles_seen),
        "total_turns": total_turns,
    }


class JsonMemoryExtractor:
    """Deterministic extractor for JSON / JSONL memory exports."""

    name = "json_memory"

    def can_handle(self, detected_type: str, category: str) -> bool:
        return detected_type in {"json", "jsonl"} or category == "json"

    def extract(
        self,
        path: Path,
        options: dict[str, Any],
        *,
        detected_type: str,
        reverse_info: dict[str, Any] | None = None,
    ) -> ExtractionBundle:
        max_items = int(options.get("max_memory_items", 5000))
        payload = extract_json_memories(path, max_items=max_items)
        items = payload["items"]
        source_format = payload["source_format"]
        quality_flags: list[str] = []

        if payload.get("error"):
            quality_flags.append("json_parse_error")
        if payload["parse_errors"] > 0:
            quality_flags.append("partial_parse_errors")
        if payload["truncated"]:
            quality_flags.append("memory_items_truncated")
        if not items:
            quality_flags.append("empty_memory_collection")

        combined_text = "\n\n---\n\n".join(
            f"# {it['title']}\n{it['extracted_text'][:2000]}" for it in items[:25]
        )[:65536]

        items_preview = [
            {
                "item_index": it["item_index"],
                "external_id": it["external_id"],
                "title": it["title"],
                "source_format": it["source_format"],
                "created_time": it["created_time"],
                "turn_count": it["turn_count"],
                "user_char_count": it["user_char_count"],
                "preview": it["preview"],
            }
            for it in items[:20]
        ]

        return ExtractionBundle(
            detected_type=detected_type if detected_type in {"json", "jsonl"} else "json",
            category="json",
            sub_type=source_format,
            reverse=reverse_info or make_reverse_info(mime_type="application/json", extension="json"),
            metadata={
                "source_format": source_format,
                "total_items": payload["total_items"],
                "extracted_items": len(items),
                "total_turns": payload["total_turns"],
                "roles_seen": payload["roles_seen"],
                "parse_errors": payload["parse_errors"],
            },
            extracted_text=combined_text,
            structured_preview={
                "kind": "json_memories",
                "source_format": source_format,
                "total_items": payload["total_items"],
                "total_turns": payload["total_turns"],
                "roles_seen": payload["roles_seen"],
                "items_preview": items_preview,
            },
            quality_flags=quality_flags,
            evidence={
                "source_format": source_format,
                "total_items": payload["total_items"],
                "total_turns": payload["total_turns"],
                "roles_seen": payload["roles_seen"],
            },
            memory_items=items,
            memory_items_truncated=bool(payload["truncated"]),
            memory_items_total=int(payload["total_items"]),
        )
