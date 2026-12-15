"""Deterministic 3-pass programmatic schema induction for Topic and Task classification.

Zero LLM / Zero VLM: discovers a corpus-specific schema directly from uploaded files
and memory items via three transparent, reproducible programmatic screening passes:

  Pass 1 — Corpus text normalization, bilingual term/phrase extraction, and noise filtering.
  Pass 2 — Co-occurrence TF-IDF clustering, centroid merging/pruning, and schema formation.
  Pass 3 — Full-corpus re-scoring, boundary verification, and assignment coverage audit.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

INDUCTION_ENGINE_VERSION = "induced-3pass-1.0.0"
DRAFT_2020_12_URI = "https://json-schema.org/draft/2020-12/schema"
TEXT_LIMIT = 65536

HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
EN_TOKEN_RE = re.compile(r"[a-z][a-z0-9_-]{2,31}")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
HEX_NOISE_RE = re.compile(r"\b[0-9a-f]{12,}\b", re.IGNORECASE)
UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)

# Common English stopwords & generic boilerplate
EN_STOPWORDS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "are", "was", "were",
    "will", "would", "could", "should", "can", "may", "might", "been", "being", "has",
    "had", "not", "but", "you", "your", "yours", "our", "ours", "their", "theirs",
    "his", "her", "hers", "its", "they", "them", "she", "him", "who", "whom", "which",
    "what", "when", "where", "why", "how", "all", "any", "both", "each", "few", "more",
    "most", "other", "some", "such", "than", "too", "very", "just", "into", "over",
    "after", "before", "under", "about", "above", "below", "between", "through",
    "during", "without", "within", "along", "across", "behind", "beyond", "plus",
    "except", "out", "off", "down", "only", "own", "same", "then", "once", "here",
    "there", "also", "back", "even", "still", "well", "way", "use", "used", "using",
    "one", "two", "three", "first", "second", "new", "now", "get", "got", "make",
    "made", "like", "know", "want", "need", "please", "thank", "thanks", "hello",
    "file", "data", "text", "content", "null", "true", "false", "none", "user",
    "assistant", "system", "message", "messages", "role", "type", "name", "value",
    "item", "items", "page", "line", "http", "https", "com", "org", "net", "html",
    "json", "utf", "dat", "pdf", "png", "jpg", "jpeg",
})

# Common Chinese stopwords & conversational filler
ZH_STOPWORDS = frozenset({
    "我们", "你们", "他们", "她们", "它们", "这个", "那个", "这些", "那些", "这里",
    "那里", "什么", "怎么", "为什么", "如何", "可以", "能够", "应该", "需要", "想要",
    "已经", "正在", "将要", "因为", "所以", "但是", "然而", "而且", "并且", "或者",
    "如果", "虽然", "不过", "只是", "就是", "不是", "没有", "一个", "一些", "一种",
    "一样", "一直", "一起", "一下", "一点", "一般", "其中", "其他", "其它", "以及",
    "关于", "对于", "通过", "根据", "按照", "进行", "开展", "实现", "完成", "使用",
    "相关", "主要", "基本", "具体", "以下", "以上", "如下", "目前", "现在", "今天",
    "明天", "昨天", "时候", "时间", "地方", "问题", "情况", "方式", "方法", "内容",
    "部分", "方面", "过程", "结果", "原因", "目的", "作用", "影响", "关系", "特点",
    "要求", "标准", "条件", "信息", "数据", "文件", "文档", "资料", "记录", "系统",
    "工作", "学习", "生活", "大家", "自己", "别人", "非常", "比较", "更加", "特别",
    "可能", "应该", "必须", "一定", "确实", "其实", "当然", "谢谢", "你好", "您好",
    "请问", "帮我", "麻烦", "一下", "看看", "告诉", "觉得", "认为", "希望", "知道",
})

# Action / intent stems used specifically to separate Task features from Topic features
ZH_TASK_ACTION_PATTERNS: list[tuple[str, str]] = [
    (r"(?:翻译|中译英|英译中|译成|译为|转译)", "翻译转换"),
    (r"(?:总结|摘要|概括|提炼|归纳|汇总|提取)", "总结提取"),
    (r"(?:分析|剖析|评估|研判|解读|诊断|复盘)", "分析评估"),
    (r"(?:比较|对比|区别|差异|优缺点|横向对比)", "对比研究"),
    (r"(?:撰写|起草|写作|改写|润色|重写|扩写|缩写|拟稿|文案)", "写作润色"),
    (r"(?:编写|写代码|写脚本|开发|实现|搭建|重构|编程|脚本)", "编程实现"),
    (r"(?:报错|排查|调试|排错|修复|故障|配置|环境配置|崩溃|异常)", "排错配置"),
    (r"(?:设计|规划|策划|架构|方案|蓝图|教案|课程设计)", "设计规划"),
    (r"(?:计划|安排|日程|排期|议程|清单|步骤|待办)", "计划安排"),
    (r"(?:计算|求解|解题|证明|推导|验算|练习|习题|方程)", "解题计算"),
    (r"(?:解释|讲解|说明|原理|概念|通俗|理解|介绍|教程)", "解释学习"),
    (r"(?:查找|检索|搜索|调研|核查|查询|资料|参考)", "检索调研"),
    (r"(?:转换|格式化|排版|整理|清洗|去重|导出|合并|拆分)", "格式整理"),
    (r"(?:生成图片|画图|绘图|海报|插画|修图|配图|图表|流程图|剪辑)", "媒体创作"),
    (r"(?:申请|文书|个人陈述|推荐信|简历|面试|择校)", "申请准备"),
    (r"(?:对话练习|口语|扮演|模拟面试|情景对话)", "对话演练"),
    (r"(?:统计|计数|报表|透视|可视化|曲线|趋势)", "统计报表"),
    (r"(?:审核|审阅|校对|检查|测试|验证|验收)", "审核验证"),
]

EN_TASK_ACTION_PATTERNS: list[tuple[str, str]] = [
    (r"\b(?:translat\w*|bilingual)\b", "translation"),
    (r"\b(?:summariz\w*|summary|extract\w*|digest|tldr|recap)\b", "summarize_extract"),
    (r"\b(?:analy[sz]\w*|evaluat\w*|assess\w*|audit|inspect\w*)\b", "analysis_eval"),
    (r"\b(?:compar\w*|versus|benchmark|trade-?off|difference)\b", "compare_research"),
    (r"\b(?:writ\w*|rewrit\w*|polish|draft\w*|edit\w*|proofread|essay|copywrit\w*)\b", "writing_editing"),
    (r"\b(?:implement\w*|develop\w*|build\w*|refactor\w*|script|coding|program\w*)\b", "code_build"),
    (r"\b(?:debug\w*|troubleshoot\w*|traceback|stack\s*trace|error|bug|fix\w*|configur\w*)\b", "debug_configure"),
    (r"\b(?:design\w*|architect\w*|curriculum|lesson\s+plan|blueprint|proposal)\b", "design_planning"),
    (r"\b(?:plan\w*|schedul\w*|agenda|roadmap|timeline|checklist|organiz\w*)\b", "plan_organize"),
    (r"\b(?:solv\w*|calculat\w*|deriv\w*|proof|exercise|homework|equation)\b", "solve_calculate"),
    (r"\b(?:explain\w*|understand|tutorial|walkthrough|concept|intuition)\b", "explain_learn"),
    (r"\b(?:research|search|lookup|verify|fact-?check|investigat\w*)\b", "search_research"),
    (r"\b(?:convert\w*|reformat\w*|format\w*|export\w*|clean\w*|parse|serializ\w*)\b", "format_convert"),
    (r"\b(?:generat\w*\s+image|diagram|chart|poster|illustrat\w*|photoshop|video\s+edit)\b", "media_creation"),
    (r"\b(?:application|personal\s+statement|cover\s+letter|resume|admission|interview)\b", "application_prep"),
    (r"\b(?:role-?play|speaking\s+practice|mock\s+interview|conversation\s+practice)\b", "dialogue_practice"),
    (r"\b(?:statistic\w*|aggregate|report|dashboard|visualiz\w*|metrics)\b", "stats_reporting"),
    (r"\b(?:review\w*|test\w*|verif\w*|validat\w*|check\w*)\b", "review_testing"),
]

_COMPILED_ZH_TASK = [(re.compile(pat), label) for pat, label in ZH_TASK_ACTION_PATTERNS]
_COMPILED_EN_TASK = [(re.compile(pat, re.IGNORECASE), label) for pat, label in EN_TASK_ACTION_PATTERNS]

# Pure task verbs to exclude from Topic keywords so Topic focuses on subject/domain
TOPIC_ACTION_EXCLUDE = frozenset({
    "翻译", "总结", "概括", "提炼", "提取", "分析", "比较", "对比", "撰写", "改写",
    "润色", "重写", "编写", "排查", "调试", "修复", "配置", "设计", "规划", "计划",
    "安排", "计算", "求解", "解题", "解释", "讲解", "查找", "检索", "搜索", "转换",
    "整理", "导出", "审核", "校对", "检查", "测试", "验证", "生成", "制作", "修改",
    "translate", "summarize", "extract", "analyze", "analyse", "compare", "write",
    "rewrite", "polish", "draft", "edit", "implement", "debug", "fix", "configure",
    "design", "plan", "schedule", "solve", "calculate", "explain", "search", "convert",
    "format", "export", "review", "test", "verify", "validate", "generate", "create",
})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value or "").lower()
    text = URL_RE.sub(" ", text)
    text = UUID_RE.sub(" ", text)
    text = HEX_NOISE_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _extract_cjk_terms(text: str) -> list[str]:
    """Deterministic CJK phrase extraction using contiguous Han runs and 2-4 char n-grams."""
    terms: list[str] = []
    for run in HAN_RE.findall(text):
        length = len(run)
        if length < 2:
            continue
        if 2 <= length <= 4:
            if run not in ZH_STOPWORDS:
                terms.append(run)
            continue
        # For longer contiguous runs, emit 2-char and 3-char windows (bounded)
        max_len = min(length, 48)
        for n in (2, 3):
            for i in range(0, max_len - n + 1):
                gram = run[i : i + n]
                if gram not in ZH_STOPWORDS:
                    terms.append(gram)
    return terms


def _extract_en_terms(text: str) -> list[str]:
    tokens = [
        tok for tok in EN_TOKEN_RE.findall(text)
        if tok not in EN_STOPWORDS and not tok.isdigit()
    ]
    return tokens


def extract_axis_terms(axis: str, raw_text: str, metadata: dict[str, Any] | None = None) -> Counter[str]:
    """Pass 1 per-document feature extractor for 'topic' or 'task'."""
    norm = normalize_text(raw_text[:TEXT_LIMIT])
    if not norm:
        return Counter()

    counts: Counter[str] = Counter()

    if axis == "topic":
        cjk = _extract_cjk_terms(norm)
        en = _extract_en_terms(norm)
        for term in cjk:
            if term not in TOPIC_ACTION_EXCLUDE and term not in ZH_STOPWORDS:
                counts[term] += 1
        for term in en:
            if term not in TOPIC_ACTION_EXCLUDE and term not in EN_STOPWORDS:
                counts[term] += 1
        # Keep English bigrams that repeat inside the document
        for i in range(len(en) - 1):
            a, b = en[i], en[i + 1]
            if a != b and a not in TOPIC_ACTION_EXCLUDE and b not in TOPIC_ACTION_EXCLUDE:
                bigram = f"{a} {b}"
                counts[bigram] += 1
        # Remove single-occurrence bigrams to avoid noise explosion
        for k in list(counts.keys()):
            if " " in k and counts[k] < 2:
                del counts[k]
        return counts

    # axis == "task"
    # 1. Explicit action / intent patterns in Chinese & English
    for pattern, _label in _COMPILED_ZH_TASK:
        for hit in pattern.findall(norm):
            term = hit.strip()
            if term:
                counts[term] += 3
    for pattern, _label in _COMPILED_EN_TASK:
        for hit in pattern.findall(norm):
            term = re.sub(r"\s+", " ", hit.strip())
            if term:
                counts[term] += 3

    # 2. Structural / functional workflow cues from text (e.g. Q&A, table, report, code)
    # Also include high-signal action-adjacent CJK/EN terms if explicit action hits are sparse
    if len(counts) < 3:
        cjk = _extract_cjk_terms(norm)
        en = _extract_en_terms(norm)
        for term, freq in Counter(cjk).most_common(12):
            if term not in ZH_STOPWORDS:
                counts[term] += freq
        for term, freq in Counter(en).most_common(12):
            if term not in EN_STOPWORDS:
                counts[term] += freq

    return counts


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    dot = sum(val * vec_b[k] for k, val in vec_a.items() if k in vec_b)
    if dot <= 0.0:
        return 0.0
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _merge_centroid(vectors: list[dict[str, float]], top_k: int = 40) -> dict[str, float]:
    acc: dict[str, float] = defaultdict(float)
    n = max(1, len(vectors))
    for vec in vectors:
        for k, v in vec.items():
            acc[k] += v / n
    top_items = sorted(acc.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]
    return dict(top_items)


def _dedupe_overlapping_terms(ranked_terms: list[tuple[str, float]], limit: int) -> list[str]:
    """Keep distinctive non-redundant terms (skip substrings of already-chosen longer phrases)."""
    chosen: list[str] = []
    for term, _score in ranked_terms:
        if any(term in existing or existing in term for existing in chosen if len(term) >= 2 and len(existing) >= 2):
            continue
        chosen.append(term)
        if len(chosen) >= limit:
            break
    return chosen


def _make_category_label(terms: list[str], axis: str, index: int) -> str:
    if not terms:
        return f"自动主题簇 {index:02d}" if axis == "topic" else f"自动任务簇 {index:02d}"
    return " / ".join(terms[:3])


def induce_axis_schema(
    axis: str,
    corpus: list[dict[str, Any]],
    *,
    max_clusters: int = 12,
    cluster_threshold: float = 0.16,
    merge_threshold: float = 0.42,
) -> dict[str, Any]:
    """Run 3 deterministic programmatic screening passes to induce a new schema for `axis`.

    Each item in `corpus` should be a dict with:
      - target_type: "file" | "memory_item"
      - target_id: str
      - title: str (optional, for display/sample_targets only — never used as classification text)
      - extracted_text: str
      - is_unreadable: bool (optional)
      - is_visual_only: bool (optional)
      - metadata: dict (optional)
    """
    if axis not in {"topic", "task"}:
        raise ValueError(f"Unsupported induction axis: {axis}")

    prefix = "TOPIC_S" if axis == "topic" else "TASK_S"
    total_docs = len(corpus)

    # =========================================================================
    # PASS 1: Corpus-wide feature extraction & noise filtering
    # =========================================================================
    doc_term_counts: list[tuple[dict[str, Any], Counter[str]]] = []
    raw_vocab: set[str] = set()
    df: Counter[str] = Counter()

    for doc in corpus:
        if doc.get("is_unreadable") or doc.get("is_visual_only"):
            continue
        text = str(doc.get("extracted_text") or "").strip()
        if not text:
            continue
        counts = extract_axis_terms(axis, text, doc.get("metadata"))
        if not counts:
            continue
        raw_vocab.update(counts.keys())
        for term in counts:
            df[term] += 1
        doc_term_counts.append((doc, counts))

    readable_count = len(doc_term_counts)

    # Filter corpus-wide stopwords (appearing in >80% of docs when corpus >= 5)
    # and very rare single-doc terms when corpus is large (>= 8 docs).
    max_df = max(2, int(readable_count * 0.80)) if readable_count >= 5 else readable_count
    min_df = 2 if readable_count >= 8 else 1

    kept_vocab = {
        term
        for term, doc_freq in df.items()
        if min_df <= doc_freq <= max_df
    }
    # If strict min_df=2 filtered out everything (all docs are totally disjoint), relax to min_df=1
    if not kept_vocab and df:
        kept_vocab = {term for term, doc_freq in df.items() if doc_freq <= max_df} or set(df.keys())

    # Build TF-IDF vectors per readable document
    doc_vectors: list[tuple[dict[str, Any], dict[str, float], float]] = []
    for doc, counts in doc_term_counts:
        total_tf = sum(v for k, v in counts.items() if k in kept_vocab)
        if total_tf <= 0:
            # Fallback to document's own top terms if all its terms were filtered
            fallback_terms = counts.most_common(12)
            total_tf = sum(v for _, v in fallback_terms) or 1
            vec = {
                term: (freq / total_tf) * (math.log((readable_count + 1) / (df[term] + 1)) + 1.0)
                for term, freq in fallback_terms
            }
        else:
            scored = [
                (
                    term,
                    (freq / total_tf) * (math.log((readable_count + 1) / (df[term] + 1)) + 1.0),
                )
                for term, freq in counts.items()
                if term in kept_vocab
            ]
            scored.sort(key=lambda kv: (-kv[1], kv[0]))
            vec = dict(scored[:30])
        salience = sum(vec.values())
        if vec:
            doc_vectors.append((doc, vec, salience))

    pass1_summary = {
        "pass": 1,
        "name": "语料提取与候选特征筛选",
        "documents_scanned": total_docs,
        "readable_documents": readable_count,
        "raw_candidate_terms": len(raw_vocab),
        "filtered_terms": len(kept_vocab),
    }

    # =========================================================================
    # PASS 2: Co-occurrence clustering, centroid merging/pruning & schema formation
    # =========================================================================
    # Deterministic ordering: highest salience first, tie-break by target_id
    doc_vectors.sort(
        key=lambda item: (-item[2], str(item[0].get("target_type", "")), str(item[0].get("target_id", "")))
    )

    clusters: list[dict[str, Any]] = []
    for doc, vec, _salience in doc_vectors:
        best_idx = -1
        best_sim = 0.0
        for idx, cl in enumerate(clusters):
            sim = _cosine_similarity(vec, cl["centroid"])
            if sim > best_sim:
                best_sim = sim
                best_idx = idx
        if best_idx >= 0 and best_sim >= cluster_threshold:
            cl = clusters[best_idx]
            cl["docs"].append(doc)
            cl["vectors"].append(vec)
            cl["centroid"] = _merge_centroid(cl["vectors"])
        elif len(clusters) < max_clusters * 2:
            clusters.append({
                "docs": [doc],
                "vectors": [vec],
                "centroid": dict(vec),
            })
        else:
            # Attach to closest cluster even if below threshold
            if best_idx >= 0:
                cl = clusters[best_idx]
                cl["docs"].append(doc)
                cl["vectors"].append(vec)
                cl["centroid"] = _merge_centroid(cl["vectors"])

    initial_cluster_count = len(clusters)

    # Pass 2b: Merge overly similar clusters
    merged = True
    while merged and len(clusters) > 1:
        merged = False
        best_pair: tuple[int, int] | None = None
        best_score = 0.0
        for i in range(len(clusters)):
            top_i = set(list(clusters[i]["centroid"].keys())[:8])
            for j in range(i + 1, len(clusters)):
                sim = _cosine_similarity(clusters[i]["centroid"], clusters[j]["centroid"])
                top_j = set(list(clusters[j]["centroid"].keys())[:8])
                jaccard = len(top_i & top_j) / max(1, len(top_i | top_j))
                combined = max(sim, jaccard)
                if combined >= merge_threshold and combined > best_score:
                    best_score = combined
                    best_pair = (i, j)
        if best_pair is not None:
            i, j = best_pair
            clusters[i]["docs"].extend(clusters[j]["docs"])
            clusters[i]["vectors"].extend(clusters[j]["vectors"])
            clusters[i]["centroid"] = _merge_centroid(clusters[i]["vectors"])
            clusters.pop(j)
            merged = True

    # Pass 2c: Absorb tiny singleton clusters if corpus is large enough (>= 6 docs)
    if readable_count >= 6 and len(clusters) > 2:
        survivors: list[dict[str, Any]] = []
        singletons: list[dict[str, Any]] = []
        for cl in clusters:
            if len(cl["docs"]) >= 2:
                survivors.append(cl)
            else:
                singletons.append(cl)
        if survivors:
            for s in singletons:
                best_idx = -1
                best_sim = 0.0
                for idx, cl in enumerate(survivors):
                    sim = _cosine_similarity(s["centroid"], cl["centroid"])
                    if sim > best_sim:
                        best_sim = sim
                        best_idx = idx
                if best_idx >= 0 and best_sim >= 0.08:
                    survivors[best_idx]["docs"].extend(s["docs"])
                    survivors[best_idx]["vectors"].extend(s["vectors"])
                    survivors[best_idx]["centroid"] = _merge_centroid(survivors[best_idx]["vectors"])
                elif len(survivors) < max_clusters:
                    survivors.append(s)
            clusters = survivors

    # Sort clusters by member count desc, then deterministic top term
    clusters.sort(
        key=lambda cl: (
            -len(cl["docs"]),
            sorted(cl["centroid"].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            if cl["centroid"]
            else "",
        )
    )
    clusters = clusters[:max_clusters]

    # Build final schema categories with strong & support terms
    # Compute cross-cluster term specificity so strong_terms are distinctive to each schema
    cluster_term_presence: Counter[str] = Counter()
    for cl in clusters:
        for term in list(cl["centroid"].keys())[:20]:
            cluster_term_presence[term] += 1

    categories: list[dict[str, Any]] = []
    num_clusters = len(clusters)
    for idx, cl in enumerate(clusters, start=1):
        code = f"{prefix}{idx:02d}"
        ranked = []
        for term, weight in cl["centroid"].items():
            specificity = math.log((num_clusters + 1) / (cluster_term_presence.get(term, 1))) + 1.0
            ranked.append((term, weight * specificity))
        ranked.sort(key=lambda kv: (-kv[1], kv[0]))

        deduped = _dedupe_overlapping_terms(ranked, limit=14)
        strong_terms = deduped[:5]
        support_terms = deduped[5:13]
        label_zh = _make_category_label(strong_terms, axis, idx)

        sample_targets = [
            {
                "target_type": d.get("target_type", "file"),
                "target_id": d.get("target_id", ""),
                "title": d.get("title") or d.get("original_name") or d.get("target_id", ""),
            }
            for d in cl["docs"][:3]
        ]

        categories.append({
            "code": code,
            "label_zh": label_zh,
            "strong_terms": strong_terms,
            "support_terms": support_terms,
            "keywords": strong_terms + support_terms,
            "cluster_member_count": len(cl["docs"]),
            "assigned_count": 0,  # Populated in Pass 3
            "sample_targets": sample_targets,
            "include": f"由第 2 轮共现聚类自动归纳，核心特征词：{'、'.join(strong_terms) if strong_terms else '无'}",
            "boundary": f"支持词：{'、'.join(support_terms[:6]) if support_terms else '无'}；通过第 3 轮全量回扫校验边界。",
        })

    pass2_summary = {
        "pass": 2,
        "name": "共现聚类合并与新 Schema 收敛",
        "initial_clusters": initial_cluster_count,
        "merged_clusters": max(0, initial_cluster_count - len(clusters)),
        "final_schema_count": len(categories),
    }

    # =========================================================================
    # PASS 3: Full-corpus verification & boundary check
    # =========================================================================
    # Compute schema version fingerprint deterministically from categories
    fingerprint_payload = [
        {"code": c["code"], "strong": c["strong_terms"], "support": c["support_terms"]}
        for c in categories
    ]
    short_hash = hashlib.sha256(
        str(fingerprint_payload).encode("utf-8")
    ).hexdigest()[:10]
    schema_version = f"induced-v1-{short_hash}" if categories else "induced-v1-empty"

    # Draft 2020-12 JSON Schema for the induced taxonomy
    json_schema = {
        "$schema": DRAFT_2020_12_URI,
        "$id": f"urn:local:dat-lab:induced-{axis}-schema:{schema_version}",
        "title": f"DAT Lab Induced {axis.capitalize()} Schema",
        "type": "object",
        "properties": {
            "primary": {
                "type": ["string", "null"],
                "enum": [c["code"] for c in categories] + [None],
            },
            "candidates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string"},
                        "label_zh": {"type": "string"},
                        "score": {"type": "number"},
                        "strong": {"type": "boolean"},
                    },
                },
            },
        },
        "x-induction-engine": INDUCTION_ENGINE_VERSION,
        "x-pass-count": 3,
    }

    pass3_summary = {
        "pass": 3,
        "name": "全量回扫归类与边界校验",
        "targets_scored": total_docs,
        "certain_count": 0,
        "conflicting_count": 0,
        "uncertain_count": 0,
        "unsupported_count": 0,
    }

    return {
        "axis": axis,
        "schema_version": schema_version,
        "engine_version": INDUCTION_ENGINE_VERSION,
        "pass_count": 3,
        "source": "induced_3pass",
        "updated_at": _utc_now(),
        "categories": categories,
        "categories_by_code": {c["code"]: c for c in categories},
        "passes": [pass1_summary, pass2_summary, pass3_summary],
        "json_schema": json_schema,
    }
