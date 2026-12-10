"""Sections and local item boundaries; never assign unknown sections to employment."""
import re
from dataclasses import dataclass

from app.domain.document import ParsedDocument
from app.services.jd_extractor.structure import evidence as source_evidence
from app.services.taxonomy_normalization import normalize_taxonomy_text as normalize_term
from .dates import RANGE

EXTRACTOR_VERSION = 'cv-extractor-3.10.25'
HEADINGS = {
    'CONTACT': r'contact(?: information)?|personal (?:details|information)|profile|thông tin (?:cá nhân|liên hệ)|liên hệ',
    'SUMMARY': r'(?:professional )?summary|about me|tóm tắt|giới thiệu(?: bản thân)?',
    'CAREER_OBJECTIVE': r'(?:career )?objectives?|mục tiêu(?: nghề nghiệp)?|định hướng nghề nghiệp',
    'SKILLS': r'(?:technical |soft |key )?skills|technical proficienc(?:y|ies)|professional skill set|key skills acquired|programming languages?|ngôn ngữ lập trình|kỹ năng(?: chuyên môn| kỹ thuật)?|công nghệ',
    'WORK_EXPERIENCE': r'(?:work |professional )?experience|employment(?: history)?|kinh nghiệm(?: làm việc| công việc)?',
    'PROJECTS': r'(?:personal |selected )?projects?(?:\s+\d+)?|description|responsibilities|dự án(?: cá nhân)?|hoạt động',
    'EDUCATION': r'education|academic (?:background|qualifications)|học vấn|trình độ học vấn',
    'CERTIFICATIONS': r'certifications?|certificates?|chứng chỉ',
    'LANGUAGES': r'languages?|(?:kỹ năng |kĩ năng )?ngoại ngữ|ngôn ngữ',
    'OTHER': r'links?|additional information|publications?|awards?|achievements?|references?|interests?|giải thưởng|danh hiệu và giải(?: thưởng)?|thành tích|người tham chiếu|người giới thiệu|sở thích',
}


@dataclass(frozen=True)
class Line:
    start: int
    end: int
    text: str
    section: str
    separated: bool = False
    bullet: bool = False
    page: int | None = None
    column: int | None = None
    section_start: bool = False


@dataclass
class Item:
    section: str
    lines: list[Line]


def evidence(document: ParsedDocument, document_id: str, start: int, end: int,
             section: str, parent: str | None = None):
    item = source_evidence(document, document_id, start, end, section, parent)
    if item.block_id is None:
        pages = {b.page for b in document.blocks if b.start < end and start < b.end}
        if len(pages) == 1:
            item.page = pages.pop()
    return item


def heading(text: str) -> str | None:
    import unicodedata
    normalized = normalize_term(text).strip()
    # OCR often renders decorative icons as symbols. Trim only the boundary
    # decoration for exact heading lookup; source text and offsets stay intact.
    while normalized and (normalized[0].isspace() or unicodedata.category(normalized[0])[0] in 'PS'):
        normalized=normalized[1:]
    while normalized and (normalized[-1].isspace() or unicodedata.category(normalized[-1])[0] in 'PS'):
        normalized=normalized[:-1]
    found = next((name for name, pattern in HEADINGS.items() if re.fullmatch(pattern, normalized)), None)
    if found is None and normalized.isascii():
        # OCR or unaccented typing: 'NGON NGU', 'KINH NGHIEM LAM VIEC'. Only a
        # line with no diacritics at all is compared with the accent-folded names.
        found = next((name for name, pattern in HEADINGS.items()
                      if re.fullmatch(fold_accents(pattern), normalized)), None)
    if found is None:
        # OCR drops spaces after some Vietnamese letters ('DỰÁN', 'KỸNĂNG');
        # the whole line must still be the heading.
        found = next((name for name, pattern in HEADINGS.items()
                      if re.fullmatch(pattern.replace(' ', r'\s*'), normalized)), None)
    return found


def ocr_noise(text: str) -> bool:
    """OCR line art ('¬———-_.___Ẻ.-'): mostly symbols. A phone line keeps its digits."""
    visible = [c for c in text if not c.isspace()]
    alnum = sum(c.isalnum() for c in visible)
    return bool(visible) and (alnum < 2 or alnum < .5 * len(visible))


def fold_accents(text: str) -> str:
    import unicodedata
    decomposed = unicodedata.normalize('NFD', text.replace('đ', 'd').replace('Đ', 'D'))
    return ''.join(ch for ch in decomposed if unicodedata.category(ch) != 'Mn')


def programming_language_list(value, known_skill_terms):
    from app.services.skill_candidate_policy import technical_lookup_key

    entries = re.split(r'[,;|]', value)
    return any(technical_lookup_key(entry.split('(', 1)[0].strip()) in (known_skill_terms or ())
               for entry in entries)


def lines(document: ParsedDocument, heading_overrides=None, known_skill_terms=None) -> list[Line]:
    result, active, position, separated = [], 'UNKNOWN', 0, True
    column_sections = {}
    default_section = 'UNKNOWN'
    current_page = None
    section_start = False
    ocr = document.parsing_method == 'OCR' or 'OCR_APPLIED' in (document.warnings or [])
    for raw in document.canonical_text.splitlines(keepends=True):
        text = raw.rstrip('\r\n')
        left = len(text) - len(text.lstrip(' \t•'))
        end = position + len(text.rstrip())
        start = position + left
        block = next((b for b in document.blocks if b.start <= start < b.end), None)
        column = block.column if block else None
        if block and block.page is not None and block.page != current_page:
            # Stable column IDs retain their own section across a page break.
            # A sidebar heading must not reclassify the other column.
            current_page = block.page
        if column is not None:
            active = column_sections.get(column, default_section)
        else:
            active = default_section
        for section in document.sections:
            if section.start <= start < section.end:
                active = heading(section.name) or active
        name = heading(text) or (heading_overrides or {}).get(position)
        if active == 'SKILLS' and block and re.fullmatch(
            r'(?i)\s*(?:ngôn ngữ|backend|frontend|frameworks?|api|cơ sở dữ liệu|công cụ|hạ tầng)\s*',
            text,
        ):
            # PDF cells can be emitted as successive lines inside one block.
            following = document.canonical_text[position + len(raw):block.end].splitlines()
            if following and (name != 'LANGUAGES' or programming_language_list(following[0], known_skill_terms)):
                separated = True
                position += len(raw)
                continue
        if name:
            active, separated = name, True
            if column is None:
                default_section = name
                column_sections = {b.column: name for b in document.blocks if b.page == current_page and b.column is not None}
            section_start = True
        elif text.strip() and any(c.isalnum() for c in text) and not (ocr and ocr_noise(text)):
            colon = text.find(':')
            inline = heading(text[:colon]) if colon >= 0 else None
            if inline == 'LANGUAGES' and programming_language_list(text[colon + 1:], known_skill_terms):
                inline = 'SKILLS'
            # Inline stack labels describe the current work item, not a global section.
            if inline == 'SKILLS' and active in ('WORK_EXPERIENCE', 'PROJECTS'):
                inline = None
            if inline:
                active, separated = inline, True
                section_start = True
                if column is None:default_section=inline
                start = position + colon + 1
                while start < end and document.canonical_text[start].isspace():
                    start += 1
            if start < end:
                bullet = bool(re.match(r'\s*(?:[•●]|[-*]\s)', text))
                result.append(Line(start, end, document.canonical_text[start:end], active, separated, bullet,
                                   block.page if block else None, column, section_start))
                separated = False
                section_start = False
        else:
            separated = True
        if column is not None:
            column_sections[column] = active
        position += len(raw)
    merged = []
    for line in result:
        previous = merged[-1] if merged else None
        same_block = previous and any(b.start <= previous.start < line.end <= b.end for b in document.blocks)
        previous_block=next((b for b in document.blocks if previous and b.start<=previous.start<b.end),None)
        current_block=next((b for b in document.blocks if b.start<=line.start<b.end),None)
        local_blocks=(previous_block and current_block and previous_block.page==current_block.page
            and previous_block.column==current_block.column)
        bullet = line.bullet
        wrapped_tail=(local_blocks and previous and (previous.text.count('(')>previous.text.count(')')
            or (line.text[:1].islower() and len(previous.text)>35)))
        paragraph_wrap=((same_block or wrapped_tail) and not bullet and line.section==previous.section
            and line.section in ('WORK_EXPERIENCE','PROJECTS','EDUCATION','CAREER_OBJECTIVE')
            and not RANGE.search(line.text) and not RANGE.search(previous.text)
            and not is_item_header(line) and not is_item_header(previous)
            and (not re.search(r'[.!?;:]\s*$',previous.text) or previous.text.count('(')>previous.text.count(')')))
        # Preserve wrapped course titles instead of creating one certificate per line.
        skill_wrap = previous and line.section == previous.section == 'SKILLS' and len(line.text.split()) <= 2 and not re.match(r'(?i)(?:kỹ|kĩ) năng|skills?\b', line.text) and re.match(r'(?i)(?:kỹ|kĩ) năng\b', previous.text) and line.text[:1].islower()
        continuation = previous and line.section == previous.section == 'CERTIFICATIONS' and (
            same_block or line.text.startswith('(') or (not line.separated and not re.search(r'\b(?:19|20)\d{2}\b', line.text)))
        action_wrap = previous and line.section == previous.section and line.section in ('WORK_EXPERIENCE','PROJECTS') and same_block and not line.separated and line.text[:1].islower() and re.match(r'(?i)(?:phân tích|đề xuất|cải tiến|analy[sz]ed|proposed|improved)\b', previous.text)
        known_skill_wrap=False
        if (previous and known_skill_terms and previous.section==line.section
                and not line.separated and not bullet and not RANGE.search(previous.text) and not RANGE.search(line.text)
                and not is_item_header(previous) and not is_item_header(line)
                and re.fullmatch(r'[ \t]*\n[ \t]*',document.canonical_text[previous.end:line.start])
                and (not previous_block or not current_block or local_blocks)
                and (line.section in ('SKILLS','LANGUAGES') or len(previous.text)>30)):
            left=list(re.finditer(r'\S+',previous.text))[-5:]
            right=list(re.finditer(r'\S+',line.text))[:5]
            from app.services.skill_candidate_policy import technical_lookup_key
            known_skill_wrap=any(technical_lookup_key((previous.text[m.start():]+' '+line.text[:n.end()]).strip(' ,;:()')) in known_skill_terms for m in left for n in right)
        same_location = not previous_block or not current_block or local_blocks
        # 'calculation groups, model\noptimisation': a Skills list wrapped inside
        # an item. The previous line is an open comma list; this line continues it.
        list_wrap = bool(previous and line.section == previous.section == 'SKILLS' and not line.separated
            and not bullet and line.text[:1].islower() and (',' in previous.text or re.match(r'[^:\n]{1,40}:\s', previous.text)
                                                         or previous.text.count('(') > previous.text.count(')'))
            and not re.search(r'[,;:.)]\s*$', previous.text)
            and re.fullmatch(r'[ \t]*\n[ \t]*', document.canonical_text[previous.end:line.start]))
        if same_location and not line.section_start and (continuation or skill_wrap or action_wrap or paragraph_wrap or known_skill_wrap or list_wrap):
            merged[-1] = Line(previous.start, line.end, document.canonical_text[previous.start:line.end],
                              line.section, previous.separated, previous.bullet, previous.page,
                              previous.column, previous.section_start)
        else:
            merged.append(line)
    return merged


def is_item_header(line: Line) -> bool:
    text = line.text
    if line.bullet or re.match(r'\s*[-•*]', text):
        return False
    if re.match(r'(?i)(?:position|role|chức danh|vị trí|project|dự án|school|trường)\s*:', text):
        return True
    if line.section == 'WORK_EXPERIENCE':
        # A delimiter is structural only when its left side is title-shaped.
        # Dates may precede a title; work clauses containing "at" remain evidence.
        from .structural import action_sentence, implicit_position
        clean = RANGE.sub('', text).strip(' |–—-')
        if action_sentence(clean):
            return False
        split = re.search(r'(?i)\s+(?:—|–|-|\||at|tại)\s+|,\s+', clean)
        left = clean[:split.start()] if split else clean
        return implicit_position(left) or bool(split and left[:1].isupper() and len(left.split()) <= 5 and not re.search(r'[()]',left)
            and not re.search(r'[.!?;:]|\b(?:19|20)\d{2}\b|\b(?:bằng|với|with|using)\b', left, re.I)
            and not action_sentence(left))
    if line.section == 'PROJECTS':
        return bool(re.search(r'(?i)\b(?:project|dự án)\b', text) and not re.search(r'(?i)\b(?:built|developed|worked|sử dụng)\b', text))
    if line.section == 'EDUCATION':
        return bool(re.match(r'(?i)(?:trường|đại học|university|college|học viện)\b', text))
    return False


CONTINUATION_END = re.compile(r'(?i)(?:[,;/&+(]|\b(?:và|and|or|hoặc|với|with|of|của|cho|bằng|trên|from|to|the|các|những))\s*$')


def wrapped_continuation(prior: Line, line: Line, in_bullet: bool = False) -> bool:
    """A line completing the previous line's unfinished sentence is not a new item.

    in_bullet: the previous line belongs to a bullet whose sentence has not ended."""
    if line.bullet or re.match(r'\s*[-•*]', line.text) or RANGE.search(line.text):
        return False
    if prior.page is not None and line.page is not None and prior.page != line.page:
        return False
    if line.separated:
        return False  # a blank line is a paragraph/item gap, not a wrap
    from .structural import implicit_position
    title_shaped = implicit_position(line.text) and not re.search(r'[.!?;]\s*$', line.text)
    if line.text.lstrip()[:1].islower() and not title_shaped and not re.search(r'[.!?:]\s*$', prior.text):
        # '…(SRS) cho 6' + 'lập trình viên trong sprint.': a lower-case tail of an
        # unfinished sentence, even when it opens with a Vietnamese title word.
        # 'iOS Developer' is a lower-case title, not a tail.
        return True
    if implicit_position(line.text) or re.match(r'(?i)(?:công ty|company|tập đoàn|ngân hàng)\b', line.text.lstrip()):
        return False
    return bool(CONTINUATION_END.search(prior.text.rstrip()) or line.text.lstrip()[:1].islower()
        or (in_bullet and not re.search(r'[.!?:]\s*$', prior.text)))


def segment(document: ParsedDocument, heading_overrides=None, known_skill_terms=None) -> list[Item]:
    result: list[Item] = []
    column_projects: dict[int, Item] = {}
    source_lines = lines(document,heading_overrides,known_skill_terms)
    for index, line in enumerate(source_lines):
        previous = result[-1] if result else None
        if line.column is not None:
            if line.section != 'PROJECTS':
                column_projects.pop(line.column, None)
            elif line.column in column_projects:
                prior_project = column_projects[line.column]
                prior_page = prior_project.lines[-1].page
                same_run = index and source_lines[index - 1].column == line.column
                continued_page = line.bullet and prior_page is not None and line.page == prior_page + 1
                if same_run or continued_page:
                    previous = prior_project
        separate = previous is None or previous.section != line.section
        if previous and line.column is not None and previous.lines[-1].column is not None:
            separate |= previous.lines[-1].column != line.column
        if previous and not separate:
            if line.section in ('WORK_EXPERIENCE', 'PROJECTS', 'EDUCATION'):
                has_dates = any(RANGE.search(p.text) for p in previous.lines)
                has_content = len(previous.lines) > 1
                date_only = all(RANGE.fullmatch(p.text) for p in previous.lines)
                prior_header = any(is_item_header(p) for p in previous.lines)
                # PDF paragraph gaps are not job boundaries. Keep dates, company
                # and wrapped responsibilities attached to the same position.
                separate = (is_item_header(line) and not date_only and (has_dates or has_content or prior_header))
                if line.section == 'PROJECTS':
                    separate |= line.section_start or (line.page is None and line.separated and has_content and not line.bullet)
                if has_dates and not prior_header and is_item_header(line):
                    # A date + company followed by its title is still one job.
                    separate = False
                if line.section == 'EDUCATION':
                    # A school following a degree/date is part of that education.
                    # A second school or a second dated qualification starts another.
                    separate = is_item_header(line) and prior_header
                # A range without another title is not evidence of another job.
                # Date-first jobs still start at their date when a local title
                # follows (possibly after the company line).
                next_header = any(follow.section == line.section and is_item_header(follow)
                    for follow in source_lines[index+1:index+3])
                separate |= (line.section != 'PROJECTS' or not line.bullet) and has_dates and bool(RANGE.search(line.text)) and (
                    not RANGE.fullmatch(line.text) or next_header)
                if (line.section == 'PROJECTS' and not line.section_start and len(previous.lines) == 2
                        and project_title_after_role(previous.lines + [line])):
                    separate = False
                last_bullet = max((k for k, p in enumerate(previous.lines) if p.bullet or re.match(r'\s*[-•*]', p.text)), default=None)
                in_bullet = last_bullet is not None and not any(
                    re.search(r'[.!?]\s*$', p.text) for p in previous.lines[last_bullet:-1])
                if separate and line.section != 'EDUCATION' and wrapped_continuation(previous.lines[-1], line, in_bullet):
                    # 'kiểm tra trên Chrome,' + 'Firefox, Safari và Edge.' is one
                    # wrapped sentence; its comma split is not a title/company row.
                    separate = False
            else:
                prior = previous.lines[-1]
                # 'Tiếng Anh: đọc hiểu tài' / 'liệu kỹ thuật' is one wrapped entry.
                separate = not (line.section in ('LANGUAGES', 'CERTIFICATIONS') and not line.bullet
                    and not re.match(r'\s*[-•*]', line.text) and line.text.lstrip()[:1].islower()
                    and not re.search(r'[.;!?]\s*$', prior.text)
                    and (prior.page is None or line.page is None or prior.page == line.page))
        if separate:
            previous = Item(line.section, [line])
            result.append(previous)
        else:
            previous.lines.append(line)
        if line.section == 'PROJECTS' and line.column is not None:
            column_projects[line.column] = previous
    return result


def project_title_after_role(lines: list[Line]) -> Line | None:
    """A role/date row can introduce the named project immediately below it."""
    if len(lines) != 3 or lines[0].page is None or lines[2].bullet:
        return None
    from .structural import implicit_position
    role, date, title = lines
    dates = RANGE.fullmatch(date.text)
    title_range = RANGE.search(title.text)
    if not implicit_position(role.text) or dates is None or title_range is None:
        return None
    return title if dates['start'] == title_range['start'] and dates['end'].casefold() == title_range['end'].casefold() else None

