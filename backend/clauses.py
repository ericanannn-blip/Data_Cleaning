"""Deterministic, model-free Draft 2020-12 Clause Schema engine.

Zero LLM / Zero VLM: every clause decision is rule-driven, reproducible, and
accompanied by traceable ``rule_id``, ``rule_version``, ``certainty``
(``certain`` | ``uncertain`` | ``conflicting`` | ``unsupported``), and
structured ``evidence``.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from jsonschema import Draft202012Validator
except ImportError:  # pragma: no cover - optional runtime validator when using minimal requirements-lock.txt
    Draft202012Validator = None

from .config import ROOT
from .extractors.base import category_for_type, mime_and_extension_for_type
from .topic_classification import (
    LABELS as TOPIC_LABELS,
    RULES as TOPIC_RULES_DOC,
    TAXONOMY,
    TEXT_LIMIT,
    VERSION as TOPIC_RULES_VERSION,
    normalize,
    term_pattern,
    text_values,
)

CLAUSE_SCHEMA_VERSION = "1.0.0"
CLAUSE_ENGINE_VERSION = "clauses-1.0.0"
TASK_RULES_VERSION = "task-rules-1.0.0"
DRAFT_2020_12_URI = "https://json-schema.org/draft/2020-12/schema"

VALID_CERTAINTIES = ("certain", "uncertain", "conflicting", "unsupported")
VALID_CLAUSE_GROUPS = ("universal", "type_specific")
VALID_TARGET_TYPES = ("file", "memory_item")
VALID_OVERRIDE_AXES = ("topic", "task", "subtype")
VALID_OVERRIDE_STRENGTHS = ("strong", "support", "exclude")
VALID_REVIEW_DECISIONS = ("approved", "overridden", "unclassifiable")

TASK_LABELS: dict[str, str] = {
    code: str(entry.get("label_zh", code))
    for code, entry in TAXONOMY.get("tasks", {}).items()
}

# ---------------------------------------------------------------------------
# Draft 2020-12 JSON Schema for Clause Bundles
# ---------------------------------------------------------------------------

CLAUSE_JSON_SCHEMA: dict[str, Any] = {
    "$schema": DRAFT_2020_12_URI,
    "$id": f"urn:local:dat-lab:clause-bundle:{CLAUSE_SCHEMA_VERSION}",
    "title": "DAT Lab Clause Bundle",
    "type": "object",
    "required": [
        "target_type",
        "target_id",
        "schema_version",
        "summary",
        "universal",
        "type_specific",
        "clauses",
    ],
    "properties": {
        "$schema": {"type": "string"},
        "target_type": {"type": "string", "enum": list(VALID_TARGET_TYPES)},
        "target_id": {"type": "string", "minLength": 1},
        "schema_version": {"type": "string", "minLength": 1},
        "needs_review": {"type": "boolean"},
        "summary": {
            "type": "object",
            "required": ["total", "reviewed", "pending_review", "by_certainty"],
            "properties": {
                "total": {"type": "integer", "minimum": 0},
                "reviewed": {"type": "integer", "minimum": 0},
                "pending_review": {"type": "integer", "minimum": 0},
                "by_certainty": {
                    "type": "object",
                    "properties": {
                        "certain": {"type": "integer", "minimum": 0},
                        "uncertain": {"type": "integer", "minimum": 0},
                        "conflicting": {"type": "integer", "minimum": 0},
                        "unsupported": {"type": "integer", "minimum": 0},
                    },
                    "additionalProperties": {"type": "integer", "minimum": 0},
                },
            },
            "additionalProperties": True,
        },
        "universal": {
            "type": "array",
            "items": {"$ref": "#/$defs/clause"},
        },
        "type_specific": {
            "type": "array",
            "items": {"$ref": "#/$defs/clause"},
        },
        "clauses": {
            "type": "array",
            "items": {"$ref": "#/$defs/clause"},
        },
    },
    "additionalProperties": True,
    "$defs": {
        "review_record": {
            "type": "object",
            "required": ["decision"],
            "properties": {
                "id": {"type": ["string", "null"]},
                "clause_id": {"type": ["string", "null"]},
                "target_type": {"type": ["string", "null"]},
                "target_id": {"type": ["string", "null"]},
                "clause_key": {"type": ["string", "null"]},
                "decision": {"type": "string", "enum": list(VALID_REVIEW_DECISIONS)},
                "final_value": {},
                "reviewer_note": {"type": ["string", "null"]},
                "batch_group_key": {"type": ["string", "null"]},
                "reviewed_at": {"type": ["string", "null"]},
                "superseded_by": {"type": ["string", "null"]},
            },
            "additionalProperties": True,
        },
        "clause": {
            "type": "object",
            "required": [
                "clause_key",
                "clause_group",
                "value",
                "certainty",
                "rule_id",
                "rule_version",
                "evidence",
            ],
            "properties": {
                "id": {"type": ["string", "null"]},
                "target_type": {"type": "string", "enum": list(VALID_TARGET_TYPES)},
                "target_id": {"type": "string"},
                "clause_key": {"type": "string", "minLength": 1},
                "clause_group": {"type": "string", "enum": list(VALID_CLAUSE_GROUPS)},
                "value": {},
                "certainty": {"type": "string", "enum": list(VALID_CERTAINTIES)},
                "rule_id": {"type": "string", "minLength": 1},
                "rule_version": {"type": "string", "minLength": 1},
                "evidence": {"type": "object"},
                "updated_at": {"type": ["string", "null"]},
                "active_review": {
                    "anyOf": [
                        {"$ref": "#/$defs/review_record"},
                        {"type": "null"},
                    ]
                },
                "review_history": {
                    "type": "array",
                    "items": {"$ref": "#/$defs/review_record"},
                },
                "effective_value": {},
                "effective_status": {"type": ["string", "null"]},
            },
            "additionalProperties": True,
        },
    },
}

_BUNDLE_VALIDATOR = (
    Draft202012Validator(CLAUSE_JSON_SCHEMA) if Draft202012Validator is not None else None
)

# ---------------------------------------------------------------------------
# Deterministic Task Rules (covering every task code in site/taxonomy.json)
# ---------------------------------------------------------------------------

TASK_RULES_RAW: dict[str, dict[str, list[str]]] = {
    "CONVERSATION_PRACTICE": {
        "strong": [
            "对话练习", "對話練習", "口语练习", "口語練習", "角色扮演练习",
            "模拟面试", "模擬面試", "情景对话", "情景對話",
            "conversation practice", "speaking practice", "roleplay practice",
            "role-play practice", "practice speaking", "mock interview",
        ],
        "support": [
            "跟我对话", "和我对话", "口语对练", "口語對練", "扮演",
            "dialogue", "speaking partner", "roleplay", "role-play",
        ],
        "exclude": [],
    },
    "CREATE_EDIT_MEDIA": {
        "strong": [
            "生成图片", "生成圖片", "修改图片", "修改圖片", "编辑图片", "編輯圖片",
            "画一张图", "畫一張圖", "绘制图表", "繪製圖表", "制作海报", "製作海報",
            "剪辑视频", "剪輯視頻", "图片编辑", "圖片編輯",
            "generate an image", "create an image", "edit this image",
            "draw a diagram", "create a chart", "make a poster",
            "video editing", "audio editing", "photoshop",
        ],
        "support": [
            "配图", "配圖", "插画", "插畫", "海报", "海報", "修图", "修圖",
            "流程图", "流程圖", "svg", "diagram", "illustration", "poster",
        ],
        "exclude": [],
    },
    "FORMAT_CONVERT": {
        "strong": [
            "格式转换", "格式轉換", "转换为", "轉換為", "转成markdown", "转成json",
            "转成csv", "转成表格", "整理格式", "重新排版", "格式化输出",
            "convert to json", "convert to csv", "convert to markdown",
            "format conversion", "reformat this", "convert format",
            "export to csv", "export to json",
        ],
        "support": [
            "排版", "格式化", "转换格式", "整理成表格", "markdown表格",
            "reformat", "prettify", "serialize", "csv format", "json format",
        ],
        "exclude": [],
    },
    "DESIGN_TEACHING": {
        "strong": [
            "设计教案", "設計教案", "教学设计", "教學設計", "课堂流程", "課堂流程",
            "课程设计", "課程設計", "设计一节课", "設計一節課", "教学方案", "教學方案",
            "教学评价", "教學評量", "lesson plan", "design a lesson",
            "curriculum design", "instructional design", "teaching plan",
            "classroom activity plan",
        ],
        "support": [
            "教案", "教学目标", "教學目標", "课堂活动", "課堂活動", "教学环节",
            "rubric", "learning objectives", "syllabus", "teaching evaluation",
        ],
        "exclude": [],
    },
    "CODE_BUILD": {
        "strong": [
            "写一段代码", "寫一段代碼", "编写代码", "編寫代碼", "写一个脚本", "寫一個腳本",
            "编写程序", "編寫程式", "实现一个", "實現一個", "开发一个", "開發一個",
            "搭建系统", "搭建系統", "代码实现", "代碼實現",
            "write a python script", "write code", "implement a function",
            "build an api", "build a web app", "create a script",
            "develop a program", "code implementation",
        ],
        "support": [
            "写代码", "写脚本", "函数实现", "接口实现", "编程语言",
            "implement", "refactor", "endpoint", "dockerfile", "unit test",
        ],
        "exclude": [],
    },
    "APPLICATION_SUPPORT": {
        "strong": [
            "申请文书", "申請文書", "申请材料", "申請材料", "准备申请", "準備申請",
            "大学申请", "大學申請", "留学申请", "留學申請", "部长申请", "部長申請",
            "个人陈述", "個人陳述", "推荐信", "推薦信",
            "application essay", "personal statement", "college application",
            "application materials", "admission requirements", "letter of recommendation",
            "statement of purpose",
        ],
        "support": [
            "申请表", "申請表", "择校", "擇校", "录取要求", "錄取要求",
            "application deadline", "admissions", "cover letter", "resume review",
        ],
        "exclude": [],
    },
    "DEBUG_CONFIGURE": {
        "strong": [
            "报错", "報錯", "排查错误", "排查錯誤", "修复bug", "修復bug",
            "调试代码", "調試代碼", "环境配置", "環境配置", "配置失败", "配置失敗",
            "故障排查", "为什么报错", "解決報錯", "解决报错",
            "fix this error", "debug this", "troubleshoot", "stack trace",
            "traceback", "syntax error", "configuration error", "fix bug",
            "segfault", "exit code",
        ],
        "support": [
            "调试", "調試", "排错", "排錯", "异常", "異常", "崩溃", "崩潰",
            "bug", "exception", "error message", "configure", "misconfigured",
        ],
        "exclude": [],
    },
    "EXPLAIN_LEARN": {
        "strong": [
            "请解释", "請解釋", "解释一下", "解釋一下", "什么是", "什麼是",
            "原理是什么", "原理是什麼", "为什么会", "為什麼會", "帮我理解", "幫我理解",
            "概念讲解", "概念講解", "通俗解释", "通俗解釋",
            "explain how", "explain why", "what is the difference",
            "help me understand", "walk me through", "conceptual explanation",
            "can you explain",
        ],
        "support": [
            "解释", "解釋", "原理", "概念", "含义", "含義", "机制", "機制",
            "explain", "meaning", "concept", "intuition", "tutorial",
        ],
        "exclude": [],
    },
    "PLAN_ORGANIZE": {
        "strong": [
            "制定计划", "制定計畫", "活动安排", "活動安排", "日程安排", "日程安排",
            "时间规划", "時間規劃", "工作计划", "工作計畫", "学习计划", "學習計畫",
            "会议议程", "會議議程", "排期表", "项目规划", "專案規劃",
            "make a plan", "create a schedule", "action plan", "study plan",
            "event schedule", "meeting agenda", "project roadmap", "itinerary",
        ],
        "support": [
            "规划", "規劃", "日程", "排期", "清单", "清單", "时间表", "時間表",
            "schedule", "roadmap", "checklist", "timeline", "milestone",
        ],
        "exclude": [],
    },
    "TRANSLATE": {
        "strong": [
            "翻译成", "翻譯成", "翻译为", "翻譯為", "请翻译", "請翻譯",
            "译成英文", "譯成英文", "译成中文", "譯成中文", "中译英", "英译中",
            "双语对照", "雙語對照", "逐句翻译", "逐句翻譯",
            "translate this", "translate into", "translate to english",
            "translate to chinese", "translation of", "translate the following",
        ],
        "support": [
            "翻译", "翻譯", "译文", "譯文", "直译", "意译",
            "translate", "translation", "bilingual",
        ],
        "exclude": [],
    },
    "SUMMARIZE_EXTRACT": {
        "strong": [
            "总结一下", "總結一下", "摘要提取", "内容总结", "內容總結",
            "提取关键信息", "提取關鍵資訊", "要点汇总", "要點彙總", "归纳要点",
            "统计词频", "統計詞頻", "信息抽取", "資訊抽取",
            "summarize this", "summary of", "extract key points",
            "key takeaways", "tl;dr", "tldr", "extract information",
            "word frequency", "count occurrences",
        ],
        "support": [
            "总结", "總結", "摘要", "提炼", "提煉", "汇总", "彙總", "提取",
            "summarize", "summary", "extract", "takeaways", "digest",
        ],
        "exclude": [],
    },
    "SOLVE_EXERCISE": {
        "strong": [
            "求解", "解方程", "计算题", "計算題", "证明题", "證明題",
            "解答这道题", "解答這道題", "解题步骤", "解題步驟", "练习题", "練習題",
            "求出", "化简", "求导", "求积分", "求极限",
            "solve for", "solve the equation", "calculate the value",
            "find the value of", "prove that", "step-by-step solution",
            "homework problem", "practice problem",
        ],
        "support": [
            "解题", "解題", "习题", "習題", "题目", "題目", "答案", "计算", "計算",
            "solve", "compute", "exercise", "problem set", "quiz",
        ],
        "exclude": [],
    },
    "RESEARCH_COMPARE": {
        "strong": [
            "查找资料", "查找資料", "调研报告", "調研報告", "对比分析", "對比分析",
            "优缺点对比", "優缺點對比", "文献综述", "文獻綜述", "竞品分析", "競品分析",
            "比较一下", "比較一下", "核查资料", "核查資料",
            "compare and contrast", "pros and cons", "literature review",
            "research report", "fact check", "benchmark comparison",
            "in-depth comparison",
        ],
        "support": [
            "调研", "調研", "对比", "對比", "比较", "比較", "优缺点", "優缺點",
            "research", "compare", "comparison", "versus", "vs.", "investigate",
        ],
        "exclude": [],
    },
    "WRITE_REWRITE": {
        "strong": [
            "帮我写一篇", "幫我寫一篇", "撰写文章", "撰寫文章", "润色一下", "潤色一下",
            "改写这段", "改寫這段", "重写这段", "重寫這段", "扩写", "擴寫",
            "起草邮件", "起草郵件", "写一封信", "寫一封信", "论文润色", "論文潤色",
            "write an essay", "rewrite this", "paraphrase this",
            "proofread and polish", "draft an email", "copyediting",
            "improve my writing", "polish this paragraph",
        ],
        "support": [
            "撰写", "撰寫", "润色", "潤色", "改写", "改寫", "重写", "重寫",
            "起草", "作文", "文稿", "rewrite", "paraphrase", "proofread",
            "draft", "polish", "essay",
        ],
        "exclude": [],
    },
    "OTHER": {
        "strong": [],
        "support": [],
        "exclude": [],
    },
}


def _compile_rule_table(
    raw_rules: dict[str, dict[str, Any]],
) -> dict[str, tuple[list[tuple[str, str, int, re.Pattern[str]]], list[str]]]:
    compiled: dict[str, tuple[list[tuple[str, str, int, re.Pattern[str]]], list[str]]] = {}
    for code, spec in raw_rules.items():
        terms: list[tuple[str, str, int, re.Pattern[str]]] = []
        for strength, points in (("strong", 4), ("support", 2), ("exclude", 0)):
            for term in spec.get(strength, ()):
                if term:
                    terms.append((term, strength, points, term_pattern(term)))
        suppressed_by = list(spec.get("suppress_when_strong_and_weak_only", ()))
        compiled[code] = (terms, suppressed_by)
    return compiled


BASE_TOPIC_RULES = _compile_rule_table(TOPIC_RULES_DOC.get("topics", {}))
BASE_TASK_RULES = _compile_rule_table(TASK_RULES_RAW)

# Ensure every taxonomy code exists in compiled maps (even if empty, like OTHER)
for _code in TAXONOMY.get("topics", {}):
    BASE_TOPIC_RULES.setdefault(_code, ([], []))
for _code in TAXONOMY.get("tasks", {}):
    BASE_TASK_RULES.setdefault(_code, ([], []))


# ---------------------------------------------------------------------------
# Perceptual Hash Clustering Helpers
# ---------------------------------------------------------------------------

def _clean_hex_hash(value: str | None) -> str | None:
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    if cleaned.startswith("0x"):
        cleaned = cleaned[2:]
    if not cleaned:
        return None
    try:
        int(cleaned, 16)
    except ValueError:
        return None
    return cleaned


def hamming_distance_hex(a: str | None, b: str | None) -> int | None:
    """Return bit-level Hamming distance between two equal-length hex strings."""
    clean_a = _clean_hex_hash(a)
    clean_b = _clean_hex_hash(b)
    if clean_a is None or clean_b is None or len(clean_a) != len(clean_b):
        return None
    return (int(clean_a, 16) ^ int(clean_b, 16)).bit_count()


def assign_phash_cluster(
    phash: str | None,
    existing_phashes: dict[str, str] | None = None,
    max_distance: int = 8,
    *,
    self_file_id: str | None = None,
) -> dict[str, Any]:
    """Assign a canonical perceptual-hash cluster and report near-duplicate neighbors."""
    clean = _clean_hex_hash(phash)
    if clean is None:
        return {
            "phash": None,
            "cluster_id": None,
            "match_count": 0,
            "max_distance": max_distance,
            "nearest_files": [],
        }

    matches: list[dict[str, Any]] = []
    for fid, other_raw in (existing_phashes or {}).items():
        if self_file_id is not None and str(fid) == str(self_file_id):
            continue
        other_clean = _clean_hex_hash(other_raw)
        if other_clean is None:
            continue
        dist = hamming_distance_hex(clean, other_clean)
        if dist is not None and dist <= max_distance:
            matches.append(
                {
                    "file_id": str(fid),
                    "phash": other_clean,
                    "distance": dist,
                }
            )

    matches.sort(key=lambda item: (item["distance"], item["phash"], item["file_id"]))
    # Anchor cluster_id to the existing matching peer hash so incremental ingestion
    # assigns the same canonical cluster_id to newly arriving near-duplicates.
    if matches:
        canonical_hash = min(item["phash"] for item in matches)
    else:
        canonical_hash = clean

    return {
        "phash": clean,
        "cluster_id": f"ph_{canonical_hash}",
        "match_count": len(matches),
        "max_distance": max_distance,
        "nearest_files": matches[:20],
    }


# ---------------------------------------------------------------------------
# Rule Engine with Dynamic `rule_overrides` Merging
# ---------------------------------------------------------------------------

def _active_overrides(
    rule_overrides: list[dict[str, Any]] | None,
    axis: str,
) -> list[dict[str, Any]]:
    active: list[dict[str, Any]] = []
    for ov in rule_overrides or ():
        if not isinstance(ov, dict):
            continue
        if not ov.get("enabled", True):
            continue
        if ov.get("axis") != axis:
            continue
        code = str(ov.get("code") or "").strip()
        term = str(ov.get("term") or "").strip()
        strength = str(ov.get("strength") or "strong").strip().lower()
        if not code or not term or strength not in VALID_OVERRIDE_STRENGTHS:
            continue
        active.append(
            {
                "id": ov.get("id"),
                "axis": axis,
                "code": code,
                "strength": strength,
                "term": term,
            }
        )
    return active


def _classify_axis(
    axis: str,
    text: str | None,
    *,
    is_unreadable: bool = False,
    is_visual_only: bool = False,
    text_source: str = "extracted_text",
    rule_overrides: list[dict[str, Any]] | None = None,
    induced_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run deterministic rule scoring strictly against the 3-pass induced schema + local overrides.

    Predefined static taxonomies are intentionally NOT used here; files must first
    go through multi-pass programmatic screening to form a new corpus-specific schema.
    """
    categories = (
        list(induced_schema.get("categories") or [])
        if isinstance(induced_schema, dict)
        else []
    )
    has_induced = bool(categories)
    schema_version = (
        str(induced_schema.get("schema_version") or "induced-v1")
        if has_induced
        else "pending-induction"
    )
    schema_source = "induced_3pass" if has_induced else "pending_induction"
    labels: dict[str, str] = {
        str(cat["code"]): str(cat.get("label_zh") or cat["code"])
        for cat in categories
        if isinstance(cat, dict) and cat.get("code")
    }
    list_key = "topics" if axis == "topic" else "tasks"

    if is_unreadable:
        return {
            "value": {
                "classified": False,
                "primary": None,
                "primary_label_zh": None,
                "schema_version": schema_version if has_induced else None,
                "schema_source": schema_source,
                "candidates": [],
                list_key: [],
            },
            "certainty": "unsupported",
            "rule_id": f"{axis}:unsupported",
            "rule_version": schema_version,
            "evidence": {
                "reason": "unreadable_or_opaque_binary",
                "matched_terms": [],
                "matched_overrides": [],
                "excluded_codes": [],
                "text_length": 0,
                "text_source": text_source,
            },
        }

    if is_visual_only:
        return {
            "value": {
                "classified": False,
                "primary": None,
                "primary_label_zh": None,
                "schema_version": schema_version if has_induced else None,
                "schema_source": schema_source,
                "candidates": [],
                list_key: [],
            },
            "certainty": "uncertain",
            "rule_id": f"{axis}:visual_only_no_text",
            "rule_version": schema_version,
            "evidence": {
                "reason": "visual_only_no_text",
                "matched_terms": [],
                "matched_overrides": [],
                "excluded_codes": [],
                "text_length": 0,
                "text_source": text_source,
            },
        }

    raw_text = (text or "").strip()
    if not raw_text:
        return {
            "value": {
                "classified": False,
                "primary": None,
                "primary_label_zh": None,
                "schema_version": schema_version if has_induced else None,
                "schema_source": schema_source,
                "candidates": [],
                list_key: [],
            },
            "certainty": "uncertain",
            "rule_id": f"{axis}:empty_text",
            "rule_version": schema_version,
            "evidence": {
                "reason": "empty_extracted_text",
                "matched_terms": [],
                "matched_overrides": [],
                "excluded_codes": [],
                "text_length": 0,
                "text_source": text_source,
            },
        }

    bounded = raw_text[:TEXT_LIMIT]
    normalized = normalize(bounded)
    overrides = _active_overrides(rule_overrides, axis)

    if not has_induced and not overrides:
        return {
            "value": {
                "classified": False,
                "primary": None,
                "primary_label_zh": None,
                "schema_version": None,
                "schema_source": "pending_induction",
                "candidates": [],
                list_key: [],
            },
            "certainty": "uncertain",
            "rule_id": f"{axis}:awaiting_schema_induction",
            "rule_version": "pending-induction",
            "evidence": {
                "reason": "awaiting_3pass_schema_induction",
                "matched_terms": [],
                "matched_overrides": [],
                "excluded_codes": [],
                "text_length": len(raw_text),
                "text_source": text_source,
            },
        }

    base_version = schema_version if has_induced else "rule-override-only"
    if not has_induced and overrides:
        schema_source = "rule_override_only"

    # Build scoring dictionary exclusively from the 3-pass induced schema + active overrides
    merged_codes: dict[str, tuple[list[tuple[str, str, int, re.Pattern[str], Any]], list[str]]] = {}
    for cat in categories:
        if not isinstance(cat, dict) or not cat.get("code"):
            continue
        code = str(cat["code"])
        compiled: list[tuple[str, str, int, re.Pattern[str], Any]] = []
        for term in cat.get("strong_terms") or []:
            t = str(term).strip()
            if t:
                compiled.append((t, "strong", 4, term_pattern(t), None))
        for term in cat.get("support_terms") or []:
            t = str(term).strip()
            if t:
                compiled.append((t, "support", 2, term_pattern(t), None))
        merged_codes[code] = (compiled, [])

    strength_points = {"strong": 4, "support": 2, "exclude": 0}
    for ov in overrides:
        code = ov["code"]
        entry_terms, suppressed_by = merged_codes.setdefault(code, ([], []))
        ov_tuple = (
            ov["term"],
            ov["strength"],
            strength_points[ov["strength"]],
            term_pattern(ov["term"]),
            ov["id"],
        )
        # Put strong overrides ahead of support terms so they are never shadowed
        if ov["strength"] == "strong":
            entry_terms.insert(0, ov_tuple)
        else:
            entry_terms.append(ov_tuple)

    candidates: list[dict[str, Any]] = []
    all_matched_overrides: list[dict[str, Any]] = []
    excluded_codes: list[str] = []

    for code, (terms, suppressed_by) in merged_codes.items():
        positive_hits: list[dict[str, Any]] = []
        exclude_hits: list[dict[str, Any]] = []
        # Evaluate strong before support before exclude
        ordered_terms = sorted(
            terms,
            key=lambda item: (0 if item[1] == "strong" else (1 if item[1] == "support" else 2)),
        )
        for term, strength, points, pattern, ov_id in ordered_terms:
            hit = pattern.search(normalized)
            if not hit:
                continue
            if strength == "exclude":
                rec = {
                    "code": code,
                    "term": term,
                    "strength": strength,
                    "points": 0,
                    "start": hit.start(),
                    "end": hit.end(),
                    "override_id": ov_id,
                }
                exclude_hits.append(rec)
                if ov_id is not None:
                    all_matched_overrides.append(
                        {"id": ov_id, "code": code, "strength": strength, "term": term}
                    )
                continue

            # Skip spans completely contained inside an already-recorded positive hit for this code
            if any(h["start"] <= hit.start() and h["end"] >= hit.end() for h in positive_hits):
                continue
            rec = {
                "code": code,
                "term": term,
                "strength": strength,
                "points": points,
                "start": hit.start(),
                "end": hit.end(),
                "override_id": ov_id,
            }
            positive_hits.append(rec)
            if ov_id is not None:
                all_matched_overrides.append(
                    {"id": ov_id, "code": code, "strength": strength, "term": term}
                )

        score = sum(h["points"] for h in positive_hits)
        has_strong = any(h["strength"] == "strong" for h in positive_hits)
        if exclude_hits:
            excluded_codes.append(code)
        if positive_hits or exclude_hits:
            candidates.append(
                {
                    "code": code,
                    "score": score,
                    "strong": has_strong,
                    "hits": positive_hits,
                    "exclude_hits": exclude_hits,
                    "suppressed_by": suppressed_by,
                }
            )

    strong_codes = {c["code"] for c in candidates if c["strong"] and not c["exclude_hits"]}
    eligible = [
        c
        for c in candidates
        if c["score"] >= 4
        and (c["strong"] or not strong_codes.intersection(c["suppressed_by"]))
    ]
    eligible.sort(key=lambda c: (-c["score"], -int(c["strong"]), c["code"]))

    # Deduplicate matched overrides preserving order
    seen_ov: set[tuple[Any, str, str, str]] = set()
    dedup_overrides: list[dict[str, Any]] = []
    for ov in all_matched_overrides:
        key = (ov.get("id"), ov["code"], ov["strength"], ov["term"])
        if key not in seen_ov:
            seen_ov.add(key)
            dedup_overrides.append(ov)

    rule_version = (
        f"{base_version}+overrides({len(dedup_overrides)})"
        if dedup_overrides
        else base_version
    )

    # Four-state certainty decision
    if not eligible:
        weak_sorted = sorted(
            [c for c in candidates if c["score"] > 0],
            key=lambda c: (-c["score"], c["code"]),
        )[:3]
        weak_hits = [h for c in weak_sorted for h in c["hits"][:4]]
        return {
            "value": {
                "classified": False,
                "primary": None,
                "primary_label_zh": None,
                "schema_version": base_version,
                "schema_source": schema_source,
                "candidates": [
                    {
                        "code": c["code"],
                        "label_zh": labels.get(c["code"], c["code"]),
                        "score": c["score"],
                        "strong": c["strong"],
                    }
                    for c in weak_sorted
                ],
                list_key: [],
            },
            "certainty": "uncertain",
            "rule_id": f"{axis}:below_threshold",
            "rule_version": rule_version,
            "evidence": {
                "reason": "below_rule_threshold" if weak_sorted else "no_keyword_hits",
                "matched_terms": weak_hits,
                "matched_overrides": dedup_overrides,
                "excluded_codes": sorted(set(excluded_codes)),
                "text_length": len(raw_text),
                "text_source": text_source,
            },
        }

    top = eligible[0]
    second = eligible[1] if len(eligible) >= 2 else None

    is_exclude_conflict = bool(top["exclude_hits"])
    is_tie_conflict = second is not None and top["score"] == second["score"]
    is_strong_multi_conflict = (
        second is not None
        and top["strong"]
        and second["strong"]
        and (
            (top["score"] - second["score"]) <= 6
            or second["score"] >= top["score"] * 0.5
        )
    )

    if is_exclude_conflict or is_tie_conflict or is_strong_multi_conflict:
        certainty = "conflicting"
        if is_exclude_conflict:
            reason = "active_exclude_override_conflict"
        elif is_tie_conflict:
            reason = "tied_top_candidates"
        else:
            reason = "multiple_strong_candidates"
        selected = eligible[:3]
        rule_id = f"{axis}:conflicting"
    elif top["strong"] or (top["score"] >= 6 and (second is None or top["score"] - second["score"] >= 4)):
        certainty = "certain"
        reason = "strong_rule_match"
        selected = [top] + [c for c in eligible[1:3] if c["strong"]]
        rule_id = f"{axis}:{top['code']}"
    else:
        certainty = "uncertain"
        reason = "weak_support_only"
        selected = eligible[:3]
        rule_id = f"{axis}:weak_match"

    primary_code = top["code"] if certainty in {"certain", "conflicting"} else None
    matched_terms = [
        h for c in selected for h in (c["hits"][:6] + c["exclude_hits"][:3])
    ]

    return {
        "value": {
            "classified": bool(certainty == "certain" and primary_code is not None),
            "primary": primary_code,
            "primary_label_zh": labels.get(primary_code, primary_code) if primary_code else None,
            "schema_version": base_version,
            "schema_source": schema_source,
            "candidates": [
                {
                    "code": c["code"],
                    "label_zh": labels.get(c["code"], c["code"]),
                    "score": c["score"],
                    "strong": c["strong"],
                }
                for c in selected
            ],
            list_key: [c["code"] for c in selected],
        },
        "certainty": certainty,
        "rule_id": rule_id,
        "rule_version": rule_version,
        "evidence": {
            "reason": reason,
            "matched_terms": matched_terms,
            "matched_overrides": dedup_overrides,
            "excluded_codes": sorted(set(excluded_codes)),
            "text_length": len(raw_text),
            "text_source": text_source,
        },
    }


# ---------------------------------------------------------------------------
# Internal Helpers for Extracting Normalized Fields from Analysis & Workbench
# ---------------------------------------------------------------------------

def _clause(
    *,
    clause_key: str,
    clause_group: str,
    value: Any,
    certainty: str,
    rule_id: str,
    rule_version: str,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    if certainty not in VALID_CERTAINTIES:
        certainty = "uncertain"
    if clause_group not in VALID_CLAUSE_GROUPS:
        clause_group = "universal"
    return {
        "clause_key": clause_key,
        "clause_group": clause_group,
        "value": value,
        "certainty": certainty,
        "rule_id": rule_id,
        "rule_version": rule_version,
        "evidence": evidence if isinstance(evidence, dict) else {"detail": evidence},
    }


def _extract_file_text(
    analysis: dict[str, Any],
    wb: dict[str, Any],
    category: str,
) -> tuple[str, str]:
    """Extract deterministic text for rule scoring without ever fabricating text."""
    wb_text = wb.get("extracted_text")
    if isinstance(wb_text, str) and wb_text.strip():
        return wb_text, "workbench.extracted_text"

    # For images, only OCR text is permitted — never fabricate semantic captions!
    if category == "image":
        sample = analysis.get("sample") or []
        ocr_parts = [
            str(row.get("ocr_text", "")).strip()
            for row in sample
            if isinstance(row, dict) and str(row.get("ocr_text", "")).strip()
        ]
        if ocr_parts:
            return "\n".join(ocr_parts), "analysis.sample.ocr_text"
        return "", "image_ocr_empty"

    # For JSON conversations with memory_items
    mem_items = wb.get("memory_items") or []
    if mem_items:
        parts = [
            str(item.get("extracted_text", "")).strip()
            for item in mem_items[:50]
            if isinstance(item, dict) and str(item.get("extracted_text", "")).strip()
        ]
        if parts:
            return "\n".join(parts)[:TEXT_LIMIT], "workbench.memory_items"

    # Fallback to legacy analysis.sample
    sample = analysis.get("sample") or []
    if sample:
        parts = [s.strip() for s in text_values(sample) if isinstance(s, str) and s.strip()]
        if parts:
            return "\n".join(parts)[:TEXT_LIMIT], "analysis.sample"

    return "", "none"


def _evaluate_image_subtype(
    wb: dict[str, Any],
    wb_meta: dict[str, Any],
    wb_preview: dict[str, Any],
    extracted_text: str,
    file_record: dict[str, Any],
    rule_overrides: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Generate `image.subtype` clause with `axis == 'subtype'` override support."""
    base_subtype = (
        wb.get("sub_type")
        or wb_meta.get("subtype")
        or wb_meta.get("sub_type")
        or wb_preview.get("subtype")
        or "unknown_visual"
    )
    base_subtype = str(base_subtype)
    metrics = (
        wb_meta.get("heuristics")
        or wb_meta.get("metrics")
        or wb.get("evidence", {}).get("subtype_metrics")
        or {}
    )
    if not isinstance(metrics, dict):
        metrics = {}

    # Build searchable metadata + OCR haystack for subtype rule_overrides
    haystack_parts = [
        str(file_record.get("original_name") or ""),
        extracted_text or "",
        json.dumps(wb_meta.get("exif") or {}, ensure_ascii=False),
        json.dumps(wb_meta.get("png_text") or wb_meta.get("text_chunks") or {}, ensure_ascii=False),
    ]
    haystack = normalize(" ".join(haystack_parts))

    overrides = _active_overrides(rule_overrides, "subtype")
    matched_overrides: list[dict[str, Any]] = []
    positive_codes: dict[str, int] = {}
    excluded_codes: set[str] = set()

    for ov in overrides:
        pat = term_pattern(ov["term"])
        if pat.search(haystack):
            matched_overrides.append(
                {
                    "id": ov["id"],
                    "code": ov["code"],
                    "strength": ov["strength"],
                    "term": ov["term"],
                }
            )
            if ov["strength"] == "exclude":
                excluded_codes.add(ov["code"])
            else:
                pts = 4 if ov["strength"] == "strong" else 2
                positive_codes[ov["code"]] = positive_codes.get(ov["code"], 0) + pts

    chosen_subtype = base_subtype
    certainty = "certain" if base_subtype != "unknown_visual" else "uncertain"
    reason = "image_heuristic"

    if positive_codes:
        ranked = sorted(positive_codes.items(), key=lambda kv: (-kv[1], kv[0]))
        top_code, top_score = ranked[0]
        if len(ranked) >= 2 and ranked[1][1] == top_score:
            certainty = "conflicting"
            reason = "conflicting_subtype_overrides"
            chosen_subtype = top_code
        elif top_code in excluded_codes:
            certainty = "conflicting"
            reason = "excluded_subtype_override"
            chosen_subtype = top_code
        else:
            chosen_subtype = top_code
            certainty = "certain" if top_score >= 4 else "uncertain"
            reason = "subtype_override_matched"
    elif base_subtype in excluded_codes:
        certainty = "conflicting"
        reason = "base_subtype_excluded_by_override"

    rule_version = (
        f"{CLAUSE_ENGINE_VERSION}+overrides({len(matched_overrides)})"
        if matched_overrides
        else CLAUSE_ENGINE_VERSION
    )
    return _clause(
        clause_key="image.subtype",
        clause_group="type_specific",
        value={"subtype": chosen_subtype, "base_subtype": base_subtype, "metrics": metrics},
        certainty=certainty,
        rule_id=f"image:subtype:{chosen_subtype}",
        rule_version=rule_version,
        evidence={
            "reason": reason,
            "base_subtype": base_subtype,
            "metrics": metrics,
            "matched_overrides": matched_overrides,
            "excluded_codes": sorted(excluded_codes),
        },
    )


def _generate_image_clauses(
    file_record: dict[str, Any],
    analysis: dict[str, Any],
    wb: dict[str, Any],
    extracted_text: str,
    rule_overrides: list[dict[str, Any]] | None,
    existing_phashes: dict[str, str] | None,
) -> list[dict[str, Any]]:
    wb_meta = wb.get("metadata") if isinstance(wb.get("metadata"), dict) else {}
    wb_preview = wb.get("structured_preview") if isinstance(wb.get("structured_preview"), dict) else {}
    a_meta = analysis.get("metadata") if isinstance(analysis.get("metadata"), dict) else {}
    quality_flags = list(wb.get("quality_flags") or [])

    clauses: list[dict[str, Any]] = []

    # 1. image.subtype
    clauses.append(
        _evaluate_image_subtype(
            wb, wb_meta, wb_preview, extracted_text, file_record, rule_overrides
        )
    )

    # 2. image.ocr_quality
    ocr_dict = wb_meta.get("ocr") if isinstance(wb_meta.get("ocr"), dict) else {}
    if not ocr_dict and isinstance(wb_preview.get("ocr"), dict):
        ocr_dict = wb_preview["ocr"]

    word_count = ocr_dict.get("word_count")
    if word_count is None:
        word_count = wb_meta.get("ocr_word_count")
    if word_count is None:
        word_count = wb_meta.get("word_count")
    if word_count is None:
        word_count = len(extracted_text.split()) if extracted_text.strip() else 0
    word_count = int(word_count or 0)

    mean_conf = ocr_dict.get("mean_confidence")
    if mean_conf is None:
        mean_conf = wb_meta.get("ocr_mean_confidence")
    if mean_conf is None:
        mean_conf = wb_meta.get("ocr_mean_word_confidence")
    if mean_conf is None:
        mean_conf = a_meta.get("ocr_mean_word_confidence")
    mean_conf_val = float(mean_conf) if mean_conf is not None else None

    text_area_ratio = ocr_dict.get("text_area_ratio")
    if text_area_ratio is None:
        text_area_ratio = wb_meta.get("text_area_ratio")
    if text_area_ratio is None:
        text_area_ratio = wb_meta.get("ocr_text_area_ratio")
    text_area_val = float(text_area_ratio) if text_area_ratio is not None else 0.0

    ocr_available = ocr_dict.get("available", wb_meta.get("ocr_available", True))
    if not ocr_available and word_count == 0:
        ocr_certainty = "unsupported"
    elif word_count == 0 or "visual_only_no_text" in quality_flags:
        ocr_certainty = "uncertain"
    elif mean_conf_val is not None and mean_conf_val < 60.0:
        ocr_certainty = "uncertain"
    else:
        ocr_certainty = "certain"

    clauses.append(
        _clause(
            clause_key="image.ocr_quality",
            clause_group="type_specific",
            value={
                "word_count": word_count,
                "mean_confidence": mean_conf_val,
                "text_area_ratio": round(text_area_val, 4),
                "has_text": word_count > 0,
            },
            certainty=ocr_certainty,
            rule_id="image:ocr_quality",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "ocr_available": bool(ocr_available),
                "char_count": len(extracted_text.strip()),
                "quality_flags": quality_flags,
            },
        )
    )

    # 3. image.qr_detected
    raw_qr = (
        wb_meta.get("qr_codes")
        if "qr_codes" in wb_meta
        else wb_meta.get("barcodes")
        if "barcodes" in wb_meta
        else wb_preview.get("qr_codes")
        if "qr_codes" in wb_preview
        else []
    )
    if isinstance(raw_qr, dict):
        qr_codes = raw_qr.get("codes") or raw_qr.get("items") or []
    elif isinstance(raw_qr, list):
        qr_codes = raw_qr
    else:
        qr_codes = []

    qr_available = wb_meta.get("qr_available", True)
    qr_certainty = "certain" if (qr_available or qr_codes) else "unsupported"
    clauses.append(
        _clause(
            clause_key="image.qr_detected",
            clause_group="type_specific",
            value={
                "detected": len(qr_codes) > 0,
                "count": len(qr_codes),
                "codes": qr_codes[:20],
            },
            certainty=qr_certainty,
            rule_id="image:qr_detected",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "decoder_available": bool(qr_available),
                "count": len(qr_codes),
            },
        )
    )

    # 4. image.phash_cluster
    hashes = wb_meta.get("hashes") if isinstance(wb_meta.get("hashes"), dict) else {}
    phash = wb_meta.get("phash") or hashes.get("phash") or wb_preview.get("phash")
    dhash = wb_meta.get("dhash") or hashes.get("dhash") or wb_preview.get("dhash")
    cluster = assign_phash_cluster(
        phash,
        existing_phashes,
        max_distance=8,
        self_file_id=file_record.get("id"),
    )
    if cluster["phash"] is None:
        ph_certainty = "unsupported"
    elif cluster["match_count"] > 0:
        # Near-duplicate image cluster enters uncertain review for batch adjudication
        ph_certainty = "uncertain"
    else:
        ph_certainty = "certain"

    clauses.append(
        _clause(
            clause_key="image.phash_cluster",
            clause_group="type_specific",
            value={
                "phash": cluster["phash"],
                "dhash": _clean_hex_hash(dhash),
                "cluster_id": cluster["cluster_id"],
                "match_count": cluster["match_count"],
                "nearest_files": cluster["nearest_files"],
            },
            certainty=ph_certainty,
            rule_id="image:phash_cluster",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "max_distance": cluster["max_distance"],
                "match_count": cluster["match_count"],
                "nearest_files": cluster["nearest_files"],
            },
        )
    )

    return clauses


def _generate_document_table_clauses(
    category: str,
    detected_type: str,
    analysis: dict[str, Any],
    wb: dict[str, Any],
) -> list[dict[str, Any]]:
    wb_meta = wb.get("metadata") if isinstance(wb.get("metadata"), dict) else {}
    wb_preview = wb.get("structured_preview") if isinstance(wb.get("structured_preview"), dict) else {}
    a_meta = analysis.get("metadata") if isinstance(analysis.get("metadata"), dict) else {}
    quality_flags = list(wb.get("quality_flags") or [])
    a_status = str(analysis.get("status") or "")

    clauses: list[dict[str, Any]] = []

    # Collect structure counts across Word / PDF / Excel / PPT / CSV
    page_count = wb_meta.get("page_count") or a_meta.get("page_count")
    slide_count = wb_meta.get("slide_count") or (
        len(wb_preview.get("slides", [])) if isinstance(wb_preview.get("slides"), list) else None
    )
    sheet_list = wb_preview.get("sheets") if isinstance(wb_preview.get("sheets"), list) else []
    sheet_count = wb_meta.get("sheet_count") or (len(sheet_list) if sheet_list else None)
    paragraph_count = wb_meta.get("paragraph_count") or (
        len(wb_preview.get("paragraphs", [])) if isinstance(wb_preview.get("paragraphs"), list) else None
    )
    tables_list = wb_preview.get("tables") if isinstance(wb_preview.get("tables"), list) else []
    table_count = wb_meta.get("table_count")
    if table_count is None:
        table_count = len(tables_list) if tables_list else (len(sheet_list) if sheet_list else 0)

    structure_val: dict[str, Any] = {
        "category": category,
        "detected_type": detected_type,
    }
    if page_count is not None:
        structure_val["page_count"] = int(page_count)
    if slide_count is not None:
        structure_val["slide_count"] = int(slide_count)
    if sheet_count is not None:
        structure_val["sheet_count"] = int(sheet_count)
    if paragraph_count is not None:
        structure_val["paragraph_count"] = int(paragraph_count)
    if table_count:
        structure_val["table_count"] = int(table_count)

    if a_status in {"corrupt", "error", "unsupported", "dependency_missing"}:
        doc_certainty = "unsupported"
    elif a_status in {"needs_ocr", "needs_review", "empty_content"} or "truncated" in quality_flags:
        doc_certainty = "uncertain"
    else:
        doc_certainty = "certain"

    clauses.append(
        _clause(
            clause_key="document.structure",
            clause_group="type_specific",
            value=structure_val,
            certainty=doc_certainty,
            rule_id=f"document:structure:{category}",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "analysis_status": a_status,
                "quality_flags": quality_flags,
                "metrics": structure_val,
            },
        )
    )

    # Emit table.quality for spreadsheets/tables or documents containing tables
    has_tables = category in {"excel", "table"} or bool(table_count) or bool(sheet_list) or bool(tables_list)
    if has_tables:
        row_count = int(wb_meta.get("row_count") or wb_meta.get("total_rows") or 0)
        col_count = int(wb_meta.get("column_count") or wb_meta.get("max_columns") or 0)
        null_cells = 0
        total_cells = 0
        has_headers = False

        if sheet_list:
            for sh in sheet_list:
                if not isinstance(sh, dict):
                    continue
                headers = sh.get("headers") or sh.get("columns") or []
                if headers:
                    has_headers = True
                    col_count = max(col_count, len(headers))
                rows = sh.get("rows") or []
                sh_rows = int(sh.get("row_count") or len(rows))
                row_count = max(row_count, sh_rows) if row_count == 0 else row_count + len(rows)
                for r in rows:
                    if isinstance(r, list):
                        total_cells += len(r)
                        null_cells += sum(1 for cell in r if cell is None or str(cell).strip() == "")
                        col_count = max(col_count, len(r))
                    elif isinstance(r, dict):
                        total_cells += len(r)
                        null_cells += sum(1 for cell in r.values() if cell is None or str(cell).strip() == "")
                        col_count = max(col_count, len(r))
        elif tables_list:
            for tbl in tables_list:
                rows = tbl if isinstance(tbl, list) else (tbl.get("rows") if isinstance(tbl, dict) else [])
                if rows:
                    has_headers = True
                    row_count += len(rows)
                    for r in rows:
                        if isinstance(r, list):
                            total_cells += len(r)
                            null_cells += sum(1 for cell in r if cell is None or str(cell).strip() == "")
                            col_count = max(col_count, len(r))
        elif isinstance(analysis.get("sample"), list) and analysis["sample"]:
            sample_rows = [r for r in analysis["sample"] if isinstance(r, dict)]
            row_count = max(row_count, len(sample_rows))
            for r in sample_rows:
                keys = [k for k in r.keys() if not str(k).startswith("_")]
                if keys:
                    has_headers = True
                    col_count = max(col_count, len(keys))
                    total_cells += len(keys)
                    null_cells += sum(1 for k in keys if r.get(k) is None or str(r.get(k)).strip() == "")

        if wb_meta.get("null_ratio") is not None:
            null_ratio = float(wb_meta["null_ratio"])
        else:
            null_ratio = round(null_cells / total_cells, 4) if total_cells > 0 else 0.0

        if a_status in {"corrupt", "error", "unsupported"}:
            tbl_certainty = "unsupported"
        elif row_count == 0 or col_count == 0 or null_ratio >= 0.5:
            tbl_certainty = "uncertain"
        else:
            tbl_certainty = "certain"

        clauses.append(
            _clause(
                clause_key="table.quality",
                clause_group="type_specific",
                value={
                    "sheet_count": int(sheet_count or 0),
                    "table_count": int(table_count or len(sheet_list) or len(tables_list) or (1 if row_count else 0)),
                    "row_count": int(row_count),
                    "column_count": int(col_count),
                    "null_ratio": round(null_ratio, 4),
                    "has_headers": has_headers,
                },
                certainty=tbl_certainty,
                rule_id="table:quality",
                rule_version=CLAUSE_ENGINE_VERSION,
                evidence={
                    "total_cells_inspected": total_cells,
                    "null_cells": null_cells,
                    "null_ratio": round(null_ratio, 4),
                    "quality_flags": quality_flags,
                },
            )
        )

    return clauses


def _generate_conversation_clauses(
    *,
    source_format: str,
    item_count: int,
    turn_count: int,
    user_char_count: int,
    roles: list[str],
    user_turn_count: int,
    external_id: str | None = None,
    title: str | None = None,
) -> list[dict[str, Any]]:
    fmt = source_format or "unknown"
    if fmt in {"chatgpt_mapping", "messages_array", "jsonl"}:
        fmt_certainty = "certain"
    elif fmt == "generic_array":
        fmt_certainty = "uncertain"
    else:
        fmt_certainty = "unsupported"

    clean_roles = sorted({str(r).lower() for r in roles if r})
    has_user = user_char_count > 0 or ("user" in clean_roles) or ("human" in clean_roles)

    return [
        _clause(
            clause_key="conversation.format",
            clause_group="type_specific",
            value={
                "source_format": fmt,
                "item_count": int(item_count),
            },
            certainty=fmt_certainty,
            rule_id=f"conversation:format:{fmt}",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "source_format": fmt,
                "external_id": external_id,
                "title": title,
            },
        ),
        _clause(
            clause_key="conversation.turns",
            clause_group="type_specific",
            value={
                "turn_count": int(turn_count),
                "user_turn_count": int(user_turn_count),
                "user_char_count": int(user_char_count),
            },
            certainty="certain" if turn_count > 0 else "uncertain",
            rule_id="conversation:turns",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "turn_count": int(turn_count),
                "user_turn_count": int(user_turn_count),
                "user_char_count": int(user_char_count),
            },
        ),
        _clause(
            clause_key="conversation.role_scope",
            clause_group="type_specific",
            value={
                "roles": clean_roles,
                "has_user_text": bool(has_user),
                "user_only_classification": True,
            },
            certainty="certain" if has_user else "uncertain",
            rule_id="conversation:role_scope",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "roles": clean_roles,
                "user_char_count": int(user_char_count),
            },
        ),
    ]


# ---------------------------------------------------------------------------
# Public Clause Generators
# ---------------------------------------------------------------------------

def generate_file_clauses(
    file_record: dict[str, Any],
    analysis: dict[str, Any],
    rule_overrides: list[dict[str, Any]] | None = None,
    existing_phashes: dict[str, str] | None = None,
    induced_topic_schema: dict[str, Any] | None = None,
    induced_task_schema: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Generate deterministic universal + type-specific clauses for a file record."""
    analysis = analysis if isinstance(analysis, dict) else {}
    wb = analysis.get("workbench") if isinstance(analysis.get("workbench"), dict) else {}
    rev = wb.get("reverse") if isinstance(wb.get("reverse"), dict) else {}
    wb_meta = wb.get("metadata") if isinstance(wb.get("metadata"), dict) else {}
    wb_preview = wb.get("structured_preview") if isinstance(wb.get("structured_preview"), dict) else {}
    quality_flags = list(wb.get("quality_flags") or [])

    detected_type = str(
        wb.get("detected_type")
        or analysis.get("format")
        or file_record.get("detected_type")
        or "unknown"
    ).lower()
    family = analysis.get("family")
    category = str(wb.get("category") or category_for_type(detected_type, family))
    default_mime, default_ext = mime_and_extension_for_type(detected_type)
    mime_type = str(rev.get("mime_type") or file_record.get("mime_type") or default_mime)
    real_ext = str(rev.get("extension") or default_ext).lstrip(".")
    orig_ext = str(file_record.get("extension") or "").lstrip(".")

    extracted_text, text_source = _extract_file_text(analysis, wb, category)
    a_status = str(analysis.get("status") or "")

    is_opaque_binary = detected_type in {"unknown", "empty", "binary"} or category == "binary"
    is_unreadable = (
        is_opaque_binary
        or a_status in {"corrupt", "dependency_missing", "resource_limit", "error"}
    ) and not extracted_text.strip()

    is_visual_only = (
        category == "image"
        and not extracted_text.strip()
        and (
            "visual_only_no_text" in quality_flags
            or int((wb_meta.get("ocr") or {}).get("word_count", wb_meta.get("ocr_word_count", 0)) or 0) == 0
        )
    )

    clauses: list[dict[str, Any]] = []

    # 1. Universal: source.file_type
    if is_opaque_binary:
        ft_certainty = "unsupported"
    elif file_record.get("confidence") == "signature" or rev.get("applied") or detected_type not in {"text", "unknown"}:
        ft_certainty = "certain"
    else:
        ft_certainty = "certain" if extracted_text.strip() else "uncertain"

    clauses.append(
        _clause(
            clause_key="source.file_type",
            clause_group="universal",
            value={
                "detected_type": detected_type,
                "category": category,
                "mime_type": mime_type,
                "extension": real_ext,
                "original_extension": orig_ext,
            },
            certainty=ft_certainty,
            rule_id="source:file_type",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "magic_bytes": file_record.get("magic_bytes"),
                "confidence": file_record.get("confidence"),
                "family": family,
                "original_name": file_record.get("original_name"),
            },
        )
    )

    # 2. Universal: source.reverse_status
    rev_status = str(rev.get("status") or "original")
    rev_steps = list(rev.get("steps") or [])
    rev_applied = bool(rev.get("applied", False))
    rev_certainty = "unsupported" if rev_status == "failed" else "certain"
    clauses.append(
        _clause(
            clause_key="source.reverse_status",
            clause_group="universal",
            value={
                "applied": rev_applied,
                "status": rev_status,
                "steps": rev_steps,
                "extension": real_ext,
                "mime_type": mime_type,
            },
            certainty=rev_certainty,
            rule_id="source:reverse_status",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "steps": rev_steps,
                "cache_path_present": bool(rev.get("cache_path")),
            },
        )
    )

    # 3. Universal: content.readability
    if is_unreadable:
        read_status = "unreadable"
        read_certainty = "unsupported"
        readable = False
    elif is_visual_only:
        read_status = "visual_only"
        read_certainty = "uncertain"
        readable = False
    elif extracted_text.strip():
        read_status = "readable"
        read_certainty = "certain"
        readable = True
    elif category in {"media", "archive", "database", "scientific", "excel", "table"}:
        read_status = "structured_only"
        read_certainty = "certain" if a_status not in {"corrupt", "error"} else "unsupported"
        readable = True
    else:
        read_status = "unreadable"
        read_certainty = "uncertain"
        readable = False

    clauses.append(
        _clause(
            clause_key="content.readability",
            clause_group="universal",
            value={
                "readable": readable,
                "status": read_status,
                "text_length": len(extracted_text.strip()),
                "text_source": text_source,
                "quality_flags": quality_flags,
            },
            certainty=read_certainty,
            rule_id="content:readability",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "analysis_status": a_status,
                "printable_ratio": file_record.get("printable_ratio"),
                "text_length": len(extracted_text.strip()),
                "quality_flags": quality_flags,
            },
        )
    )

    # 4. Universal: topic.classification
    topic_res = _classify_axis(
        "topic",
        extracted_text,
        is_unreadable=is_unreadable,
        is_visual_only=is_visual_only,
        text_source=text_source,
        rule_overrides=rule_overrides,
        induced_schema=induced_topic_schema,
    )
    clauses.append(
        _clause(
            clause_key="topic.classification",
            clause_group="universal",
            **topic_res,
        )
    )

    # 5. Universal: task.classification
    task_res = _classify_axis(
        "task",
        extracted_text,
        is_unreadable=is_unreadable,
        is_visual_only=is_visual_only,
        text_source=text_source,
        rule_overrides=rule_overrides,
        induced_schema=induced_task_schema,
    )
    clauses.append(
        _clause(
            clause_key="task.classification",
            clause_group="universal",
            **task_res,
        )
    )

    # Type-specific clauses
    if category == "image":
        clauses.extend(
            _generate_image_clauses(
                file_record,
                analysis,
                wb,
                extracted_text,
                rule_overrides,
                existing_phashes,
            )
        )
    elif category in {"word", "pdf", "excel", "ppt", "table"}:
        clauses.extend(
            _generate_document_table_clauses(category, detected_type, analysis, wb)
        )
    elif category == "json":
        mem_items = wb.get("memory_items") or []
        mem_total = int(wb.get("memory_items_total") or len(mem_items))
        src_fmt = str(
            wb_meta.get("source_format")
            or wb.get("sub_type")
            or (mem_items[0].get("source_format") if mem_items and isinstance(mem_items[0], dict) else "")
            or ""
        )
        if mem_total > 0 or src_fmt in {"chatgpt_mapping", "messages_array", "jsonl", "generic_array"}:
            total_turns = sum(int(it.get("turn_count") or 0) for it in mem_items if isinstance(it, dict))
            total_user_chars = sum(int(it.get("user_char_count") or 0) for it in mem_items if isinstance(it, dict))
            roles: list[str] = []
            user_turns = 0
            for it in mem_items[:50]:
                if not isinstance(it, dict):
                    continue
                prev = it.get("preview") if isinstance(it.get("preview"), dict) else {}
                for msg in prev.get("messages") or prev.get("turns") or []:
                    if isinstance(msg, dict) and msg.get("role"):
                        r = str(msg["role"]).lower()
                        roles.append(r)
                        if r in {"user", "human"}:
                            user_turns += 1
            clauses.extend(
                _generate_conversation_clauses(
                    source_format=src_fmt or "generic_array",
                    item_count=max(mem_total, len(mem_items)),
                    turn_count=total_turns,
                    user_char_count=total_user_chars,
                    roles=roles,
                    user_turn_count=user_turns,
                )
            )

    return clauses


def generate_memory_item_clauses(
    memory_item: dict[str, Any],
    parent_file_record: dict[str, Any] | None = None,
    rule_overrides: list[dict[str, Any]] | None = None,
    induced_topic_schema: dict[str, Any] | None = None,
    induced_task_schema: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Generate deterministic universal + conversation clauses for a memory_item."""
    parent = parent_file_record if isinstance(parent_file_record, dict) else {}
    extracted_text = str(memory_item.get("extracted_text") or "")
    source_format = str(memory_item.get("source_format") or "generic_array")
    turn_count = int(memory_item.get("turn_count") or 0)
    user_char_count = int(memory_item.get("user_char_count") or len(extracted_text.strip()))

    preview = memory_item.get("preview")
    if preview is None and isinstance(memory_item.get("preview_json"), str):
        try:
            preview = json.loads(memory_item["preview_json"])
        except (TypeError, ValueError):
            preview = {}
    if not isinstance(preview, dict):
        preview = {}

    messages = preview.get("messages") or preview.get("turns") or []
    roles: list[str] = []
    user_turn_count = 0
    if isinstance(messages, list):
        for msg in messages:
            if isinstance(msg, dict) and msg.get("role"):
                r = str(msg["role"]).lower()
                roles.append(r)
                if r in {"user", "human"}:
                    user_turn_count += 1
    if not roles and user_char_count > 0:
        roles = ["user"]
        user_turn_count = max(1, turn_count)

    clauses: list[dict[str, Any]] = [
        _clause(
            clause_key="source.file_type",
            clause_group="universal",
            value={
                "detected_type": "json",
                "category": "json",
                "mime_type": "application/json",
                "extension": "json",
                "parent_detected_type": parent.get("detected_type", "json"),
            },
            certainty="certain",
            rule_id="source:file_type",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "parent_file_id": memory_item.get("parent_file_id") or parent.get("id"),
                "source_format": source_format,
                "item_index": memory_item.get("item_index"),
            },
        ),
        _clause(
            clause_key="source.reverse_status",
            clause_group="universal",
            value={
                "applied": True,
                "status": "container_identified",
                "steps": [f"json_memory_split:{source_format}"],
                "extension": "json",
                "mime_type": "application/json",
            },
            certainty="certain",
            rule_id="source:reverse_status",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "source_format": source_format,
                "content_sha256": memory_item.get("content_sha256"),
            },
        ),
        _clause(
            clause_key="content.readability",
            clause_group="universal",
            value={
                "readable": bool(extracted_text.strip()),
                "status": "readable" if extracted_text.strip() else "empty_conversation",
                "text_length": len(extracted_text.strip()),
                "text_source": "memory_item.extracted_text",
                "quality_flags": [],
            },
            certainty="certain" if extracted_text.strip() else "uncertain",
            rule_id="content:readability",
            rule_version=CLAUSE_ENGINE_VERSION,
            evidence={
                "turn_count": turn_count,
                "user_char_count": user_char_count,
            },
        ),
    ]

    topic_res = _classify_axis(
        "topic",
        extracted_text,
        is_unreadable=False,
        is_visual_only=False,
        text_source="memory_item.extracted_text",
        rule_overrides=rule_overrides,
        induced_schema=induced_topic_schema,
    )
    clauses.append(
        _clause(
            clause_key="topic.classification",
            clause_group="universal",
            **topic_res,
        )
    )

    task_res = _classify_axis(
        "task",
        extracted_text,
        is_unreadable=False,
        is_visual_only=False,
        text_source="memory_item.extracted_text",
        rule_overrides=rule_overrides,
        induced_schema=induced_task_schema,
    )
    clauses.append(
        _clause(
            clause_key="task.classification",
            clause_group="universal",
            **task_res,
        )
    )

    clauses.extend(
        _generate_conversation_clauses(
            source_format=source_format,
            item_count=1,
            turn_count=turn_count,
            user_char_count=user_char_count,
            roles=roles,
            user_turn_count=user_turn_count,
            external_id=memory_item.get("external_id"),
            title=memory_item.get("title"),
        )
    )

    return clauses


# ---------------------------------------------------------------------------
# Bundle Formatter & Override Matcher
# ---------------------------------------------------------------------------

def _parse_json_if_str(raw: Any) -> Any:
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return raw
    return raw


def _normalize_stored_clause(
    clause: dict[str, Any],
    target_type: str,
    target_id: str,
) -> dict[str, Any]:
    out = dict(clause)
    out.setdefault("target_type", target_type)
    out.setdefault("target_id", target_id)

    if "value" not in out and "value_json" in out:
        out["value"] = _parse_json_if_str(out.pop("value_json"))
    else:
        out.pop("value_json", None)

    if "evidence" not in out and "evidence_json" in out:
        parsed_ev = _parse_json_if_str(out.pop("evidence_json"))
        out["evidence"] = parsed_ev if isinstance(parsed_ev, dict) else {"raw": parsed_ev}
    else:
        out.pop("evidence_json", None)
        if not isinstance(out.get("evidence"), dict):
            out["evidence"] = {}

    out["clause_group"] = (
        out.get("clause_group")
        if out.get("clause_group") in VALID_CLAUSE_GROUPS
        else "universal"
    )
    out["certainty"] = (
        out.get("certainty")
        if out.get("certainty") in VALID_CERTAINTIES
        else "uncertain"
    )
    out["rule_id"] = str(out.get("rule_id") or out.get("clause_key") or "unknown")
    out["rule_version"] = str(out.get("rule_version") or CLAUSE_ENGINE_VERSION)

    active_review = out.get("active_review")
    if isinstance(active_review, dict) and "final_value" not in active_review and "final_value_json" in active_review:
        active_review = dict(active_review)
        active_review["final_value"] = _parse_json_if_str(active_review.get("final_value_json"))
        out["active_review"] = active_review

    if "effective_status" not in out or "effective_value" not in out:
        if isinstance(active_review, dict) and active_review.get("decision"):
            decision = active_review["decision"]
            out.setdefault("effective_status", decision)
            if decision == "overridden":
                out.setdefault("effective_value", active_review.get("final_value"))
            elif decision == "unclassifiable":
                out.setdefault("effective_value", None)
            else:
                fv = active_review.get("final_value")
                out.setdefault("effective_value", fv if fv is not None else out.get("value"))
        else:
            out.setdefault("effective_status", out["certainty"])
            out.setdefault("effective_value", out.get("value"))

    return out


def _extract_code_and_label(val: Any) -> tuple[str | None, str | None]:
    if val is None:
        return None, None
    if isinstance(val, str):
        cleaned = val.strip()
        return (cleaned, cleaned) if cleaned else (None, None)
    if isinstance(val, dict):
        code = val.get("primary") or val.get("code")
        if code:
            code_str = str(code).strip()
            label = val.get("primary_label_zh") or val.get("label_zh") or val.get("label") or code_str
            return code_str, str(label)
    if isinstance(val, list) and val:
        return _extract_code_and_label(val[0])
    return None, None


def summarize_classification_clauses(
    normalized_clauses: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Build explicit per-axis (topic & task) classification status for file detail display."""
    by_key = {c["clause_key"]: c for c in normalized_clauses if isinstance(c, dict) and c.get("clause_key")}
    summary: dict[str, dict[str, Any]] = {}

    for axis, key in (("topic", "topic.classification"), ("task", "task.classification")):
        clause = by_key.get(key)
        if not clause:
            summary[axis] = {
                "axis": axis,
                "classified": False,
                "status": "pending",
                "schema_code": None,
                "schema_label": None,
                "schema_version": None,
                "schema_source": None,
                "decision_source": "pending",
                "certainty": "uncertain",
                "candidates": [],
                "matched_terms": [],
                "reviewer_note": None,
            }
            continue

        val = clause.get("value") if isinstance(clause.get("value"), dict) else {}
        ev = clause.get("evidence") if isinstance(clause.get("evidence"), dict) else {}
        certainty = str(clause.get("certainty") or "uncertain")
        active_review = clause.get("active_review") if isinstance(clause.get("active_review"), dict) else None
        candidates = list(val.get("candidates") or []) if isinstance(val.get("candidates"), list) else []
        matched_terms = [
            str(m["term"]) if isinstance(m, dict) and m.get("term") else str(m)
            for m in (ev.get("matched_terms") or [])
            if m
        ]
        # Deduplicate matched terms preserving order
        seen_t: set[str] = set()
        dedup_terms: list[str] = []
        for t in matched_terms:
            if t not in seen_t:
                seen_t.add(t)
                dedup_terms.append(t)

        schema_version = val.get("schema_version") or clause.get("rule_version")
        schema_source = val.get("schema_source") or "induced_3pass"

        if active_review and active_review.get("decision"):
            decision = str(active_review["decision"])
            if decision == "unclassifiable":
                summary[axis] = {
                    "axis": axis,
                    "classified": False,
                    "status": "unclassifiable",
                    "schema_code": None,
                    "schema_label": None,
                    "schema_version": schema_version,
                    "schema_source": schema_source,
                    "decision_source": "human_unclassifiable",
                    "certainty": certainty,
                    "candidates": candidates,
                    "matched_terms": dedup_terms,
                    "reviewer_note": active_review.get("reviewer_note"),
                }
                continue
            if decision == "overridden":
                code, label = _extract_code_and_label(active_review.get("final_value"))
                if not code:
                    code, label = _extract_code_and_label(clause.get("effective_value"))
                summary[axis] = {
                    "axis": axis,
                    "classified": bool(code),
                    "status": "classified" if code else "pending_review",
                    "schema_code": code,
                    "schema_label": label,
                    "schema_version": schema_version,
                    "schema_source": schema_source,
                    "decision_source": "human_overridden",
                    "certainty": certainty,
                    "candidates": candidates,
                    "matched_terms": dedup_terms,
                    "reviewer_note": active_review.get("reviewer_note"),
                }
                continue
            # approved
            code, label = _extract_code_and_label(active_review.get("final_value"))
            if not code:
                code, label = _extract_code_and_label(clause.get("effective_value"))
            if not code:
                code, label = _extract_code_and_label(val)
            summary[axis] = {
                "axis": axis,
                "classified": bool(code),
                "status": "classified" if code else "pending_review",
                "schema_code": code,
                "schema_label": label,
                "schema_version": schema_version,
                "schema_source": schema_source,
                "decision_source": "human_approved",
                "certainty": certainty,
                "candidates": candidates,
                "matched_terms": dedup_terms,
                "reviewer_note": active_review.get("reviewer_note"),
            }
            continue

        code, label = _extract_code_and_label(val)
        if certainty == "certain" and code:
            status = "classified"
            classified = True
            decision_source = "machine_induced"
        elif ev.get("reason") == "awaiting_3pass_schema_induction" or schema_source == "pending_induction":
            status = "pending_induction"
            classified = False
            decision_source = "pending"
        elif certainty == "unsupported":
            status = "unsupported"
            classified = False
            decision_source = "pending"
        elif certainty == "conflicting":
            status = "conflicting"
            classified = False
            decision_source = "pending"
        else:
            status = "pending_review"
            classified = False
            decision_source = "pending"

        summary[axis] = {
            "axis": axis,
            "classified": classified,
            "status": status,
            "schema_code": code if classified else None,
            "schema_label": label if classified else None,
            "schema_version": schema_version,
            "schema_source": schema_source,
            "decision_source": decision_source,
            "certainty": certainty,
            "candidates": candidates,
            "matched_terms": dedup_terms,
            "reviewer_note": None,
        }

    return summary


def format_clause_bundle(
    target_type: str,
    target_id: str,
    stored_clauses: list[dict[str, Any]],
) -> dict[str, Any]:
    """Format stored clauses into a Draft 2020-12 validated Clause Bundle."""
    normalized = [
        _normalize_stored_clause(c, target_type, target_id)
        for c in (stored_clauses or [])
    ]
    universal = [c for c in normalized if c["clause_group"] == "universal"]
    type_specific = [c for c in normalized if c["clause_group"] == "type_specific"]

    counts = Counter(c["certainty"] for c in normalized)
    by_certainty = {state: int(counts.get(state, 0)) for state in VALID_CERTAINTIES}

    reviewed = 0
    pending_review = 0
    for c in normalized:
        ar = c.get("active_review")
        has_review = isinstance(ar, dict) and bool(ar.get("decision"))
        if has_review:
            reviewed += 1
        elif c["certainty"] in {"uncertain", "conflicting", "unsupported"}:
            pending_review += 1

    bundle: dict[str, Any] = {
        "$schema": DRAFT_2020_12_URI,
        "target_type": target_type,
        "target_id": str(target_id),
        "schema_version": CLAUSE_SCHEMA_VERSION,
        "needs_review": pending_review > 0,
        "summary": {
            "total": len(normalized),
            "reviewed": reviewed,
            "pending_review": pending_review,
            "by_certainty": by_certainty,
        },
        "classification_summary": summarize_classification_clauses(normalized),
        "universal": universal,
        "type_specific": type_specific,
        "clauses": normalized,
    }
    if _BUNDLE_VALIDATOR is not None:
        _BUNDLE_VALIDATOR.validate(bundle)
    return bundle


def target_affected_by_override(
    override: dict[str, Any],
    extracted_text: str | None,
    clauses: list[dict[str, Any]],
) -> bool:
    """Return True if a rule_override could match or previously contributed to a target."""
    if not isinstance(override, dict):
        return False
    axis = str(override.get("axis") or "").strip()
    term = str(override.get("term") or "").strip()
    if axis not in VALID_OVERRIDE_AXES or not term:
        return False

    override_id = override.get("id")
    clause_key = (
        "topic.classification"
        if axis == "topic"
        else "task.classification"
        if axis == "task"
        else "image.subtype"
    )

    # Check if any existing clause already recorded this override (e.g. when disabling)
    target_clause = None
    for c in clauses or ():
        if not isinstance(c, dict) or c.get("clause_key") != clause_key:
            continue
        target_clause = c
        ev = c.get("evidence")
        if isinstance(ev, str):
            ev = _parse_json_if_str(ev)
        if isinstance(ev, dict):
            for matched in ev.get("matched_overrides") or ():
                if isinstance(matched, dict):
                    if override_id is not None and matched.get("id") == override_id:
                        return True
                    if matched.get("term") == term and matched.get("code") == override.get("code"):
                        return True

    pat = term_pattern(term)
    if axis in {"topic", "task"}:
        if extracted_text and pat.search(normalize(extracted_text[:TEXT_LIMIT])):
            return True
        return False

    # axis == "subtype": only affects targets with an image.subtype clause
    if target_clause is None:
        return False
    if extracted_text and pat.search(normalize(extracted_text[:TEXT_LIMIT])):
        return True
    try:
        blob = json.dumps(
            {"value": target_clause.get("value"), "evidence": target_clause.get("evidence")},
            ensure_ascii=False,
        )
        if pat.search(normalize(blob)):
            return True
    except (TypeError, ValueError):
        pass
    return False
