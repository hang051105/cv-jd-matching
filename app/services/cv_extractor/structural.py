"""Explicit structural fields protect company/school/contact text before scanning."""
import re

from app.domain.candidate import ExtractedProfile
from app.domain.document import ParsedDocument
from .dates import RANGE, parse_date
from .mentions import CONTACT
from .structure import Item, Line, evidence

PROFILE_LABELS = {'full_name': r'name|full name|họ tên|họ và tên', 'email': r'e-?mail',
                  'phone': r'phone|mobile|điện thoại|số điện thoại', 'address': r'address|địa chỉ',
                  'gender': r'gender|giới tính', 'date_of_birth': r'dob|date of birth|ngày sinh'}

ACTION_SENTENCE=re.compile(
    r'(?i)^\s*[-•*]?\s*(?:(?:also|successfully|actively|directly)\s+)*'
    r'(?:(?:I|we)\s+(?:(?:have|had|was|were)\s+)?)?'
    r'(?:used|using|made|implemented|developed|built|designed|worked|managed|led|created|'
    r'maintained|tested|configured|deployed|delivered|supported|performed|participated|'
    r'contributed|responsible\s+for|involved\s+in|experienced\s+(?:in|with)|'
    r'(?:strong\s+)?knowledge\s+of|proficient\s+in|'
    r'(?:đã\s+)?(?:sử dụng|phát triển|xây dựng|thiết kế|triển khai|thực hiện|tham gia|'
    r'quản lý|chịu trách nhiệm|bảo trì|kiểm thử))\b')

def action_sentence(text):
    """An unlabelled action clause is work evidence, not a job-title header."""
    if ACTION_SENTENCE.match(text):return True
    from app.services.interaction_frames import PREDICATE
    clean=RANGE.sub('',text).lstrip(' -•*')
    action=PREDICATE.search(clean)
    return bool(action and re.fullmatch(
        r'(?i)\s*(?:(?:I|we|tôi|chúng tôi)\s+)?(?:(?:have|had|am|was|learning|willing|ready|able|ability|not|never|to|đã|đang|không|chưa|có khả năng|sẵn sàng)\s+)*',
        clean[:action.start()]))

# Pure seniority grades: they qualify a role without changing what the role is.
# Lead/manager/head and intern/trainee are deliberately absent: they change the
# role, or feed the internship rule, and must stay part of the resolved title.
SENIORITY = r'(?:senior|junior|middle|mid[- ]?level|principal|fresher|sr\.?|jr\.?)'


def split_seniority(title):
    """Return (base_title, seniority) for one leading or one trailing grade.

    'Senior Frontend Developer' -> ('Frontend Developer', 'Senior');
    'Frontend Developer (Junior)' -> ('Frontend Developer', 'Junior').
    The source title is never rewritten; callers keep it as evidence."""
    text=(title or '').strip()
    match=re.fullmatch(rf'(?i)(.+?)\s*[(\[]\s*({SENIORITY})\s*[)\]]', text)
    if match is None:
        match=re.fullmatch(rf'(?i)(.+?)\s+[-–—]\s+({SENIORITY})', text)
    if match is not None:
        return match[1].strip(), match[2]
    match=re.fullmatch(rf'(?i)({SENIORITY})\s+(.+)', text)
    if match is not None and len(match[2].split())>=1:
        return match[2].strip(), match[1]
    return text, None


DEGREE_CUE = re.compile(
    # \s+ so a cue wrapped by a narrow column ('Cử\nnhân') is still a cue.
    r'(?i)(?:cử\s+nhân|kỹ\s+sư|thạc\s+sĩ|tiến\s+sĩ|cao\s+đẳng|trung\s+cấp|chuyên\s+ngành|ngành|bằng|bachelor|master|'
    r'associate|diploma|degree|major|ph\.?\s?d|b\.?\s?(?:eng|sc|a|s|tech)|m\.?\s?(?:eng|sc|a|s|ba)|mba)\b')
SCHOOL_SEPARATOR = re.compile(r'\s+[–—-]\s+|\s*\|\s*|,\s+|\s*:\s+')


def school_span_end(text):
    """End offset of the school name on a combined education row.

    Cut only at a separator whose right side opens with a degree/major cue or a
    date, so hyphenated school names ('Đại học Quốc gia - Trường ĐH Công nghệ')
    stay whole."""
    for separator in SCHOOL_SEPARATOR.finditer(text):
        rest = text[separator.end():]
        if DEGREE_CUE.match(rest) or RANGE.match(rest) or re.match(r'(?:19|20)\d{2}\b', rest):
            return separator.start()
    return len(text)


def company_name(text):
    """'Công ty X | 02/2022 – Hiện tại' → 'Công ty X'. The dates stay in the item
    text for the date parser; only the company field drops them."""
    match = RANGE.search(text)
    name = text[:match.start()] if match else text
    return name.strip().rstrip(' |–—-,•*').strip() or None


BULLET_ROLE_LEAD = re.compile(
    r'(?i)^\s*(?:(?:worked|served|employed|working|engaged|hired|acted|operated|functioned|functions|[a-z]+ed(?:\s+[a-z]+ly)?)\s+as'
    r'|(?:completed|performed|handled)\s+(?:tasks|duties|work|responsibilities)\s+as'
    r'|(?:prior|previous|past|earlier)\s+(?:work\s+)?experience\s+as|experience\s+as)\s+(?:an?\s+|the\s+)?')


LIST_MARKER = re.compile(r'^\s*(?:[-•*]+\s*|\d{1,2}[.)]\s+)*(?:\*\*)?')
# Prose lead-in before a held title: 'In my previous job as a', '2 years as a',
# 'Held the position of'. The lead-in has a lowercase word; a title has none.
TITLE_LEAD = re.compile(r'^(?P<lead>.{0,80}?)\b(?P<cue>as|position\s+of|role\s+of)\s+(?:an?\s+|the\s+)?(?=\S)', re.I)


def clean_title(title, brackets=False):
    # Return the held-title substring of a raw position: list markers, a prose
    # lead-in, empty or trailing brackets and markup removed. Never rewrites words.
    if not title:
        return title
    text = LIST_MARKER.sub('', title)
    lead = TITLE_LEAD.match(text)
    if lead and (lead['cue'].casefold() != 'as' or re.search(r'(?<![\w.])[a-z][a-z]+\b', lead['lead'] + ' ')) and text[lead.end():][:1].isupper():
        text = text[lead.end():]
    for _ in range(3):
        # A bracketed grade ('Frontend Developer (Junior)') stays part of the title.
        # A header title keeps its own brackets ('Thực tập sinh Web (bán thời gian)');
        # a dated bullet line drops trailing contract/location notes.
        trailing = (rf'|\s*\((?!(?i:\s*{SENIORITY}\s*\)))[^()]*\)\s*$' if brackets else
                    r'|\s*\((?:[A-Z][A-Z0-9&.+#]{1,6}|[^()]*\d{4}[^()]*)\)\s*$')
        text = re.sub(rf'\s*\(\s*\)\s*${trailing}|\*\*|[\s,:;.–—-]+$', '', text).strip()
    return text or title


def structural_title(head):
    # A short capitalised phrase standing alone before a dated bracket or colon.
    words = head.split()
    if not 1 <= len(words) <= 8 or not head[:1].isupper() or re.search(r'[.;!?]\s', head):
        return None
    if re.search(r'(?i)\b(?:corporation|corp|inc|ltd|llc|company|group|solutions|technologies|university|college)\b\.?$', head):
        return None  # an employer name, not a held title
    if action_sentence(head) or re.search(r'(?i)\sas\s', head) or re.match(r'(?i)^(?:in|on|at|for|during|since|from|with|my|our|i|we|he|she|they)\b', head):
        return None
    return head


def bullet_title(text, known_roles=()):
    """Title of a one-line dated work entry ('<title> (2018 - 2020): …',
    '<title> – 2022 - 2023. …', 'Worked as a <title> (2017 - 2019).').

    Only a title-shaped phrase directly before the date range qualifies; plain
    responsibility prose with a date never becomes a position."""
    match = RANGE.search(text)
    if match is None:
        return None
    text = LIST_MARKER.sub('', text)
    match = RANGE.search(text)
    first = RANGE.match(text.strip())
    if first:
        # '2017 - 2020: Actuary, Continental Insurance'
        rest = re.match(r'\s*[:–—-]\s*([^,|(]+)', text.strip()[first.end():])
        candidate = rest and rest[1].strip(' .')
        return candidate if candidate and structural_title(candidate) else None
    # 'Worked from 2016 to 2020 as <Title>.' / 'Served a year (2015 - 2016) as a <Title>.'
    after = re.match(r'\s*[)\]]?\s*,?\s*as\s+(?:an?\s+|the\s+)?(?=[A-Z])', text[match.end():])
    if after:
        tail = text[match.end() + after.end():]
        tail = re.split(r'[.;:(]|,\s|\s+(?:where|while|when|at|for|with|handling|managing)\s', tail)[0].strip()
        return tail if tail and structural_title(tail) else None
    opening = re.search(r'[(\[]\s*(?:[^()\[\]]*?[-–—,]\s*)?$', text[:match.start()])
    dated_bracket = opening is not None or re.search(r'(?::|,|\s[-–—])\s*$', text[:match.start()]) is not None
    head = re.sub(r'(?i)[\s(\[,–—:-]+$|\s+(?:from|between|since|during|in)$', '', text[:match.start()].strip(' -•*	'))
    head = re.sub(r'(?i)[\s(\[,–—:-]+$', '', head)
    # '<Title> maintained from (2010 - 2015)', '<Title> operating from 2008 - 2009'
    head = re.sub(r'(?i)\s+(?:from|between|since|during|in)$', '', head)
    if re.search(r'\s(?:[a-z]+ed|[a-z]+ing)\s+(?:from|between|since|during|in)\s*[(\[]?\s*$', text[:match.start()]):
        head = re.sub(r'\s+(?:[a-z]+ed|[a-z]+ing)$', '', head)
    if opening is not None and not re.search(r'(?i)\s(?:from|between|since|during|in)\s*$', text[:opening.start()]):
        # '<Title> (Company Name - 2017 - 2020)': the bracket holds the employer.
        head = text[:opening.start()].strip(' -•*\t')
    lead = BULLET_ROLE_LEAD.match(head)
    if lead:
        head = head[lead.end():]
    else:
        prose = TITLE_LEAD.match(head)
        if prose and (prose['cue'].casefold() != 'as' or re.search(r'(?<![\w.])[a-z][a-z]+\b', prose['lead'] + ' ')) and head[prose.end():][:1].isupper():
            head, lead = head[prose.end():], prose
        elif action_sentence(head):
            return None
    head = clean_title(head, brackets=True)
    title = re.split(r'\s+[-–—]\s+|\s*\|\s*|,\s+|\s+at\s+', head)[0].strip(' .')
    if title and len(title.split()) <= 8 and title[:1].isupper() and implicit_position(title, known_roles):
        return title
    # '<Occupation> (2014 - 2015)': a short capitalised phrase alone before a
    # dated bracket is the held title even without a familiar role noun.
    whole = re.split(r'\s*\|\s*|,\s+|\s+at\s+', head)[0].strip(' .')
    if (dated_bracket or lead) and structural_title(whole):
        return whole
    return None


def implicit_position(text,known_roles=()):
    """A title-shaped first line may be inferred; arbitrary first prose may not."""
    clean=RANGE.sub('',text).strip(' |–—-•*')
    clean=re.sub(r'\(\s*\)\s*$', '', clean).rstrip()
    base,grade=split_seniority(clean)
    if grade and clean.endswith((')',']')):
        clean=base  # 'Frontend Developer (Junior)' is title-shaped like its base.
    clean=re.sub(r'\s*\([A-Z]{2,6}\)\s*$', '', clean).rstrip()
    clean=re.sub(r'(?i)\s*\(?\b(?:freelance|contract(?:or)?|full[- ]?time|part[- ]?time)\)?\s*$','',clean).rstrip()
    from app.services.taxonomy_normalization import normalize_taxonomy_text
    if normalize_taxonomy_text(clean) in known_roles:return True
    return bool((re.search(r'(?i)\b(?:engineer|developer|analyst|consultant|architect|manager|lead|leader|member|intern|trainee|specialist|coordinator|teacher|programmer|scientist|researcher|fellow|director|officer|owner|trainer|recruiter|administrator|supervisor|technician|representative|assistant|accountant|estimators?|maker|operator|nurse|educator|instructor|professor|lecturer|tutor|designer|writer|editor|artist|physician|pathologist|pharmacist|therapist|counselor|auditor|planner|strategist|clerk|librarian|attorney|lawyer|advisor|adviser|executive|president|receptionist|secretary|bookkeeper|cashier|chef|mechanic|electrician|kỹ sư|lập trình viên|chuyên viên|thực tập sinh)\s*$',clean)
        or re.match(r'(?i)^(?:chuyên viên|nhân viên|kỹ sư|lập trình viên|thực tập sinh|trưởng phòng|giám đốc)\b',clean))
        and not action_sentence(clean) and len(clean.split())<=12 and clean.count(',')<2)


def profile_line(document: ParsedDocument, document_id: str, line: Line, profile: ExtractedProfile) -> bool:
    handled = False
    for field, pattern in PROFILE_LABELS.items():
        match = re.match(rf'(?i)\s*(?:{pattern})\s*:\s*(.+)', line.text)
        if match:
            value = parse_date(match[1]) if field == 'date_of_birth' else match[1].strip()
            if getattr(profile, field) is None:
                setattr(profile, field, value)
            handled = True
    for match in CONTACT.finditer(line.text):
        raw = match.group().rstrip('.,;)')
        if '@' in raw and not profile.email:
            profile.email = raw
        elif '@' not in raw and raw not in profile.links:
            profile.links.append(raw)
        handled = True
    if handled:
        profile.evidence.append(evidence(document, document_id, line.start, line.end, line.section, 'profile'))
    # Inline URL spans can coexist with genuine work evidence; only full contact
    # lines and labeled personal fields are suppressed by the caller.
    return bool(re.match(r'(?i)\s*(?:' + '|'.join(PROFILE_LABELS.values()) + r')\s*:', line.text)) or line.section == 'CONTACT' or bool(CONTACT.fullmatch(line.text.strip()))


def structural_fields(item: Item,known_roles=()) -> tuple[str | None, str | None, str | None, dict[int, list[tuple[int, int]]], set[int]]:
    company, school, position = None, None, None
    blocked: dict[int, list[tuple[int, int]]] = {}
    headers: set[int] = set()
    first_content = next((i for i, line in enumerate(item.lines) if not RANGE.fullmatch(line.text)), None)
    for i, line in enumerate(item.lines):
        text = line.text
        if item.section == 'WORK_EXPERIENCE':
            label = re.match(r'(?i)\s*(?:company|công ty|employer)\s*:\s*(.+)', text)
            if label or re.match(r'(?i)^(?:công ty|trung tâm|viện nghiên cứu|research (?:center|institute))\s+(?!:)', text):
                company = company_name(label[1] if label else text) if company is None else company
                blocked[i] = [(0, len(text))]
                continue
            if position and company is None and re.fullmatch(r'[\w &.()-]+(?:Technologies|Technology|Digital|Studio|Solutions|Corporation|Company|Inc\.?|Ltd\.?)', text, re.I):
                company, blocked[i] = company_name(text), [(0, len(text))]
                continue
            date_prefix = RANGE.match(text)
            split_start = date_prefix.end() if date_prefix else 0
            split = re.compile(r'(?i)\s+(?:—|–|-|\||at|tại)\s+|,\s+').search(text, split_start)
            if i == first_content and split and not RANGE.fullmatch(text) and not action_sentence(text) and implicit_position(text[:split.start()],known_roles):
                left, right = text[:split.start()], text[split.end():]
                cut = RANGE.search(right)
                right = right[:cut.start()].rstrip(' |–—-') if cut else right.split('|')[0].strip()
                right = re.sub(r'(?i)\s*\((?:freelance|contract(?:or)?|full[- ]time|part[- ]time)\)\s*$', '', right).strip()
                position, company = RANGE.sub('', left).strip(' |–—-•*'), right or None
                blocked[i] = [(split.end(), len(text))]
                headers.add(i)
            elif re.match(r'(?i)(?:position|role|chức danh|vị trí)\s*:', text):
                position = text.split(':', 1)[1].strip()
                headers.add(i)
            elif i == first_content and not action_sentence(text) and re.search(r'(?i)\b(?:solutions|corporation|company|inc|ltd)\b', text):
                company, blocked[i] = company_name(text), [(0, len(text))]
            elif ((i == first_content or (company and position is None)) and not RANGE.fullmatch(text)
                    and not text.lstrip().startswith(('-', '•')) and not action_sentence(text)
                    and implicit_position(text,known_roles)
                    and not re.match(r'^[^:]{1,40}:',text)):
                position = RANGE.sub('', text).strip(' |–—-') or None
                headers.add(i)
            elif i == first_content and position is None and (title := bullet_title(text, known_roles)):
                # 'Worked as a Cloud Security Architect - AWS (2017 - 2019).' /
                # 'Agile Business Analyst (2018 - 2020): …': the title is the
                # position; the rest of the line stays work evidence.
                position = title
                blocked[i] = blocked.get(i, []) + [(text.find(title), text.find(title) + len(title))]
        if item.section == 'EDUCATION':
            if re.match(r'(?i)(?:school|trường)\s*:', text):
                school = text.split(':', 1)[1].strip()
                blocked[i] = [(0, len(text))]
            elif re.match(r'(?i)(?:trường|đại học|university|college|học viện)\b\s+\S', text):
                # 'Trường X – Cử nhân Ngành | 2020 – 2024': only the school span is
                # protected; the degree/major remainder stays visible to the scanner.
                cut = school_span_end(text)
                school = text[:cut].strip(' |–—-,') or None
                blocked[i] = [(0, cut)]
                follow = item.lines[i + 1] if i + 1 < len(item.lines) and school is not None and cut == len(text) else None
                if follow is not None and not follow.bullet and not DEGREE_CUE.match(follow.text.lstrip(' –—-|')):
                    # Narrow columns wrap 'Đại học Công nghệ Hà' / 'Thành – Cử nhân …'.
                    # Join only when the next row ends the name at a degree/date cue.
                    tail = school_span_end(follow.text)
                    if 0 < tail < len(follow.text):
                        school = f'{school} {follow.text[:tail].strip()}'
                        blocked[i + 1] = [(0, tail)]
    if position:
        position=re.sub(r'(?i)\s+\(?(?:full[- ]?time|part[- ]?time)\)?\s*$','',position).rstrip()
    return company, school, clean_title(position) if item.section == 'WORK_EXPERIENCE' else position, blocked, headers
