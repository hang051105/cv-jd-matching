"""Compact vocabulary candidates and minimal, source-backed review excerpts."""
import re
from app.services.source_candidates import candidates
from app.services.semantic.guards import meaningful


def atomic_term(text):
    value = text.strip(' \t•*-.:;')
    # Durations, editorial tails and action fragments are source-review data,
    # not names to add to the dictionary. Keep digits inside real identifiers.
    if (re.match(r'^\d+(?:[-/.]\d+)*\s+',value)
        or re.search(r'(?i)\b(?:years?|months?|năm|tháng|lợi thế|điểm cộng|ưu tiên|nơi làm việc|có khả năng|có kinh nghiệm|có kiến thức)\b',value)
        or re.match(r'(?i)^(?:là|có|cần|must|required|preferred|building|analyzing|using|worked)\b',value)):
        return False
    return (meaningful(value) and len(value) <= 100 and len(value.split()) <= 8
        and not re.match(r'(?i)^(?:thích|tôi|chúng tôi|we|i|my|worked|responsible)\b', value)
        and not re.search(r'[,;:\n!?]|\.(?=\s)|https?://|@', value)
        and not re.search(r'\b(?:đã|sẽ|giúp|nhằm|để|bằng|với|sử dụng|tham gia|tôi|chúng tôi|we|will|using|used|with|in order to)\b', value, re.I)
        and not re.search(r'\b(?:và|hoặc|and|or)\b', value, re.I))


def compact_candidates(text):
    """Keep noun/list objects and literal identifiers, never truncate a sentence."""
    spans = {(c.start, c.end) for c in candidates(text, skill_section=False)
             if atomic_term(text[c.start:c.end])}
    # Technical identifiers have internal capitals or acronym syntax. This is
    # structural recognition, not a dictionary of products or translations.
    for match in re.finditer(r'(?<![\w/])(?:[A-Za-z][A-Za-z0-9.+#/-]*)(?:\s+[A-Z][A-Za-z0-9.+#-]*){0,2}(?![\w/])', text):
        name = match.group().rstrip('.')
        if re.search(r'[a-z][A-Z]|[A-Z]{2,}|[+#]', name) and atomic_term(name):
            spans.add((match.start(), match.start()+len(name)))
    for match in re.finditer(r'(?i:\b(?:bằng|using|with|công cụ|tools?)\s*:?\s+)(?P<name>[A-Z][A-Za-z0-9.+#-]*(?:\s+[A-Z][A-Za-z0-9.+#-]*){0,2})', text):
        a, b = match.span('name')
        if text[a:b].endswith('.'):
            b -= 1
        if atomic_term(text[a:b]):
            spans.add((a, b))
    return sorted((a, b) for a, b in spans if not any(x <= a and b <= y and (x, y) != (a, b) for x, y in spans))


def source_sentence(text, start, end, term):
    """Find the sentence containing the term, without paragraph expansion."""
    start, end = max(0, start), min(len(text), end)
    pattern = r'\s+'.join(re.escape(w) for w in term.split())
    hit = re.search(pattern, text[start:end], re.I) if pattern else None
    if hit:
        start, end = start+hit.start(), start+hit.end()
    boundaries = [0, *[m.end() for m in re.finditer(r'[.!?](?=\s|$)|\n', text)], len(text)]
    left = max(b for b in boundaries if b <= start)
    right = min((b for b in boundaries if b >= end), default=len(text))
    return text[left:right].strip()


def unique_sources(sources):
    """One excerpt per logical JD/CV, even after re-extraction or versioning."""
    rows = {}
    for source in sorted(sources, key=lambda s: (bool(s.get('selected_concept_id')), s.get('version_number', 0)), reverse=True):
        identity = source.get('job_id') if source.get('source_type', 'JD') == 'JD' else source.get('document_id') or source.get('candidate_id')
        key = source.get('source_type', 'JD'), identity, ' '.join((source.get('context') or source.get('text') or '').split()).casefold()
        if key not in rows:
            rows[key] = dict(source)
            rows[key]['version_numbers'] = []
        version = source.get('version_number')
        if version is not None and version not in rows[key]['version_numbers']:
            rows[key]['version_numbers'].append(version)
    return list(rows.values())
