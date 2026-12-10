"""Phase 4D deterministic taxonomy candidate discovery from cleaned JD fields.

This module only discovers proposals + exact evidence spans. It never approves,
merges, aliases, groups, or semantically clusters taxonomy concepts.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict

ENTITY_TYPES = (
    "TECHNICAL_SKILL",
    "SOFT_SKILL",
    "ROLE",
    "INDUSTRY",
    "MAJOR",
    "DEGREE",
    "CERTIFICATION",
    "LANGUAGE",
)

SECTION_NAMES = (
    "TITLE",
    "TECHNICAL_SKILLS",
    "REQUIREMENTS",
    "EDUCATION",
    "LANGUAGE",
    "CERTIFICATION",
    "RESPONSIBILITIES",
    "BENEFITS",
    "COMPANY",
    "OTHER",
)

BLOCKED_SECTIONS = {"BENEFITS", "COMPANY"}


def normalize_term(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def normalize_taxonomy_text(value: str) -> str:
    """Shared runtime lookup key; preserves meaningful technology punctuation."""
    variants = {'kĩ': 'kỹ', 'mĩ': 'mỹ', 'lí': 'lý', 'kì': 'kỳ', 'tỉ': 'tỷ'}
    text = ' '.join(unicodedata.normalize('NFC', unicodedata.normalize('NFKC', value)).casefold().split())
    return re.sub(r'(?<!\w)(?:kĩ|mĩ|lí|kì|tỉ)(?!\w)', lambda match: variants[match.group()], text)


def proposal_id(entity_type: str, normalized_term: str) -> str:
    payload = (entity_type + "\0" + normalized_term).encode("utf-8")
    return "prop_" + hashlib.sha256(payload).hexdigest()[:24]


def _bounded_alternatives(values):
    body = "|".join(re.escape(v) for v in sorted(set(values), key=lambda x: (-len(x), x.casefold(), x)))
    return re.compile(r"(?<!\w)(?:" + body + r")(?!\w)", re.IGNORECASE | re.UNICODE)


# Small seed vocabularies are discovery aids, not the final taxonomy. Dynamic
# section/cue extraction below is what permits unseen terms to become proposals.
TECH_TERMS = (
    "C++", "C#", ".NET", "ASP.NET", "ASP.NET Core", "Node.js", "NodeJS",
    "Java", "JavaScript", "TypeScript", "Python", "PHP", "Ruby", "Golang",
    "Kotlin", "Scala", "Rust", "React", "ReactJS", "React.js", "Vue", "Vue.js",
    "Angular", "Spring Boot", "Django", "Flask", "FastAPI", "Laravel",
    "NestJS", "Express.js", "HTML", "CSS", "SASS", "SCSS", "SQL", "MySQL",
    "PostgreSQL", "Postgres", "SQL Server", "Oracle", "MongoDB", "Redis",
    "Elasticsearch", "Kafka", "RabbitMQ", "Docker", "Kubernetes", "Jenkins",
    "Git", "GitHub", "GitLab", "AWS", "Azure", "GCP", "REST API", "RESTful API",
    "GraphQL", "gRPC", "Microservices", "CI/CD", "Linux", "Selenium", "Cypress",
    "Playwright", "Postman", "JMeter", "Power BI", "Tableau", "Spark",
    "Hadoop", "Pandas", "NumPy", "TensorFlow", "PyTorch", "Machine Learning",
    "Data Analysis", "Data Visualization", "ETL", "Airflow", "dbt", "Figma",
    "Jira", "Confluence", "Agile", "Scrum",
)

SOFT_TERMS = (
    "kỹ năng giao tiếp", "giao tiếp tốt", "làm việc nhóm", "làm việc độc lập",
    "giải quyết vấn đề", "tư duy phản biện", "tư duy logic", "quản lý thời gian",
    "khả năng lãnh đạo", "chú ý đến chi tiết", "communication skills", "teamwork",
    "team work", "problem solving", "problem-solving", "critical thinking",
    "logical thinking", "time management", "leadership", "attention to detail",
    "presentation skills", "negotiation skills", "interpersonal skills",
)

DEGREE_TERMS = (
    "trung cấp", "cao đẳng", "đại học", "cử nhân", "thạc sĩ", "tiến sĩ",
    "associate degree", "college degree", "bachelor's degree",
    "bachelor degree", "master's degree", "master degree", "phd",
    "doctoral degree",
)

LANGUAGE_TERMS = (
    "tiếng Anh", "English", "tiếng Nhật", "Japanese", "tiếng Hàn", "Korean",
    "tiếng Trung", "Chinese", "Mandarin", "tiếng Pháp", "French", "tiếng Đức",
    "German", "Vietnamese", "tiếng Việt",
)

CERT_TERMS = (
    "TOEIC", "IELTS", "TOEFL", "JLPT", "TOPIK", "HSK", "ISTQB", "CCNA", "CCNP",
    "PMP", "PSM", "CSM", "CBAP", "CCBA", "CSTE", "CAST", "PMI-PBA", "PMI PBA",
    "OCJP", "OCP", "CKA", "CKAD", "CISSP", "CEH", "ITIL", "ACCA",
)

MAJOR_TERMS = (
    "Công nghệ thông tin", "CNTT", "Khoa học máy tính", "Hệ thống thông tin",
    "Hệ thống thông tin quản lý", "Kỹ thuật phần mềm", "Công nghệ phần mềm",
    "Điện tử viễn thông", "Toán tin", "Toán ứng dụng", "Thống kê", "Kinh tế",
    "Tài chính", "Ngân hàng", "Kế toán", "Quản trị kinh doanh",
    "Computer Science", "Information Technology", "Software Engineering",
    "Information Systems", "Management Information Systems", "Computer Engineering",
    "Electrical Engineering", "Telecommunications", "Mathematics", "Statistics",
    "Economics", "Finance", "Accounting", "Business Administration",
)

INDUSTRY_TERMS = (
    "ngân hàng", "tài chính", "tài chính ngân hàng", "fintech", "bảo hiểm",
    "chứng khoán", "thương mại điện tử", "e-commerce", "ecommerce", "bán lẻ",
    "retail", "y tế", "healthcare", "giáo dục", "education", "sản xuất",
    "manufacturing", "logistics", "viễn thông", "telecommunications", "du lịch",
    "hospitality", "bất động sản", "real estate", "ô tô", "automotive",
    "phần mềm", "software", "công nghệ thông tin", "information technology",
)

TECH_PATTERN = _bounded_alternatives(TECH_TERMS)
SOFT_PATTERN = _bounded_alternatives(SOFT_TERMS)
DEGREE_PATTERN = _bounded_alternatives(DEGREE_TERMS)
LANGUAGE_PATTERN = _bounded_alternatives(LANGUAGE_TERMS)
CERT_PATTERN = _bounded_alternatives(CERT_TERMS)
MAJOR_PATTERN = _bounded_alternatives(MAJOR_TERMS)
INDUSTRY_PATTERN = _bounded_alternatives(INDUSTRY_TERMS)
DEGREE_CONTEXT_PATTERN = re.compile(
    r"(?<!\w)(?:bachelor|master)(?=\s+(?:degree\b|in\b|of\b))",
    re.IGNORECASE | re.UNICODE,
)


ROLE_PATTERNS = tuple(
    (rule_id, re.compile(pattern, re.IGNORECASE | re.UNICODE))
    for rule_id, pattern in (
        ("ROLE_BACKEND", r"(?<!\w)(?:backend|back[- ]end)\s+(?:developer|engineer)(?!\w)"),
        ("ROLE_BACKEND_VI", r"(?<!\w)lập\s+trình\s+viên\s+(?:backend|back[- ]end)(?!\w)"),
        ("ROLE_FRONTEND", r"(?<!\w)(?:frontend|front[- ]end)\s+(?:developer|engineer)(?!\w)"),
        ("ROLE_FRONTEND_VI", r"(?<!\w)lập\s+trình\s+viên\s+(?:frontend|front[- ]end)(?!\w)"),
        ("ROLE_FULLSTACK", r"(?<!\w)(?:full\s*stack|full-stack)\s+(?:developer|engineer)(?!\w)"),
        ("ROLE_BA", r"(?<!\w)(?:business\s+analyst|phân\s+tích\s+nghiệp\s+vụ)(?!\w)"),
        ("ROLE_DATA_ANALYST", r"(?<!\w)(?:data\s+analyst|chuyên\s+viên\s+phân\s+tích\s+dữ\s+liệu)(?!\w)"),
        ("ROLE_QA", r"(?<!\w)(?:software\s+tester|manual\s+tester|automation\s+tester|qa\s+engineer|qc\s+engineer|test\s+engineer|qa/qc|kiểm\s+thử\s+phần\s+mềm)(?!\w)"),
    )
)

HEADING_RULES = tuple(
    (section, re.compile(pattern, re.IGNORECASE | re.UNICODE))
    for section, pattern in (
        ("TECHNICAL_SKILLS", r"(?:technical\s+skills?|tech\s+stack|technologies|technology\s+stack|programming\s+languages?|frameworks?|databases?|tools?|kỹ\s+năng\s+kỹ\s+thuật|công\s+nghệ(?:\s+sử\s+dụng)?)"),
        ("EDUCATION", r"(?:education(?:\s+requirements?)?|academic\s+background|học\s+vấn|trình\s+độ\s+học\s+vấn)"),
        ("LANGUAGE", r"(?:languages?|language\s+requirements?|foreign\s+languages?|ngoại\s+ngữ)"),
        ("CERTIFICATION", r"(?:certifications?|certificates?|chứng\s+chỉ)"),
        ("REQUIREMENTS", r"(?:requirements?|qualifications?|your\s+skills\s+and\s+experience|skills\s+and\s+experience|yêu\s+cầu(?:\s+công\s+việc|\s+ứng\s+viên)?|kỹ\s+năng)"),
        ("RESPONSIBILITIES", r"(?:responsibilities|what\s+you\s+will\s+do|job\s+description|mô\s+tả\s+công\s+việc|trách\s+nhiệm)"),
        ("BENEFITS", r"(?:benefits?|what\s+we\s+offer|why\s+you(?:'|’)ll\s+love\s+working\s+here|quyền\s+lợi|phúc\s+lợi)"),
        ("COMPANY", r"(?:about\s+us|about\s+(?:the\s+)?company|company\s+introduction|giới\s+thiệu\s+công\s+ty|về\s+chúng\s+tôi)"),
    )
)

TECH_CUES = tuple(
    (rule_id, re.compile(pattern, re.IGNORECASE | re.UNICODE))
    for rule_id, pattern in (
        ("TECH_CUE_EXPERIENCE", r"(?:kinh\s+nghiệm\s+(?:với|sử\s+dụng)|experience\s+with|hands[- ]on\s+(?:with|experience\s+with))\s*[:\-]?\s*(?P<payload>[^.!?\n]+)"),
        ("TECH_CUE_PROFICIENCY", r"(?:thành\s+thạo|sử\s+dụng\s+thành\s+thạo|proficient\s+in|familiar\s+with|knowledge\s+of|strong\s+knowledge\s+of|am\s+hiểu|có\s+kiến\s+thức\s+về)\s*[:\-]?\s*(?P<payload>[^.!?\n]+)"),
        ("TECH_CUE_STACK", r"(?:tech\s+stack|technical\s+skills?|technologies|programming\s+languages?|frameworks?|databases?|tools?)\s*[:\-]\s*(?P<payload>[^.!?\n]+)"),
    )
)

MAJOR_CUES = tuple(
    (rule_id, re.compile(pattern, re.IGNORECASE | re.UNICODE))
    for rule_id, pattern in (
        ("MAJOR_VI", r"(?:chuyên\s+ngành|ngành\s+học)\s*[:\-]?\s*(?P<payload>.*?)(?=\s+-\s+|[;.!?\n]|$)"),
        ("MAJOR_EN", r"(?:major\s+in|degree\s+in|bachelor(?:'s)?\s+(?:degree\s+)?in|master(?:'s)?\s+(?:degree\s+)?in)\s*[:\-]?\s*(?P<payload>.*?)(?=\s+-\s+|[;.!?\n]|$)"),
    )
)

INDUSTRY_CUES = tuple(
    (rule_id, re.compile(pattern, re.IGNORECASE | re.UNICODE))
    for rule_id, pattern in (
        ("INDUSTRY_VI", r"(?:lĩnh\s+vực|kinh\s+nghiệm\s+trong\s+ngành)\s*[:\-]?\s*(?P<payload>.*?)(?=\s+-\s+|[;.!?\n]|$)"),
        ("INDUSTRY_EN_LABEL", r"(?:domain|industry|sector)\s*[:\-]\s*(?P<payload>.*?)(?=\s+-\s+|[;.!?\n]|$)"),
        ("INDUSTRY_EN_EXPERIENCE", r"(?:experience|knowledge|background)\s+(?:in|of|with)\s+(?P<payload>[^;.!?\n]+?)(?=\s+(?:domain|industry|sector)\b)"),
    )
)

CERT_CUES = tuple(
    (rule_id, re.compile(pattern, re.IGNORECASE | re.UNICODE))
    for rule_id, pattern in (
        ("CERT_VI", r"(?:chứng\s+chỉ)\s*[:\-]?\s*(?P<payload>.*?)(?=\s+-\s+|[;.!?\n]|$)"),
    )
)

AWS_CERT_PATTERN = re.compile(r"(?<!\w)AWS\s+Certified(?:\s+[A-Za-z0-9+.#/-]+){1,6}(?!\w)", re.IGNORECASE)
AZURE_CERT_PATTERN = re.compile(r"(?<!\w)(?:Microsoft\s+)?Azure\s+Certified(?:\s+[A-Za-z0-9+.#/-]+){1,6}(?!\w)", re.IGNORECASE)
GCP_CERT_PATTERN = re.compile(r"(?<!\w)Google\s+Cloud\s+Certified(?:\s+[A-Za-z0-9+.#/-]+){1,6}(?!\w)", re.IGNORECASE)
NAMED_CERT_PATTERN = re.compile(
    r"(?<!\w)(?:[A-Z][A-Za-z0-9+.#/&-]*(?:\s+|$)){1,5}(?:Certification|Certificate)(?!\w)",
    re.UNICODE,
)

EMAIL_RE = re.compile(r"(?<!\w)[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?!\w)")
URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
PHONE_RE = re.compile(r"(?<!\w)(?:\+?84|0)(?:[ .-]?\d){8,10}(?!\w)")
SALARY_RE = re.compile(r"(?i)(?:\$|usd|vnd|triệu|million)\s*\d[\d.,]*|\d[\d.,]*\s*(?:\$|usd|vnd|triệu|million)")
DATE_RE = re.compile(r"(?<!\w)(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})(?!\w)")

GENERIC_TERMS = {
    "skill", "skills", "technical skill", "technical skills", "technology", "technologies",
    "tool", "tools", "framework", "frameworks", "database", "databases", "language", "languages",
    "experience", "knowledge", "related technologies", "related technology", "related field", "related fields",
    "các công nghệ liên quan", "công nghệ liên quan", "ngành liên quan", "các ngành liên quan",
    "kỹ năng", "khả năng", "kinh nghiệm", "kiến thức", "ứng viên", "công ty", "môi trường",
    "tốt", "good", "strong", "preferred", "plus", "advantage", "lợi thế", "ưu tiên",
    "liên quan", "tương đương", "equivalent", "a related field", "related field",
    "a related discipline", "related discipline", "các chuyên ngành liên quan",
    "các lĩnh vực liên quan", "lĩnh vực liên quan", "chuyên ngành tương đương",
    "etc", "etc.", "is a plus", "are also welcome", "above", "s",
}

ENTITY_NOISE = {
    "MAJOR": {"engineering", "it", "related major", "related majors"},
    "INDUSTRY": {"trends", "best practices", "standards", "domain", "industry", "sector", "abilities", "accounts"},
    "CERTIFICATION": {"certification", "certifications", "certificate", "certificates", "training", "course", "courses", "professional"},
}

SENTENCE_NOISE_RE = re.compile(
    r"(?i)\b(?:years?|months?|experience|knowledge|understanding|ability|responsibilit(?:y|ies)|"
    r"bachelor|degree|graduate|salary|working|work|develop|development|using|used|learn|"
    r"required|preferred|advantage|bonus|plus|proven|minimum|at\s+least|ít\s+nhất|"
    r"kinh\s+nghiệm|thành\s+thạo|khả\s+năng|có\s+kiến\s+thức|tốt\s+nghiệp)\b"
)

TRAILING_NOISE = re.compile(
    r"\s+(?:is\s+(?:a\s+)?plus|is\s+preferred|preferred|would\s+be\s+a\s+plus|"
    r"là\s+(?:một\s+)?lợi\s+thế|là\s+điểm\s+cộng|được\s+ưu\s+tiên)\s*$",
    re.IGNORECASE | re.UNICODE,
)

LIST_SEPARATOR = re.compile(r"\s*(?:,|;|\band\b|\bor\b|\bvà\b|\bhoặc\b)\s*", re.IGNORECASE | re.UNICODE)


def classify_heading(line: str):
    candidate = line.strip().strip(":-–— ")
    if not candidate or len(candidate) > 80:
        return None
    for section, pattern in HEADING_RULES:
        if pattern.fullmatch(candidate):
            return section
    return None


def iter_lines(field: str, text: str | None):
    if not text:
        return
    current = "TITLE" if field == "title_clean" else "REQUIREMENTS" if field == "requirements_clean" else "OTHER"
    for match in re.finditer(r"[^\n]*(?:\n|$)", text):
        raw = match.group(0)
        if not raw:
            continue
        body = raw[:-1] if raw.endswith("\n") else raw
        if not body.strip():
            continue
        heading = classify_heading(body)
        if heading:
            current = heading
            continue
        yield current, match.start(), match.start() + len(body), body


def blocked_spans(text: str):
    spans = []
    for pattern in (EMAIL_RE, URL_RE, PHONE_RE, SALARY_RE, DATE_RE):
        spans.extend((m.start(), m.end()) for m in pattern.finditer(text))
    return sorted(spans)


def _overlaps(start: int, end: int, spans):
    return any(start < right and left < end for left, right in spans)


def _trim_span(text: str, start: int, end: int):
    while start < end and text[start].isspace():
        start += 1
    while start < end and text[end - 1].isspace():
        end -= 1
    # Remove common list/quote/bracket punctuation but preserve technical . + # / -.
    leading = "•*,:;([{\"'“‘"
    trailing = "•*,:;)]}\"'”’"
    while start < end and text[start] in leading:
        start += 1
        while start < end and text[start].isspace():
            start += 1
    while start < end and text[end - 1] in trailing:
        end -= 1
        while start < end and text[end - 1].isspace():
            end -= 1
    # A hyphen is treated as a bullet only when followed by whitespace.
    if start + 1 < end and text[start] == "-" and text[start + 1].isspace():
        start += 1
        while start < end and text[start].isspace():
            start += 1
    return start, end


def _strip_trailing_noise(text: str, start: int, end: int):
    surface = text[start:end]
    match = TRAILING_NOISE.search(surface)
    if match:
        end = start + match.start()
    return _trim_span(text, start, end)


def _valid_term(entity_type: str, surface: str):
    if not surface or len(surface) > 100:
        return False
    normalized = normalize_term(surface)
    if not normalized or normalized in GENERIC_TERMS:
        return False
    if not any(ch.isalnum() for ch in surface):
        return False
    tokens = normalized.split()
    limits = {"TECHNICAL_SKILL": 8, "SOFT_SKILL": 8, "INDUSTRY": 8, "MAJOR": 10, "CERTIFICATION": 12}
    if len(tokens) > limits.get(entity_type, 10):
        return False
    return True


def _technical_shape(surface: str):
    surface = surface.strip()
    normalized = normalize_term(surface)
    if normalized in GENERIC_TERMS or not normalized or len(surface) > 60:
        return False
    if surface[:1].isdigit() or surface.startswith(("…", "...")):
        return False
    direct = TECH_PATTERN.fullmatch(surface)
    if direct:
        return True
    # Known terms embedded inside a larger clause are already emitted by TECH_PATTERN;
    # never turn the whole clause into another proposal.
    if TECH_PATTERN.search(surface):
        return False
    if SENTENCE_NOISE_RE.search(surface):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z0-9+.#/-]*", surface)
    if not words or len(words) > 4:
        return False
    if len(words) == 1:
        word = words[0]
        return 1 <= len(word) <= 30 and normalized not in GENERIC_TERMS
    if any(word.isupper() and len(word) >= 2 for word in words):
        return True
    if any(re.search(r"[a-z][A-Z]|[A-Z].*\d|\d.*[A-Z]", word) for word in words):
        return True
    return all(word[0].isupper() for word in words if word) and len(surface) <= 40


def _major_shape(surface: str):
    normalized = normalize_term(surface)
    if not _valid_term("MAJOR", surface) or normalized in ENTITY_NOISE["MAJOR"]:
        return False
    if normalized in GENERIC_TERMS or SENTENCE_NOISE_RE.search(surface):
        return False
    tokens = normalized.split()
    return 1 <= len(tokens) <= 6 and not surface[:1].isdigit()


def _industry_shape(surface: str):
    normalized = normalize_term(surface)
    if not _valid_term("INDUSTRY", surface) or normalized in ENTITY_NOISE["INDUSTRY"]:
        return False
    if normalized in GENERIC_TERMS or SENTENCE_NOISE_RE.search(surface):
        return False
    tokens = normalized.split()
    return 1 <= len(tokens) <= 5 and not surface[:1].isdigit()


def _cert_shape(surface: str):
    normalized = normalize_term(surface)
    if not _valid_term("CERTIFICATION", surface) or normalized in ENTITY_NOISE["CERTIFICATION"]:
        return False
    if normalized in GENERIC_TERMS or SENTENCE_NOISE_RE.search(surface):
        return False
    if CERT_PATTERN.fullmatch(surface) or AWS_CERT_PATTERN.fullmatch(surface) or AZURE_CERT_PATTERN.fullmatch(surface) or GCP_CERT_PATTERN.fullmatch(surface):
        return True
    if NAMED_CERT_PATTERN.fullmatch(surface):
        return True
    # Acronym-style named certifications only; generic prose is rejected.
    return bool(re.fullmatch(r"[A-Z][A-Z0-9.+/-]{1,11}(?:\s+[A-Z][A-Z0-9.+/-]{1,11}){0,2}", surface.strip()))


def _education_context(section: str, line: str):
    if section == "EDUCATION":
        return True
    return bool(re.search(
        r"(?i)\b(?:education|degree|bachelor|master|phd|major|academic|graduate|"
        r"tốt\s+nghiệp|đại\s+học|cao\s+đẳng|cử\s+nhân|thạc\s+sĩ|tiến\s+sĩ|chuyên\s+ngành)\b",
        line,
    ))


def _industry_context(section: str, line: str):
    if _education_context(section, line):
        return False
    return bool(re.search(
        r"(?i)\b(?:domain|industry|sector|banking|finance|fintech|insurance|retail|healthcare|"
        r"manufacturing|logistics|telecommunications|e-?commerce|lĩnh\s+vực|ngành|nghiệp\s+vụ)\b",
        line,
    ))

def _split_payload(text: str, payload_start: int, payload_end: int):
    payload = text[payload_start:payload_end]
    cursor = 0
    for separator in LIST_SEPARATOR.finditer(payload):
        yield payload_start + cursor, payload_start + separator.start()
        cursor = separator.end()
    yield payload_start + cursor, payload_end


def _context(text: str, start: int, end: int, radius: int = 120):
    return text[max(0, start - radius):min(len(text), end + radius)].strip()


def _add(found, *, entity_type, text, field, section, start, end, rule_id, blocks):
    start, end = _strip_trailing_noise(text, start, end)
    if start >= end or _overlaps(start, end, blocks):
        return
    surface = text[start:end]
    if not _valid_term(entity_type, surface):
        return
    normalized = normalize_term(surface)
    key = (entity_type, field, start, end, normalized)
    item = found.get(key)
    if item is None:
        found[key] = {
            "suggested_entity_type": entity_type,
            "normalized_term": normalized,
            "field": field,
            "section": section,
            "start": start,
            "end": end,
            "surface": surface,
            "context": _context(text, start, end),
            "rule_ids": {rule_id},
        }
    else:
        item["rule_ids"].add(rule_id)


def _direct_terms(found, *, pattern, entity_type, rule_id, text, field, section, line_start, line_end, blocks):
    for match in pattern.finditer(text, line_start, line_end):
        _add(found, entity_type=entity_type, text=text, field=field, section=section,
             start=match.start(), end=match.end(), rule_id=rule_id, blocks=blocks)


def _cue_payloads(found, *, rules, entity_type, text, field, section, line_start, line_end, blocks, technical=False):
    for rule_id, pattern in rules:
        for match in pattern.finditer(text, line_start, line_end):
            pstart, pend = match.span("payload")
            for start, end in _split_payload(text, pstart, pend):
                start, end = _strip_trailing_noise(text, start, end)
                if start >= end:
                    continue
                surface = text[start:end]
                if technical and not _technical_shape(surface):
                    continue
                if entity_type == "MAJOR" and not _major_shape(surface):
                    continue
                if entity_type == "INDUSTRY" and not _industry_shape(surface):
                    continue
                if entity_type == "CERTIFICATION":
                    # Known names are emitted by tighter direct patterns; dynamic certification
                    # extraction is allowed only for acronym/title-shaped named certificates.
                    if CERT_PATTERN.search(surface) and not CERT_PATTERN.fullmatch(surface):
                        continue
                    if not _cert_shape(surface):
                        continue
                _add(found, entity_type=entity_type, text=text, field=field, section=section,
                     start=start, end=end, rule_id=rule_id, blocks=blocks)


def _technical_section_list(found, *, text, field, section, line_start, line_end, blocks):
    if section != "TECHNICAL_SKILLS":
        return
    # Strip only a physical bullet prefix while retaining exact term offsets.
    start, end = line_start, line_end
    while start < end and text[start].isspace():
        start += 1
    numeric = re.match(r"\d{1,3}[.)]\s+", text[start:end])
    if numeric:
        start += numeric.end()
    if start + 1 < end and text[start] in "-*•" and text[start + 1].isspace():
        start += 1
        while start < end and text[start].isspace():
            start += 1
    for part_start, part_end in _split_payload(text, start, end):
        part_start, part_end = _strip_trailing_noise(text, part_start, part_end)
        if part_start >= part_end:
            continue
        surface = text[part_start:part_end]
        if _technical_shape(surface):
            _add(found, entity_type="TECHNICAL_SKILL", text=text, field=field, section=section,
                 start=part_start, end=part_end, rule_id="TECH_SECTION_LIST", blocks=blocks)


def extract_record(record):
    """Return deduplicated proposal evidence for one canonical JD record."""
    found = {}

    title = record.get("title_clean") or ""
    title_blocks = blocked_spans(title)
    for rule_id, pattern in ROLE_PATTERNS:
        for match in pattern.finditer(title):
            _add(found, entity_type="ROLE", text=title, field="title_clean", section="TITLE",
                 start=match.start(), end=match.end(), rule_id=rule_id, blocks=title_blocks)

    for field in ("description_clean", "requirements_clean"):
        text = record.get(field)
        if not text:
            continue
        blocks = blocked_spans(text)
        for section, line_start, line_end, line in iter_lines(field, text):
            if section in BLOCKED_SECTIONS:
                continue

            # Deterministic direct recognizers.
            _direct_terms(found, pattern=DEGREE_PATTERN, entity_type="DEGREE", rule_id="DEGREE_DIRECT",
                          text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)
            _direct_terms(found, pattern=DEGREE_CONTEXT_PATTERN, entity_type="DEGREE", rule_id="DEGREE_CONTEXT",
                          text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)
            _direct_terms(found, pattern=LANGUAGE_PATTERN, entity_type="LANGUAGE", rule_id="LANGUAGE_DIRECT",
                          text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)
            _direct_terms(found, pattern=CERT_PATTERN, entity_type="CERTIFICATION", rule_id="CERT_DIRECT",
                          text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)
            for cert_rule, cert_pattern in (("CERT_AWS", AWS_CERT_PATTERN), ("CERT_AZURE", AZURE_CERT_PATTERN), ("CERT_GCP", GCP_CERT_PATTERN), ("CERT_NAMED", NAMED_CERT_PATTERN)):
                _direct_terms(found, pattern=cert_pattern, entity_type="CERTIFICATION", rule_id=cert_rule,
                              text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)
            if _education_context(section, line):
                _direct_terms(found, pattern=MAJOR_PATTERN, entity_type="MAJOR", rule_id="MAJOR_KNOWN_TERM",
                              text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)
            if _industry_context(section, line):
                _direct_terms(found, pattern=INDUSTRY_PATTERN, entity_type="INDUSTRY", rule_id="INDUSTRY_KNOWN_TERM",
                              text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)
            _direct_terms(found, pattern=SOFT_PATTERN, entity_type="SOFT_SKILL", rule_id="SOFT_DIRECT",
                          text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)

            # Known technical names may occur in requirements/responsibilities/technical sections.
            if section in {"TECHNICAL_SKILLS", "REQUIREMENTS", "RESPONSIBILITIES"} or field == "requirements_clean":
                _direct_terms(found, pattern=TECH_PATTERN, entity_type="TECHNICAL_SKILL", rule_id="TECH_KNOWN_TERM",
                              text=text, field=field, section=section, line_start=line_start, line_end=line_end, blocks=blocks)

            # Dynamic extraction needs an explicit cue, or a dedicated technical section.
            if section not in {"BENEFITS", "COMPANY"}:
                _cue_payloads(found, rules=TECH_CUES, entity_type="TECHNICAL_SKILL", text=text, field=field,
                              section=section, line_start=line_start, line_end=line_end, blocks=blocks, technical=True)
                _technical_section_list(found, text=text, field=field, section=section,
                                        line_start=line_start, line_end=line_end, blocks=blocks)
                if _education_context(section, line):
                    _cue_payloads(found, rules=MAJOR_CUES, entity_type="MAJOR", text=text, field=field,
                                  section=section, line_start=line_start, line_end=line_end, blocks=blocks)
                if _industry_context(section, line):
                    _cue_payloads(found, rules=INDUSTRY_CUES, entity_type="INDUSTRY", text=text, field=field,
                                  section=section, line_start=line_start, line_end=line_end, blocks=blocks)
                _cue_payloads(found, rules=CERT_CUES, entity_type="CERTIFICATION", text=text, field=field,
                              section=section, line_start=line_start, line_end=line_end, blocks=blocks)

    output = []
    for item in found.values():
        item = dict(item)
        item["rule_ids"] = sorted(item["rule_ids"])
        output.append(item)
    return sorted(output, key=lambda x: (ENTITY_TYPES.index(x["suggested_entity_type"]), x["field"], x["start"], x["end"], x["normalized_term"]))
