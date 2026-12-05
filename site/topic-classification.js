import rules from './topic-rules.json';
import taxonomy from './taxonomy.json';

export const TOPIC_CLASSIFIER_VERSION = rules.version;
const TEXT_LIMIT = 65536;
const SKIP_KEYS = new Set(['id', 'filename', 'file_name', 'path', 'url', 'mimetype', 'mime_type', 'role', 'author', 'type']);
const escapePattern = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const normalize = value => value.normalize('NFKC').toLowerCase()
  .replace(/(?<=\p{Script=Han})[\t ]+(?=\p{Script=Han})/gu, '').replace(/\s+/gu, ' ');
const dictionary = Object.entries(rules.topics).map(([code, rule]) => ({
  code,
  suppressedBy: rule.suppress_when_strong_and_weak_only || [],
  terms: [['strong', 4], ['support', 2]].flatMap(([strength, points]) => rule[strength].map(term => {
    const literal = escapePattern(normalize(term));
    const pattern = /[a-z0-9]/i.test(term) ? `(?<![a-z0-9])${literal}(?![a-z0-9])` : literal;
    return { term, strength, points, pattern: new RegExp(pattern, 'u') };
  })),
}));

export function classifyTextTopic(text, { kind = 'sample_text', coverage = 'prefix_only', extractor } = {}) {
  const input = { kind, coverage, ...(extractor ? { extractor } : {}) };
  const base = { classifier_version: TOPIC_CLASSIFIER_VERSION, input, topics: [], tasks: [],
    label_evidence: [], taxonomy_reference: taxonomy.reference };
  if (text == null) return { ...base, status: 'unsupported', reason: 'no_readable_sample' };
  const normalized = normalize(text.slice(0, TEXT_LIMIT));
  const candidates = dictionary.map(({ code, terms, suppressedBy }) => {
    const matches = [];
    for (const rule of terms) {
      const hit = rule.pattern.exec(normalized);
      if (!hit) continue;
      const start = hit.index, end = start + hit[0].length;
      if (matches.some(previous => previous.start <= start && previous.end >= end)) continue;
      matches.push({ code, rule_id: `topic:${code}`, rule_version: TOPIC_CLASSIFIER_VERSION,
        term: rule.term, start, end, strength: rule.strength, points: rule.points });
    }
    return { code, matches, suppressedBy, score: matches.reduce((sum, item) => sum + item.points, 0),
      strong: matches.some(item => item.strength === 'strong') };
  });
  const strong = new Set(candidates.filter(item => item.strong).map(item => item.code));
  const matches = candidates.filter(item => item.score >= 4 &&
    (item.strong || !item.suppressedBy.some(code => strong.has(code))))
    .sort((a, b) => b.score - a.score || Number(b.strong) - Number(a.strong) || a.code.localeCompare(b.code));
  if (!matches.length) return { ...base, status: 'insufficient_evidence', reason: 'below_rule_threshold' };
  if (!matches[0].strong && matches.length > 1 && matches[0].score === matches[1].score) {
    return { ...base, status: 'insufficient_evidence', reason: 'conflicting_weak_matches' };
  }
  const selected = matches.filter((item, index) => index === 0 || item.strong).slice(0, 3);
  return { ...base, status: 'classified', reason: 'topic_rules_matched',
    topics: selected.map(({ code, score }) => ({ code, score })),
    label_evidence: selected.flatMap(item => item.matches.slice(0, 6).map(({ points, ...evidence }) => evidence)) };
}

export function collectTextValues(value) {
  const parts = [];
  let used = 0;
  function take(item, depth) {
    if (used >= TEXT_LIMIT || depth > 15) return;
    if (typeof item === 'string') {
      const part = item.trim().slice(0, TEXT_LIMIT - used);
      if (part) { parts.push(part); used += part.length + 1; }
    } else if (Array.isArray(item)) {
      for (const child of item) take(child, depth + 1);
    } else if (item && typeof item === 'object') {
      const role = item.role ?? item.author?.role;
      if (typeof role === 'string' && !['user', 'human'].includes(role.toLowerCase())) return;
      for (const [key, child] of Object.entries(item)) {
        if (SKIP_KEYS.has(key.toLowerCase()) || (role && !['content', 'text', 'message', 'parts', 'body'].includes(key))) continue;
        take(child, depth + 1);
      }
    }
  }
  take(value, 0);
  return parts.join('\n');
}

export function markupText(value) {
  return value.replace(/<!--[^]*?(?:-->|$)/g, ' ')
    .replace(/<(head|script|style|template)\b[^>]*>[^]*?(?:<\/\1\s*>|$)/gi, ' ')
    .replace(/<[^>]*>/g, ' ')
    .replace(/&(?:amp|lt|gt|quot|apos|nbsp|#\d+|#x[0-9a-f]+);/gi, ' ');
}
