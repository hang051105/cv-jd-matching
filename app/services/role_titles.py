"""Literal job-title identity for roles that the taxonomy does not yet cover.

ROLE_TITLE_LITERAL_V1: a clean, capitalised source title (2-6 words after one
seniority grade is removed, ending with a role noun) can scope an experience
duration without a fabricated taxonomy ID. A CV employment then counts only
when its own title has the same words, or is a narrower title ending with them
('Cloud Security Architect' satisfies 'Security Architect'). Case, accents,
punctuation and the seniority grade are ignored; anything else is not equal.
"""
import re
import unicodedata

POLICY = 'ROLE_TITLE_LITERAL_V1'
REASON = 'ROLE_TITLE_LITERAL'
ROLE_NOUN = re.compile(
    r'(?i)(?:engineer|developer|analyst|consultant|architect|manager|lead|specialist|coordinator|programmer|'
    r'scientist|researcher|director|officer|administrator|admin|supervisor|technician|designer|tester|'
    r'accountant|auditor|planner|strategist|advisor|adviser|educator|instructor|lecturer|teacher|nurse|'
    r'therapist|pharmacist|physician|editor|writer|operator|mechanic|electrician|representative|executive)s?')


# Descriptive adjectives make a phrase about a person, not a held job title.
DESCRIPTIVE = set('experienced proven strong good excellent skilled talented motivated qualified passionate dedicated '
                  'seasoned successful great outstanding certified professional dynamic creative a an the any our your'.split())
GRADE = re.compile(r'(?:senior|junior|middle|principal|fresher|sr\.?|jr\.?)', re.I)


def _words(text):
    return [w for w in re.split(r'[\s/,&()\-–—]+', _fold(text)) if w and not GRADE.fullmatch(w)]


def _fold(text):
    text = unicodedata.normalize('NFKD', unicodedata.normalize('NFKC', text or ''))
    return ''.join(c for c in text if not unicodedata.combining(c)).replace('đ', 'd').replace('Đ', 'D')


def title_key(surface):
    """Comparable word tuple; None when the surface is not a clean title."""
    from app.services.cv_extractor.structural import split_seniority
    base, _ = split_seniority(re.sub(r'\s+', ' ', (surface or '').strip(' .,:;')))
    words = _words(base)
    if not 2 <= len(words) <= 6 or not ROLE_NOUN.fullmatch(words[-1]):
        return None
    if not all(w[:1].isupper() or w[:1].isdigit() or w[:1] in '.#+' for w in words[:-1]) or words[0].casefold() in DESCRIPTIVE:
        return None
    key = [re.sub(r'[^\w.#+]', '', w).casefold() for w in words]
    key[-1] = key[-1][:-1] if key[-1].endswith('s') and ROLE_NOUN.fullmatch(key[-1][:-1]) else key[-1]
    return tuple(key)


def literal_title(mention):
    method = getattr(mention.normalization_method, 'value', mention.normalization_method)
    return method == 'UNRESOLVED' and title_key(mention.surface) is not None


EQUIVALENT_SCOPE = re.compile(r'(?i)tương\s+đương|tương\s+tự|equivalent|similar|related|comparable')
PLACE_SCOPE = re.compile(r'\s+(?:in|at|within|based\s+in)\s+(?:an?\s+|the\s+)?[A-Z]')


def literal_scope(mention, clause_text, clause_start):
    """True when the source title may be scored literally in this clause."""
    if not literal_title(mention) or EQUIVALENT_SCOPE.search(clause_text or ''):
        return False
    from app.services.cv_extractor.structural import split_seniority
    if split_seniority(mention.surface)[1] is not None or any(GRADE.fullmatch(w) for w in mention.surface.split()):
        return False  # a grade outside the taxonomy is not compared literally
    end = mention.evidence.end - clause_start
    return not (0 <= end <= len(clause_text or '') and PLACE_SCOPE.match(clause_text[end:]))


def name_keys(names):
    from app.services.cv_extractor.structural import split_seniority
    out = set()
    for name in names:
        base, _ = split_seniority(name or '')
        words = [w for w in (re.sub(r'[^\w.#+]', '', w).casefold() for w in _words(base)) if w]
        for cut in (len(words), *(i for i, w in enumerate(words) if w in ('with', 'w') and i >= 2)):
            # '<Title> with <qualifier>' also holds the plain title.
            part = words[:cut]
            if part:
                part[-1] = part[-1][:-1] if part[-1].endswith('s') and ROLE_NOUN.fullmatch(part[-1][:-1]) else part[-1]
                out.add(tuple(part))
    return out


def concept_names(concept):
    return [concept['canonical'], *concept.get('aliases', [])] if concept else []


def match(candidate, required, candidate_concept=None, required_concept=None):
    """'EXACT', 'NARROWER' or None.

    The required side is either a ROLE_TITLE_LITERAL source title or an
    approved role concept (its canonical name and aliases); the candidate side
    is the CV title plus, when approved, its concept names."""
    if required_concept is not None:
        keys = {k for k in name_keys(concept_names(required_concept)) if ROLE_NOUN.fullmatch(k[-1])}
    else:
        key = title_key(required.surface)
        keys = {key} if key else set()
    found = None
    for words in name_keys([candidate.surface, *concept_names(candidate_concept)]):
        for key in keys:
            if words == key:
                return 'EXACT'
            if len(words) > len(key) and words[-len(key):] == key:
                found = 'NARROWER'
    return found


GRADE_WORD = re.compile(r'(?i)^\s*(?:senior|junior|middle|mid[- ]?level|principal|fresher|sr\.?|jr\.?)\s+(?P<base>.+?)\s*$'
                        r'|^\s*(?P<base2>.+?)\s*[(\[]\s*(?:senior|junior|middle|mid[- ]?level|principal|fresher|sr\.?|jr\.?)\s*[)\]]\s*$')


def grade_variant(candidate_names, required_names):
    """'Senior BA' / 'Business Analyst (Junior)' differ from the required role by grade only.

    Grade is an attribute, not a specialty (decision E2, 13/11/2026).
    """
    from app.services.taxonomy_normalization import normalize_taxonomy_text as norm
    required = {norm(n) for n in required_names}
    for name in candidate_names:
        match = GRADE_WORD.match(name or '')
        if match and norm(match['base'] or match['base2']) in required:
            return True
    return False
