"""Source spans, section context and conservative clause segmentation."""
import re
from dataclasses import dataclass
from hashlib import sha256

from app.domain.document import ParsedDocument
from app.domain.evidence import Evidence
from app.domain.requirement import Requiredness
from app.services.taxonomy_service import normalize_term

from .relations import ONE_OF

EXTRACTOR_VERSION = 'jd-extractor-3.30.21'

# Headings are structural context, never requirements by themselves. Keep these
# patterns deliberately conservative: exact/normalized full-line matches only.
HEADINGS = (
    ('benefits', r'đãi ngộ và quyền lợi(?: (?:cho|dành cho) [^:;.!?\n]{1,80})?'),
    ('requirements', r'(?:kinh nghiệm làm việc|kiến thức|kĩ năng)'),
    ('information', r'working place and hours'),
    ('requirements', r'(?:bachelor(?:[’\x27]s)? degree|working experience|years of experience|minimum educational level|required skill|trình độ)'),
    ('requirements', r'(?:trình độ học vấn\s*/\s*education|kinh nghiệm\s*/\s*experience|kỹ năng\s*/\s*skills|ngoại ngữ\s*/\s*foreign language)'),
    ('requirements', r'(?:kỹ năng\s*&\s*kinh nghiệm|trình độ chuyên môn)'),
    ('requirements', r'(?:skills\s*/\s*competency specification|competency\s*/\s*skill requirements|education qualifications\s*/\s*experience requirements)'),
    ('soft_skills', r'behaviour skills'),
    ('requirements', r'languages'),
    ('requirements', r'(?:trình độ học vấn|kiến thức chuyên môn)'),
    ('technical_skills', r'knowledge\s*/\s*skills'),
    ('requirements', r"(?:.*\bmust have the following key skills|here['’]s what we['’]d love to see|here is what we would love to see)"),
    ('preferred', r'(?:bonus points if you have(?:\s*\(optional\))?|it would be a bonus if you had some or all the following)'),
    ('benefits', r"(?:đãi ngộ|here['’]s why you['’]ll love being part of our team|các chế độ khác)"),
    ('requirements', r'(?:education|experience)'),
    ('requirements', r'(?:must[- ]have|kinh nghiệm|a qualified applicant will have)'),
    ('technical_skills', r'(?:công nghệ sử dụng|công nghệ yêu cầu)'),
    ('preferred', r'(?:ưu tiên ứng viên|nice[- ]to[- ]have\s*\(plus\))'),
    ('benefits', r'(?:tại sao bạn yêu thích làm việc tại đây|tại sao bạn sẽ yêu thích làm việc tại đây)'),
    ('requirements', r'(?:your skills and experience|your skills & experience|skills and experience|what you are good at|yêu cầu kỹ năng)'),
    ('benefits', r"(?:why you['’]ll love working here|top \d+ reasons to join us)"),
    ('requirements', r'(?:required skills(?: and expertise)?|core competencies|your profile|candidate profile|the right fit|what sets you apart|what we value)'),
    ('benefits', r"(?:what we offer|our offer|what['’]s (?:on offer|in it for you))"),
    ('requirements', r"(?:who we['’]re (?:looking for|seeking|excited to meet)|your (?:attributes|background & what you bring)|core contributions and qualifications)"),
    ('requirements', r"(?:what you (?:bring(?: to the table)?|offer)|what we (?:seek|look for|need from you|expect from you)|what we['’]re (?:looking for|seeking)|you (?:will bring|bring)|your (?:background(?: and skills)?|credentials(?: & experience)?|experience should include)|(?:begin with )?your expertise|(?:the )?ideal (?:candidate|profile)|candidate essentials|essential (?:profile|qualities)|key skills & experience|what we value in you)"),
    ('benefits', r"(?:(?:.*\b)?(?:perks|benefits)(?:\b.*)?|what we offer|our offer|what['’]s (?:on offer|in it for you))"),
    ('responsibilities', r"(?:your (?:role(?: & impact)?|mission|day-to-day)|key responsibilities(?: & expectations)?|what (?:the role (?:entails|involves)|you['’]ll (?:do|contribute|dive into))|you will(?: be tasked with)?|you['’]ll be responsible for)"),
    ('requirements', r'(?:required experience|experience requirements)'),
    ('description', r'(?:job title|job summary)'),
    ('requirements', r"(?:who you are|what we['’]re looking for|what you['’]ll bring|bạn là ai|chúng tôi tìm kiếm|yêu cầu về kỹ năng)"),
    ('responsibilities', r"(?:what you['’]ll do|bạn sẽ làm gì)"),
    ('technical_skills', r'(?:kỹ năng(?: chuyên môn)?|kĩ năng chuyên môn|technical skills|skills|tech stack)'),
    ('requirements', r'additional skills'),
    ('soft_skills', r'(?:kỹ năng mềm|kĩ năng mềm|soft skills)'),
    ('certification_requirements', r'(?:chứng chỉ|certifications)'),
    ('requirements', r'(?:bắt buộc|mandatory|essential)(?:\s+(?:skills|requirements|qualifications))?'),
    ('preferred', r'(?:ưu tiên[^:;.!?]*\bsau|preferred[^:;.!?]*\bfollowing)\s*:?'),
    ('preferred', r'(?:nice[- ]to[- ]have(?: tools)?(?:\s*/\s*preferred)?|preferred(?: qualifications| skills)?|ưu tiên|điểm cộng|kỹ năng nên có)'),
    ('industry_requirements', r'(?:kiến thức ngành|lĩnh vực ưu tiên|ngành nghề ưu tiên)'),
    ('requirements', r'(?:requirements|qualifications|required skills|job requirements|candidate requirements|candidate qualifications|yêu cầu(?: công việc| ứng viên| tuyển dụng)?|điều kiện ứng tuyển|kỹ năng cần có|kỹ năng chuyên môn|kĩ năng chuyên môn|kỹ năng mềm|kĩ năng mềm|technical skills|soft skills|chứng chỉ|certifications|học vấn|education requirements)'),
    # 21/11/2026: 'Trách nhiệm chính' / 'Nhiệm vụ chính' (main duties) head the duty list.
    ('responsibilities', r'(?:responsibilities|duties|job responsibilities|job description|trách nhiệm(?: công việc)?(?: chính)?|nhiệm vụ(?: công việc)?(?: chính)?|mô tả công việc)'),
    ('benefits', r'(?:benefits|quyền lợi(?: ứng viên| được hưởng)?|chế độ đãi ngộ|phúc lợi)'),
    ('information', r'(?:thông tin|mô hình làm việc|địa điểm và thời gian|địa điểm làm việc|thời gian làm việc|cách thức ứng tuyển|work location|working time|location and time|application method)'),
    ('description', r'(?:about us|about the company|company overview|description|giới thiệu(?: công ty)?|về chúng tôi)'),
)

SECTION_REQUIREDNESS = {
    'technical_skills': Requiredness.REQUIRED,
    'soft_skills': Requiredness.REQUIRED,
    'certification_requirements': Requiredness.REQUIRED,
    'requirements': Requiredness.REQUIRED,
    'industry_requirements': Requiredness.REQUIRED,
    'preferred': Requiredness.PREFERRED,
    'responsibilities': Requiredness.RESPONSIBILITY,
}
NON_ACTIVE_SECTIONS = {'responsibilities', 'benefits', 'description', 'information', 'application_instructions'}


def stable_id(prefix: str, *parts: object) -> str:
    # Length-delimited parts avoid ambiguous concatenations and do not depend on process hash seeds.
    payload = ''.join(f'{len(str(p))}:{p}' for p in parts)
    return prefix + '_' + sha256(payload.encode('utf-8')).hexdigest()[:24]


@dataclass(frozen=True)
class ClauseSpan:
    start: int
    end: int
    section: str
    scope: str | None = None


def scope_heading(text):
    value=text.strip(' #*:：-–').casefold()
    match=re.fullmatch(r'for\s+(?:(both)\s+)?(manual|automation)(?:\s*(?:&|and|/)\s*(manual|automation))?\s+testers?',value)
    if not match:return None
    return 'common' if match[1] or match[3] else match[2]


def section_name(value: str) -> str | None:
    value = normalize_term(value).strip(' _#*:：-–.•●▪■⁃−✓✔⭐')
    # Common numbered headings such as "1. Yêu cầu ứng viên".
    value = re.sub(r'^\s*(?:\d+|[ivx]+)[.)/-]\s*', '', value, flags=re.I)
    # 21/11/2026: 'ƯU TIÊN (NICE TO HAVE)' glosses one heading with another of the
    # same section; both halves must name that section.
    gloss = re.fullmatch(r'(.+?)\s*\(([^()]+)\)', value)
    if gloss:
        head, note = section_name(gloss[1]), section_name(gloss[2])
        if head is not None and head == note:
            return head
    for name, pattern in HEADINGS:
        if re.fullmatch(pattern, value):
            if '.*' in pattern and (len(value)>160 or len(value.split())>18
                    or re.search(r'[;:•·●▪⁃−✓✔⭐]|[.!?]\s+\w',value)):
                continue
            return name
    from .editorial_headings import editorial_section
    return editorial_section(value)


def source_layout_lines(text, *, field_names=None):
    """Recover inline heading/bullet boundaries without rewriting source offsets.

    Only flattened paragraphs with bullets or multiple editorial headings are
    split. Only recognized section labels change context; ordinary source
    fields retain the established scope and their typed objects.
    """
    offset = 0
    for raw in text.splitlines(keepends=True):
        whole_heading = section_name(raw)
        if whole_heading == 'preferred' and not re.search(r'[\[\].!?;]|:(?=\s*\S)', raw.strip().rstrip(':：')):
            yield offset, raw, whole_heading
            offset += len(raw)
            continue
        numbered = list(re.finditer(r'(?<!\S)(\d+)[.)/]\s+(?=[A-ZÀ-Ỹ])', raw))
        if (len(numbered)>1 and numbered[0].start()==len(raw)-len(raw.lstrip())
                and numbered[0][1]=='1' and all(int(b[1]) in {int(a[1]),int(a[1])+1} for a,b in zip(numbered,numbered[1:]))):
            points=[m.start() for m in numbered]+[len(raw)]
            for a,b in zip(points,points[1:]):
                # A numbered field may itself contain flattened skill bullets.
                # Recover its internal layout as well, retaining original offsets
                # and a boundary between neighboring numbered fields.
                for index,(inner_offset,inner_text,inner_heading) in enumerate(source_layout_lines(raw[a:b],field_names=field_names)):
                    yield offset+a+inner_offset,inner_text,inner_heading or ('field_boundary' if index==0 else None)
            offset+=len(raw)
            continue
        # Explicit fields in an otherwise flattened qualification paragraph.
        # Address tails may contain periods and numbered sites; keep their
        # information scope through those sentence boundaries.
        field_matches = list(re.finditer(
            r'(?i)(?<!\w)(?:không yêu cầu kinh nghiệm\b|làm việc tại\s+(?!vị trí\b|các vị trí\b|những vị trí\b)|địa chỉ nơi làm việc\s*:|'
            r'có thể tăng ca đáp ứng tiến độ công việc\b|có thể đi công trình\s*\(nếu có\)|chịu khó,\s*siêng năng\b|'
            r'có tinh thần trách nhiệm\b|ưu tiên có bằng lái xe\b|trình độ từ trung cấp\b)', raw))
        field_matches = [m for m in field_matches if m.start() > 0
                         and raw[:m.start()].count('(') == raw[:m.start()].count(')')
                         and not (re.match(r'(?i)làm việc tại',m.group())
                                  and re.search(r'(?i)kinh nghiệm\s*$',raw[:m.start()])
                                  and not re.search(r'(?i)không (?:yêu cầu|cần) kinh nghiệm\s*$',raw[:m.start()]))]
        if field_matches and re.match(r'(?i)^\s*(?:tốt nghiệp|trình độ|làm việc theo chế độ)\b', raw):
            points = [0, *[m.start() for m in field_matches], len(raw)]
            locations = {m.start() for m in field_matches if re.match(r'(?i)(?:làm việc tại|địa chỉ nơi làm việc)', m.group())}
            for a, b in zip(points, points[1:]):
                yield offset+a, raw[a:b], ('resume_information' if a in locations else 'field_boundary') if a else None
            offset += len(raw)
            continue
        # Flattened operational fields often omit every bullet/newline. Cut at
        # explicit candidate cues before a metadata prefix can consume them.
        operational = re.match(r'(?i)^\s*(?:[+•*-]\s*)?(?:\d+[.)/]\s*)?(?:giới tính|gender|tuổi|độ tuổi|có\s+(?:laptop|máy tính)|lương\s*:|mức lương|sẵn sàng đi công tác|làm việc (?:tại|theo)|địa điểm làm việc|khu vực gần công ty)', raw)
        if operational and not re.search('[•●▪⁃−✓✔]',raw) and len(re.findall(r'(?<!\S)\+\s+(?=[A-ZÀ-Ỹ])',raw))<2:
            cue = r'(?i)(?<!\w)(?:(?:tối thiểu\s+)?tốt nghiệp\b|có bằng tốt nghiệp\b|trình độ(?: chuyên môn| học vấn)?\s*:|có kinh nghiệm\b|(?<!có )kinh nghiệm\s*:?\s*(?:từ\s+|trên\s+)?\d|có\s+\d+\s+năm\b|có (?:kỹ năng|khả năng(?! đi công tác)|ít nhất|tối thiểu)\b|ưu tiên\s+(?:ứng viên|có|biết)\b)'
            cue = cue[:-1] + r'|thông thạo\b|thành thạo\b|có kiến thức\b|có bằng\b|biết\b|bắt buộc\b|từ\s+\d+\s+năm\b|ứng viên\s+(?=có\b)|sinh viên\b)'
            cuts = [m.start() for m in re.finditer(cue, raw) if m.start() > operational.end()
                    and raw[:m.start()].count('(') == raw[:m.start()].count(')')
                    and not re.search(r'(?i)(?:ưu tiên(?:\s+ứng viên)?|chưa|không|đã|từng|sinh viên[^.!?]{0,60}hoặc)\s*$', raw[:m.start()])]
            if cuts:
                # Resume once, then preserve the complete requirement tail.
                # Scanning every cue split "chưa có kinh nghiệm" and destroyed
                # condition/negation scope inside the resumed paragraph.
                points = [0, cuts[0], len(raw)]
                for a, b in zip(points, points[1:]):
                    # Salary is normally a benefits stop; an explicit criterion
                    # in the same flattened source line resumes requirements.
                    forced = ('resume_requirements' if re.match(r'(?i)^\s*(?:lương|mức lương)', raw) else 'field_boundary') if a else None
                    if a:
                        for inner_offset,inner_text,inner_heading in source_layout_lines(raw[a:b],field_names=field_names):
                            yield offset+a+inner_offset,inner_text,inner_heading or (forced if inner_offset==0 else None)
                    else:
                        yield offset+a, raw[a:b], forced
                offset += len(raw)
                continue
        # Recover attached bullets and non-ASCII applicant cues without
        # activating the editorial-heading parser on the preceding sentence.
        # In particular, '1 năm kinh nghiệm - Ưu tiên ...' must not reinterpret
        # 'kinh nghiệm -' as a heading and detach the duration from its noun.
        recovered=list(re.finditer(r'\s[-–](?=(?i:có (?:kiến thức|khả năng|kinh nghiệm)|thành thạo|ưu tiên)\b)|\s[-–]\s+(?=Ưu tiên\b)',raw))
        if not recovered:
            from .eligibility_policy import ignored_eligibility
            recovered=[m for m in re.finditer(r'\s[-–]\s+(?=Có kiến thức\b)',raw)
                       if ignored_eligibility(raw[:m.start()])]
        recovered=[m for m in recovered if raw[:m.start()].count('(')==raw[:m.start()].count(')')]
        if recovered:
            # Preserve the other original bullets/headings too: recovering one
            # new boundary must not flatten everything preceding it again.
            from .source_frames import certificate_level_boundary
            classical=[m for m in re.finditer(r'\s[-–]\s+(?=[A-Z])',raw)
                       if raw[:m.start()].count('(')==raw[:m.start()].count(')')
                       and not certificate_level_boundary(raw,m.start(),m.end())]
            points=sorted({0,*[m.start()+1 for m in recovered+classical],len(raw)})
            for a,b in zip(points,points[1:]):
                for inner_offset,inner_text,inner_heading in source_layout_lines(raw[a:b],field_names=field_names):
                    yield offset+a+inner_offset,inner_text,inner_heading or ('field_boundary' if a and inner_offset==0 else None)
            offset+=len(raw)
            continue
        # An explicit language exemption and a positive language preference
        # have separate scopes. Keep the former as source metadata.
        exemption=re.match(r'(?i)^\s*ngoại ngữ\s*:\s*không yêu cầu\s*[,;]\s*(?=có\s+tiếng\b)',raw)
        if exemption:
            yield offset,raw[:exemption.end()],None
            yield offset+exemption.end(),raw[exemption.end():],'field_boundary'
            offset+=len(raw)
            continue
        from .editorial_headings import outside_source_positions
        outside=outside_source_positions(raw)
        headings = [m for m in re.finditer(r"(?=(?<![\w/+-])(?P<label>[A-Z][A-Za-z0-9/’'-]*(?:[ \t]+(?:[A-Za-z][A-Za-z0-9/’'-]*|&)){0,3}):(?=\s|$))", raw)
                    if m.start('label') in outside
                    and (section_name(m['label']) or not re.match(
                        r'(?i)(?:have|has|experience|proficient|proficiency|ability|able|knowledge of|understanding|understand|familiar|at least|minimum|must|required|good at|strong knowledge)\b',m['label'])
                        and not re.search(r'(?i)\b(?:in|of|with|to|and|or)\b',m['label']))]
        headings=[m for m in headings if section_name(m['label']) or not (
            re.search(r'[&/]\s*$',raw[:m.start('label')])
            or re.search(r'[À-Ỹà-ỹĐđ]',re.split(r'[.!?\n•·●▪⁃−✓✔⭐]',raw[:m.start('label')])[-1]))]
        # A source heading may follow a bullet lacking its final full stop.
        # Recognize established heading syntax rather than requiring that stop.
        named = []
        from .editorial_headings import LABELS, applicant_value_proposition
        for label in re.finditer(r'(?i)(?<!\w)your value proposition\s*:', raw):
            if label.start() in outside and applicant_value_proposition(raw[label.end():]):
                named.append((label.start(), label.end(), 'requirements'))
        for section, pattern in (*HEADINGS, *LABELS):
            # A preferred cue inside a bullet modifies that condition only;
            # it must not change the structural scope of following bullets.
            if '.*' in pattern:
                continue
            for match in re.finditer(r'(?<!\w)(?P<label>'+pattern+r')(?=\s*(?::|[•·●▪⁃−✓✔⭐]|[-–]\s|>))', raw, re.I):
                if match.start() not in outside:continue
                if section=='preferred' and (not re.match(r'(?i)(?:preferred|nice[- ]to[- ]have|desirable|desired)\s+(?:skills?|qualifications?|knowledge)',match['label'])
                        or re.search(r'[•·●▪⁃−✓✔⭐+*-]\s*$',raw[:match.start()])):
                    continue
                # A generic label can be a suffix of a real object field
                # ("AI knowledge", "Communication Skills"). Do not sever
                # that object from the context needed to type/normalize it.
                experience_field=(match['label']=='Experience' and re.match(r'\s*:\s*\d',raw[match.end():]))
                if (not experience_field and (match['label'].casefold() in {'knowledge','skills','skill','education','experience'}
                     or match['label'][0].islower())
                        and re.search(r'[\w-]\s*$',raw[:match.start()])):
                    continue
                if match['label'] == 'experience' and match.start() and re.search(r'\w\s+$',raw[:match.start()]):
                    continue
                end = match.end()
                colon = re.match(r'\s*:', raw[end:])
                if colon:
                    end += colon.end()
                named.append((match.start(), end, section))
        # A flattened source can omit the colon and newline after a strong
        # editorial label. Require its original title case and a new capitalized
        # field; a lowercase noun phrase or parenthetical example is not a header.
        bare = []
        strong_labels=(
            ('requirements', r'(?:Job|Candidate|Key|Core|Essential) Requirements?|Required Qualifications(?: and Skills)?'),
            ('preferred', r'Preferred (?:Qualifications|Skills)'),
            ('responsibilities', r'Job Description|Job Responsibilities'),
            ('benefits', r'Compensation\s*&\s*Benefits'),
        )
        for section, pattern in strong_labels:
            for match in re.finditer(r'(?<!\w)(?P<label>'+pattern+r')(?=\s+(?:[A-Z0-9]|[^\w\s]))',raw,re.I):
                label=match['label']
                if match.start() not in outside:continue
                if not label[0].isupper():continue
                if not re.match(r'\s+(?:[A-Z0-9]|[^\w\s])',raw[match.end():]):continue
                bare.append((match.start(),match.end(),section))
        for match in re.finditer(
                r'(?i)(?<!\w)(?P<label>Yêu cầu(?: ứng viên| công việc| tuyển dụng)?)'
                r'(?=\s+(?:Tư duy|Có\s+(?:khả năng|kỹ năng|kĩ năng|kinh nghiệm|kiến thức)|'
                r'Thành thạo|Tốt nghiệp|Nắm vững|Tối thiểu|Ít nhất)\b)', raw):
            prefix = raw[:match.start()].rstrip()
            if (match.start() in outside and match['label'][0].isupper()
                    and (not prefix or prefix[-1] in '.!?;:•·●▪⁃−✓✔⭐')):
                bare.append((match.start(), match.end(), 'requirements'))
        for match in re.finditer(
            r'(?<!\w)(?P<label>Quyền lợi(?: ứng viên| được hưởng)?|Chế độ đãi ngộ|'
            r'Thời gian, địa điểm làm việc|Địa điểm và thời gian làm việc)'
            r'(?=\s+[A-ZĐÀ-Ỹ0-9])', raw
        ):
            if raw[:match.start()].count('(') != raw[:match.start()].count(')'):continue
            section = 'benefits' if match['label'].startswith(('Quyền lợi', 'Chế độ')) else 'information'
            bare.append((match.start(), match.end(), section))
        named.extend(bare)
        # Questions and explicit employer offers also delimit flattened source
        # paragraphs. A question requires an actual following employer offer;
        # quoted examples are excluded by the same top-level source guard.
        from .editorial_headings import employer_question
        for question in re.finditer(r'(?<!\w)Why\s+[^:;.!?\n]{1,60}\?',raw):
            if question.start() in outside and employer_question(question.group(),raw[question.end():question.end()+700]):
                named.append((question.start(),question.end(),'benefits'))
        for offer in re.finditer(r'(?i)(?<!\w)In return,?\s+we\s+(?:offer|provide)\b',raw):
            if offer.start() in outside and is_offered_benefit(raw[offer.start():]):
                named.append((offer.start(),offer.end(),'benefits'))
        from .editorial_headings import application_instruction_spans
        named.extend((a,b,'application_instructions') for a,b in application_instruction_spans(raw))
        dash_bullets = list(re.finditer(r'\s[-–]\s+(?=[A-Z])', raw))
        from .source_frames import certificate_level_boundary
        dash_bullets=[m for m in dash_bullets if not certificate_level_boundary(raw,m.start(),m.end())]
        # A product followed by its descriptive category is not a list bullet.
        dash_bullets = [m for m in dash_bullets if not re.match(r'(?i)\s*[-–]\s+Cloud data warehouse platform\b',m.group()+raw[m.end():])]
        named.extend((m.start(),m.end(),'preferred') for m in re.finditer(r'(?i)(?<!\w)nice[- ]to[- ]have\s*:(?=\s*[-–])',raw))
        # Square-bracket editorial labels are layout, just like colon headings.
        # Require a source-unit boundary so code attributes and inline notes
        # cannot silently change the scope of subsequent requirements.
        bracketed=[]
        for label in re.finditer(r'\[(?P<label>[^\[\]\n]{1,80})\]',raw):
            prefix=raw[:label.start()].rstrip()
            if prefix and prefix[-1] not in '.!?;':continue
            if raw[:label.start()].count('(')!=raw[:label.start()].count(')'):continue
            section=section_name(label['label']) or {
                'required':'requirements','optional':'preferred',
                'informational':'information'}.get(label['label'].strip().casefold())
            if section:bracketed.append((label.start(),label.end(),section))
        named.extend(bracketed)
        named = [item for item in named if not any(other[0]<=item[0] and item[1]<=other[1] and other[:2]!=item[:2] for other in named)]
        # The shared registries may recognize the same label. One physical
        # heading is still one boundary, never proof of a flattened paragraph.
        named = list(dict.fromkeys((a,b,section_name(raw[a:b]) or section) for a,b,section in named))
        # A confirmed editorial label wins over an overlapping inferred field.
        headings=[m for m in headings if not any(m.start('label')<a<m.end('label') for a,_,_ in named)]
        selected=[]
        modifiers={'strong','good','excellent','basic','advanced'}
        for m in headings:
            overlap=next((p for p in selected if p.end('label')==m.end('label')),None)
            if overlap:
                prefix=raw[overlap.start('label'):m.start('label')].strip().casefold()
                if (section_name(overlap['label']) or prefix in modifiers
                        or prefix.endswith(('&','/'))
                        or len(m['label'].split())==1
                        or field_names and field_names.fullmatch(normalize_term(overlap['label']))):continue
                selected.remove(overlap)
            selected.append(m)
        headings=selected
        expertise = list(re.finditer(r'(?<!\w)(?:Your Expertise|Your Background(?: and Skills)?)\s*(?= [-–] )', raw))
        plus_bullets = list(re.finditer(r'(?<!\S)\+\s+(?=[A-ZÀ-Ỹ])', raw))
        if len(plus_bullets)==1 and raw[:plus_bullets[0].start()].strip():
            plus_bullets=[]
        inline_named=any(section!='information' or a>len(raw)-len(raw.lstrip()) for a,_,section in named)
        flattened = (bool(bare) or bool(bracketed) or bool(re.search('[•·●▪⁃−✓✔⭐]',raw)) or len(plus_bullets)>1 or len(headings) >= 2 or inline_named or len(dash_bullets) >= 2
                     or any(section == 'application_instructions' for _,_,section in named)
                     or any(re.match(r'(?i)Có kinh nghiệm\b', raw[m.end():])
                            and re.search(TRAINING_EXEMPTION_PAREN, raw[m.end():], re.I) for m in dash_bullets)
                     or any(section_name(m['label']) for m in headings) and len(raw) > 180)
        if not flattened:
            dash_item=bool(re.match(r'^\s*\d+\s+[-–—]\s+(?=[^\W\d_])',raw))
            yield offset, raw, 'field_boundary' if dash_item else None
        else:
            cuts = {0, len(raw)}
            forced = {}
            for match in headings:
                start, end = match.start('label'), match.end('label')+1
                known_section=section_name(match['label'])
                if known_section:
                    cuts.update((start,end))
                    forced[start]=known_section
                else:
                    from app.services.source_names import HEAD as typed_name_head
                    if typed_name_head.fullmatch(raw[start:end].strip()):
                        # The type belongs to its objects (Tools: React Query),
                        # and is needed to avoid substituting a known prefix.
                        cuts.add(start)
                        forced[start]='field_boundary'
                    elif field_names and field_names.search(normalize_term(match['label'])):
                        # A recognized object in the label (English skills,
                        # Flutter) must survive alongside the field contents.
                        cuts.update((start,end))
                        forced[start]=forced[end]='field_boundary'
                    elif field_names is None and re.fullmatch(r'[A-Z][A-Z0-9/+.-]+\s+(?:knowledge|expertise)',match['label']):
                        cuts.add(start)
                        forced[start]='field_boundary'
                    else:
                        # A source field heading is context, not another duty
                        # or a reason to deactivate its requirement contents.
                        cuts.update((start,end))
                        forced[start]='context_field_heading'
                        forced[end]='field_boundary'
            for start, end, section in named:
                if section=='information' and is_metadata(raw[start:]):
                    cuts.add(start)
                    forced[start]='field_boundary'
                    continue
                cuts.update((start, end))
                forced[start] = section
            for match in expertise:
                cuts.update((match.start(), match.end()))
                forced[match.start()] = 'requirements'
            bullet_starts = {m.start() for m in re.finditer('[•·●▪⁃−✓✔⭐]', raw)}
            bullet_starts.update(m.start() for m in plus_bullets)
            bullet_starts.update(m.start() + 1 for m in dash_bullets)
            bullet_starts = {start for start in bullet_starts
                             if start in outside
                             and (raw[start] not in '✓✔' or (start==0 or raw[start-1].isspace())
                                  and start+1<len(raw) and raw[start+1].isspace())}
            cuts.update(bullet_starts)
            for start in bullet_starts:
                forced.setdefault(start, 'field_boundary')
            # Sentence ends only, not technology punctuation such as Node.js,
            # .NET or C#. Preserve the punctuation in the preceding clause.
            cuts.update(sentence_boundaries(raw))
            ordered = sorted(cuts)
            for start, end in zip(ordered, ordered[1:]):
                if raw[start:end].strip():
                    yield offset + start, raw[start:end], forced.get(start)
        offset += len(raw)


VIETNAMESE_LETTER = re.compile(r'[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹáàãéèíìóòõúùýĂÂĐÊÔƠƯ]')
OPEN_LINE_END = re.compile(r'(?i)(?:[,/&(+\-–—]|\b(?:và|hoặc|hay|của|với|trong|về|cho|các|những|là|được|bằng|từ|theo|tại|như|có|để|khi|cùng|gồm|bao gồm|and|or|of|with|in|on|for|to|the|a|an|using|such as|including))\s*$')


def vietnamese_line_item(previous, current, before=''):
    """A pasted Vietnamese list puts one requirement per line, often without
    bullets or final punctuation. A capitalised line of three or more words after
    a complete line is a new requirement, not a wrapped tail. Colon-headed lists
    (a line ending in ':' earlier in the same paragraph), open line ends ('với',
    ',') and acronym starts ('CSDL') still wrap."""
    line = current.split('\n', 1)[0].strip()
    last = previous.rsplit('\n', 1)[-1].strip()
    paragraph = re.split(r'\n[ \t]*\n', before)[-1]
    words = line.split()
    if not words or not VIETNAMESE_LETTER.search(line):
        return False
    first = words[0]
    return bool(first[:1].isupper() and not first.isupper() and len(words) >= 3
                and len(last.split()) >= 3 and ':' not in previous and not OPEN_LINE_END.search(last)
                and not any(row.rstrip().endswith(':') for row in paragraph.split('\n')))


def segment(document: ParsedDocument, section_overrides=None, *, input_context='AUTO',field_names=None) -> list[ClauseSpan]:
    """Line/item boundaries are structural; comma, slash and conjunctions stay intact."""
    result: list[ClauseSpan] = []
    active, offset,scope = ('requirements' if input_context == 'REQUIREMENTS' else 'description'), 0,None
    column_sections={}
    column_scopes={}
    previous_section = None
    last_heading_end = -1
    inferred_end = -1
    inferred_previous = None
    list_parent = None
    for chunk_offset, line, forced_heading in source_layout_lines(document.canonical_text,field_names=field_names):
        if inferred_end>=0 and chunk_offset>=inferred_end:
            active=inferred_previous
            inferred_end=-1
            inferred_previous=None
        field_boundary = forced_heading in {'resume_requirements', 'resume_information', 'field_boundary'}
        if forced_heading=='context_field_heading':
            forced_heading=active
        if forced_heading == 'resume_requirements':
            active = 'requirements'
            forced_heading = None
        elif forced_heading == 'field_boundary':
            forced_heading = None
        elif forced_heading == 'resume_information':
            active = 'information'
            forced_heading = None
        offset = chunk_offset
        body = line.rstrip('\r\n')
        left = len(body) - len(body.lstrip(' \t•·●▪⁃−✓✔-*–+⭐'))
        numbered_dash=re.match(r'^\s*\d+\s+[-–—]\s+(?=[^\W\d_])',body)
        if numbered_dash:left=numbered_dash.end()
        end = offset + len(body.rstrip())
        start = offset + left
        block=next((b for b in document.blocks if b.start<=start<b.end),None)
        column=block.column if block else None
        if column is not None:
            active=column_sections.get(column,'requirements' if input_context == 'REQUIREMENTS' else 'description')
            scope=column_scopes.get(column)
        for section in document.sections:
            if section.start <= start < section.end:
                if (section.start, section.end) != previous_section:
                    named_section=section_name(section.name)
                    if named_section:
                        active=named_section
                        inferred_end=-1
                        inferred_previous=None
                    previous_section = (section.start, section.end)
        branch=scope_heading(body)
        if branch:
            scope=None if branch=='common' else branch
            if column is not None:column_scopes[column]=scope
            offset+=len(line)
            continue
        heading = forced_heading or section_name(body) or (section_overrides or {}).get(offset)
        if not heading and re.fullmatch(r'(?i)\s*your value proposition\s*:\s*', body):
            from .editorial_headings import applicant_value_proposition
            if applicant_value_proposition(document.canonical_text[end:end+240]):
                heading = 'requirements'
        if not heading:
            from .editorial_headings import employer_question
            if employer_question(body, document.canonical_text[end:end+700]):
                heading = 'benefits'
        # A predicate ending in ':' owns the following bare list members.
        # Keep one contiguous original span so the qualifier, modality and
        # open/closed-list semantics remain available to the expression parser.
        # 20/11/2026 JD069: 'Strong expertise in:' heads its list as 'Strong understanding of:' does.
        parent_label = bool(re.fullmatch(
            r'(?i)\s*(?:(?:(?:basic|strong|good|working|solid|deep|in-depth|hands-on|proven|excellent|advanced)\s+)?'
            r'(?:knowledge|understanding|experience|expertise|proficiency|familiarity|skills?|competenc(?:e|y|ies))\s+(?:of|with|in)'
            r'|(?:(?:highly|very)\s+)?(?:proficient|familiar|skilled|experienced)\s+(?:in|with)'
            r'|(?:có\s+)?(?:kiến thức|hiểu biết|kinh nghiệm|kỹ năng|kĩ năng)\s+(?:về|với|trong)|thành thạo'
            r'|(?:final[- ]year student\s+or\s+recent\s+)?graduates?\s+in'
            r'|experience\s+using\s+[^:;.!?]{1,80}\s+such\s+as)\s*:\s*',body[left:]))
        member = body[left:]
        new_predicate = bool(re.match(
            r'(?i)(?:(?:basic|strong|good|working)\s+)?(?:knowledge|understanding|experience|familiar(?:ity)?|'
            r'ability|able|must|required|proficien\w*|good|excellent|có|thành thạo|kinh nghiệm|khả năng)\b',member))
        if (list_parent is not None and not heading and not parent_label and not new_predicate
                and result and result[-1].start==list_parent and member.strip()
                and not re.search(r'\n\s*\n',document.canonical_text[result[-1].end:start])
                and not re.search(r'[.!?;]',member.rstrip(' .'))):
            result[-1]=ClauseSpan(list_parent,end,active,scope)
            offset+=len(line)
            continue
        if heading or new_predicate or parent_label:
            list_parent=None
        # Fields requested in an application form (experience, education, etc.)
        # do not reopen applicant criteria. An explicit requirement section can.
        if active == 'application_instructions' and heading:
            if heading == 'information':
                heading = 'application_instructions'
            elif heading not in NON_ACTIVE_SECTIONS and not re.search(
                    r'(?i)\b(?:requirements?|qualifications?|yêu cầu|điều kiện ứng tuyển)\b', body):
                heading = None
        if (heading == 'requirements' and body.strip().casefold() == 'experience' and result
                and re.search(r'(?i)\b\d+\s+years?\s+(?:of\s+)?(?:relevant\s*)?$',
                              document.canonical_text[result[-1].start:result[-1].end])):
            heading = None
        if not heading and re.search(r"(?i)\b(?:here['’]s what we['’]d love to see|here is what we would love to see)\s*:\s*$", body):
            heading = 'requirements'
        # Explicit applicant cues in a consecutive requirement paragraph recover
        # scope without promoting an arbitrary unheaded job description.
        if not heading and active == 'responsibilities':
            from .section_recovery import explicit_experience_threshold, applicant_paragraph
            if (explicit_experience_threshold(body[left:]) and len(body[left:]) <= 600
                    and not any(sentence_boundaries(body[left:]))):
                # A minimum experience threshold inside a duties section is a
                # local qualification. Unheaded descriptions still require the
                # established corroborating applicant-paragraph proof below.
                proof = applicant_paragraph(document.canonical_text, start, section_name, is_offered_benefit)
                inferred_previous = active
                inferred_end = proof.end if proof else end
                active = 'requirements'
        if not heading and active in {'description', 'responsibilities', 'information'}:
            nearby = document.canonical_text[start:start + 700]
            # Recover an applicant paragraph only from corroborating explicit
            # applicant statements. A technology word or job duty alone cannot
            # open requirements; an explicit benefits section never enters here.
            applicant = r'(?i)(?:tốt nghiệp\b|yêu cầu\s+(?:có|ứng viên)\b|có (?:kinh nghiệm|tư duy|kỹ năng)\b|thành thạo\b|proficient\b|(?:bachelor|master)[’\'s ]*degree\b)'
            corroborating=r'(?im)(?:^|(?<=[.!?])\s+)\s*'+applicant[4:]
            if re.match(r'\s*'+applicant[4:],body[left:],re.I) and len(re.findall(corroborating,nearby))>=2:
                active='requirements'
            if re.match(r'(?i)^(?:tối thiểu|ít nhất|minimum|at least)\s+\d+[^\n]{0,80}(?:kinh nghiệm|experience)', body[left:]) and re.search(r'(?i)(?:thành thạo|proficient|kinh nghiệm với|experience with)', nearby):
                active = 'requirements'
        if not heading and active=='description' and column is None:
            from .section_recovery import applicant_paragraph
            proof=applicant_paragraph(document.canonical_text,start,section_name,is_offered_benefit)
            if proof is not None:
                inferred_previous=active
                inferred_end=proof.end
                active='requirements'
        if inferred_end>=0 and not heading:
            from .section_recovery import applicant_statement
            active='requirements' if applicant_statement(body[left:]) else inferred_previous
        if is_offered_benefit(body[left:]) or re.match(r'(?i)^\s*(?:lương(?:\s|:)|salary\s|at\s+\w+,?\s+IT\s+isn)', body):
            active = 'benefits'
            inferred_end=-1
            inferred_previous=None
        if heading:
            inferred_end=-1
            inferred_previous=None
            active = heading
            scope=None
            last_heading_end = end
        elif active == 'requirements' and re.match(r'^\s*\d+(?:\.\d+)*[.)/]?\s+(?:Chúng tôi tìm kiếm|Bạn (?:có|hiểu|làm việc|là))\b', body, re.I):
            # Numbered editorial subheadings introduce the following bullets.
            pass
        elif start < end:
            if re.fullmatch(r'\s*[-*•●]?\s*(?:\*\*)?(?:kiến thức\s*,?\s*kinh nghiệm|knowledge\s*(?:and|&|,)\s*experience)(?:\*\*)?\s*:\s*', body, re.I):
                offset += len(line)
                continue
            colon = body.find(':')
            if colon<0 and '\t' in body:colon=body.find('\t')
            inline_heading = section_name(body[:colon]) if colon >= 0 else None
            # "● Điểm cộng: ..." qualifies this bullet, not all later items.
            # Standalone "■ Ưu tiên" remains a genuine section heading above.
            if inline_heading == 'preferred' and re.match(r'\s*[•●▪■⁃−✓✔]', body):
                inline_heading = None
            if inline_heading:
                inferred_end=-1
                inferred_previous=None
                active = inline_heading
                if inline_heading!='information' or not is_metadata(body[left:]):
                    start = offset + colon + 1
                    while start < end and document.canonical_text[start].isspace():
                        start += 1
            if start < end:
                # A preferred subcondition has its own importance, even when it
                # follows a mandatory condition in the same bullet.
                preferred_tail = re.search(r'(?:(?<=[.!?])\s+|,\s+)(?=ưu tiên\b|preferred\b)', document.canonical_text[start:end], re.I)
                if preferred_tail:
                    cut = start + preferred_tail.start()
                    result.append(ClauseSpan(start, cut, active,scope))
                    start += preferred_tail.end()
                # A wrapped conjunction/list keeps its original whitespace and offsets.
                previous = document.canonical_text[result[-1].start:result[-1].end] if result else ''
                wrapped_list = bool(re.search(r'(?:[,/&]|\b(?:and|or|và|hoặc))\s*$', previous, re.I)
                    or previous.rstrip().endswith(':') and ONE_OF.search(previous))
                from app.services.skill_candidate_policy import technical_lookup_key
                notation_wrap=bool(previous.split() and body.split()
                    and technical_lookup_key(previous.split()[-1]+' '+body.split()[0])=='pl/sql')
                previous_block=next((b for b in document.blocks if result and b.start<=result[-1].start<b.end),None)
                same_column=not block or not previous_block or block.column==previous_block.column
                from .open_world import CUE
                current_text = document.canonical_text[start:end]
                # A bare experience noun can finish a wrapped quantified phrase.
                amount_wrap = bool(re.search(r'(?i)\b\d+\s+years?\s+(?:of\s+)?(?:relevant\s*)?$', previous)
                                   and re.match(r'(?i)^experience\b', current_text))
                independent = not amount_wrap and bool(CUE.match(current_text) or re.match(
                    r'(?i)^\s*(?:kinh nghiệm|experience|must|required|bắt buộc|cần|familiar(?:ity)?|proficien(?:t|cy)|ability to|interest(?:\s+(?:or|and)\s+experience)?\s+in|(?:[A-Z][\w.-]*\s+){0,3}certifications?(?=\s*\())\b', current_text))
                independent |= parent_label
                independent |= vietnamese_line_item(previous, current_text, document.canonical_text[:start])
                independent |= is_metadata(current_text) or is_offered_benefit(current_text)
                independent |= offered_statement_prefix(current_text)
                # A new quantified experience line is independent of an
                # education statement. Preserve explicit wrapped AND/OR lists.
                if (re.search(r'(?i)\b(?:degree|bachelor|master|tốt nghiệp|đại học|cao đẳng)\b',previous)
                        and re.match(r'(?i)^\s*\d+(?:[.,]\d+)?\+?\s*(?:years?|months?|năm|tháng)\s+(?:of\s+)?(?:experience|kinh nghiệm)\b',current_text)
                        and not re.search(r'(?i)(?:[,/&]|\b(?:and|or|và|hoặc))\s*$',previous)):
                    independent=True
                paragraph_wrap=(not independent and block is not None and previous_block is not None and block.id==previous_block.id
                    and not re.match(r'^\s*(?:\d+[.)/]|[ivx]+[.)/])\s+', body, re.I)
                    and not re.search(r'\n[ \t]*\n', document.canonical_text[result[-1].end:start] if result else '')
                    and not re.match(r'\s*[-–•●▪⁃−✓✔*]',body) and not re.search(r'[.!?;:]\s*$',previous)
                    and not re.search(r'^\s*(?:For |Candidate |Requirements)',body,re.I))
                from .eligibility_policy import ignored_eligibility
                if ignored_eligibility(previous) or ignored_eligibility(current_text):
                    paragraph_wrap = wrapped_list = False
                if result and result[-1].end >= last_heading_end and result[-1].section == active and result[-1].scope==scope and same_column and not field_boundary and not inline_heading and not preferred_tail and ((wrapped_list and not independent) or paragraph_wrap or notation_wrap or amount_wrap):
                    result[-1] = ClauseSpan(result[-1].start, end, active,scope)
                else:
                    # Keep explicit alternatives connected across a semicolon.
                    communication_tail = re.search(r'(?i)\bcommunication\b[^;]*;\s*both verbal and written\b',body)
                    pattern = r'.+' if communication_tail or re.search(r';\s*(?:hoặc|or)\b', body, re.I) else r'(?:&[A-Za-z#0-9]+;|[^;])+'
                    for part in re.finditer(pattern, document.canonical_text[start:end]):
                        value = part.group()
                        a = start + part.start() + len(value) - len(value.lstrip())
                        b = start + part.end() - len(value) + len(value.rstrip())
                        if a < b:
                            result.append(ClauseSpan(a, b, active,scope))
        if column is not None:
            column_sections[column]=active;column_scopes[column]=scope
        if parent_label and result and result[-1].start==start:
            list_parent=start
        offset += len(line)
    scoped = []
    for span in result:
        text = document.canonical_text[span.start:span.end]
        if span.section not in NON_ACTIVE_SECTIONS:
            from .constraints import duration_matches
            from .editorial_headings import outside_source_positions
            from app.services.qualification_choice import UNQUANTIFIED
            nested = re.search(r'(?i),\s*trong đó\s+(?=(?:ít nhất|tối thiểu)\s+\d)', text)
            if (nested and nested.start() in outside_source_positions(text)
                    and len(duration_matches(text[:nested.start()])) == 1
                    and len(duration_matches(text[nested.end():])) == 1
                    and not re.search(r'(?i)\b(?:nếu|hoặc|ưu tiên|unless|either)\b', text)):
                scoped.extend((ClauseSpan(span.start, span.start+nested.start(), span.section, span.scope),
                               ClauseSpan(span.start+nested.end(), span.end, span.section, span.scope)))
                continue
            alternative = UNQUANTIFIED.search(text)
            continuation = re.match(r'(?i)\s*[—–-]?\s*and\s+have\s+', text[alternative.end():]) if alternative else None
            if (continuation and re.search(r'(?i)\b(?:degree|diploma)\b', text[:alternative.start()])
                    and alternative.start() in outside_source_positions(text)
                    and not re.match(r'(?i)\s*(?:if|unless|either)\b', text)):
                start = alternative.end() + continuation.end()
                amounts = duration_matches(text[start:])
                if amounts and amounts[0].start() == 0:
                    scoped.append(ClauseSpan(span.start, span.start+alternative.end(), span.section, span.scope))
                    scoped.append(ClauseSpan(span.start+start, span.end, span.section, span.scope))
                    continue
            tenure = re.match(r'(?i)^\s*armed with\s+[^,;.!?]{1,55}\bindustry experience\s*(,\s*)(?=you\s+bring\b)', text)
            if tenure and len(duration_matches(text[:tenure.start(1)])) == 1:
                scoped.append(ClauseSpan(span.start, span.start+tenure.start(1), span.section, span.scope))
                scoped.append(ClauseSpan(span.start+tenure.end(1), span.end, span.section, span.scope))
                continue
        # Contrast or a replacement requirement resets exemption/modality.
        # Ordinary comma lists keep their original grouping.
        cuts = [0, *[m.start() for m in re.finditer(
            r'(?i)(?:,\s*|\s+)(?=(?:nhưng\s+cần|but\s+(?:must|need)|chỉ\s+cần)\b)', text)], len(text)]
        if span.section not in NON_ACTIVE_SECTIONS and re.match(
                r'(?i)^\s*(?:(?:basic|strong|practical)\s+)?(?:scripting|programming|technical)\s+skills?\b', text):
            from .editorial_headings import outside_source_positions
            outside = outside_source_positions(text)
            join = re.search(r'(?i)\band\s+(?=(?:an?\s+)?(?:eagerness|willingness|desire)\s+to learn\b)', text)
            if (join and join.start() in outside
                    and not re.search(r'(?i)\b(?:either|if|unless)\b', text[:join.start()])
                    and not re.search(r'(?i)\b(?:or|either|if|unless)\b', text[join.end():])):
                scoped.append(ClauseSpan(span.start, span.start+len(text[:join.start()].rstrip(' ,')),
                    span.section, span.scope))
                scoped.append(ClauseSpan(span.start+join.end(), span.end, span.section, span.scope))
                continue
        # A generic career-duration predicate joined to proficiency is two
        # conjunctive obligations, not proof of years using the following tool.
        from .constraints import duration_matches, generic_experience_scope
        for join in re.finditer(r'(?i)(?:[,;]|&|\b(?:và|and)\b)\s*(?=(?:thành thạo|proficient\s+(?:in|with)|có kiến thức|knowledge of)\b)',text):
            prefix=text[:join.start()].rstrip()
            quantities=duration_matches(prefix)
            if (len(quantities)==1 and generic_experience_scope(prefix,quantities)
                    and prefix.count('(')==prefix.count(')')):
                cuts=sorted({*cuts,join.end()})
        # A new predicate with its own preferred marker is a separate scope,
        # unlike a comma inside a tool list or a head followed by examples.
        if re.search(r'(?i)\b(?:là (?:một )?lợi thế|is (?:an? )?(?:advantage|plus)|is preferred)\b',text):
            independent = r'(?i),\s*(?=(?:hiểu biết|có kiến thức|có kinh nghiệm|knowledge of|experience with|familiarity with)\b)'
            cuts=sorted(set([*cuts,*[m.start() for m in re.finditer(independent,text)]]))
        for a, b in zip(cuts, cuts[1:]):
            while a < b and text[a] in ' ,':
                a += 1
            if a < b:
                scoped.append(ClauseSpan(span.start+a, span.start+b, span.section, span.scope))
    sentences = []
    for span in scoped:
        text = document.canonical_text[span.start:span.end]
        boundaries = [0, *sentence_boundaries(text), len(text)]
        if span.section not in NON_ACTIVE_SECTIONS:
            boundaries = sorted({*boundaries, *independent_predicate_boundaries(text)})
            boundaries = sorted({*boundaries, *explicit_requirement_lines(text)})
        # An employer's explicit training offer is independent of the preceding
        # preferred experience. Keep its own source span, never a mentoring atom.
        training_offers = list(re.finditer(TRAINING_EXEMPTION_PAREN, text, re.I))
        for offer in training_offers:
            boundaries = sorted({*boundaries, offer.start(), offer.end()})
        if re.search(r'(?i)\bdegree\b',text):
            boundaries=sorted({*boundaries,*[m.start() for m in re.finditer(r'\bHave\s+[A-Z][^.!?]{0,50}\bexperience\b',text)]})
        gender_degree=re.match(r'(?i)^\s*(?:\d+[.)/]\s*)?(?:nam|nữ)\s+(?=tốt nghiệp\b)',text)
        if gender_degree:
            boundaries=sorted({*boundaries,gender_degree.end()})
        gender_field = re.match(r'(?i)^\s*(?:\d+[.)/]\s*)?(?:giới tính|gender|sex)\s*[:：]?\s*(?:nam\s*/\s*nữ|nữ\s*/\s*nam|male\s*/\s*female|nam|nữ|male|female)\b', text)
        if gender_field and text[gender_field.end():].strip(' ,;:-–—') and not is_metadata(text[gender_field.end():]):
            boundaries = sorted({*boundaries, gender_field.end()})
        # Flattened age and experience fields share a dash, not a numeric
        # range: Tuổi: 25-30 - 3 năm kinh nghiệm. Retain both fields locally.
        age_experience = re.match(r'(?i)^\s*(?:tuổi|độ tuổi|age)\s*[:：]?\s*(?:từ\s+)?\d+\s*[-–—]\s*\d+\s*(?:tuổi\s*)?[-–—]\s*(?P<experience>\d+[^.;\n]*\b(?:kinh nghiệm|experience)\b)', text)
        if age_experience:
            boundaries = sorted({*boundaries, age_experience.start('experience')})
        age_field = re.match(r'(?i)^\s*(?:\d+[.)/]\s*)?(?:tuổi|độ tuổi|age)\s*[:：]?\s*(?:(?:từ|from)\s+)?\d+\s*(?:[-–—]|đến|to)\s*\d+(?:\s+tuổi)?', text)
        if age_field:
            remainder = text[age_field.end():]
            resume = re.match(r'[ \t,;:–—-]*(?P<cue>tối thiểu|ít nhất|tốt nghiệp|có kinh nghiệm|ưu tiên|minimum|at least|experience|degree|bachelor|thành thạo|proficient)\b', remainder, re.I)
            if resume:
                boundaries = sorted({*boundaries, age_field.end()+resume.start('cue')})
            elif remainder.strip(' ,;:–—-.'):
                boundaries = sorted({*boundaries, age_field.end()})
        age_lower = re.match(r'(?i)^\s*(?:\d+[.)/]\s*)?(?:tuổi|độ tuổi|age)\s*[:：]?\s*(?:từ\s+)?\d+\s*(?:tuổi\s*)?trở lên\b', text)
        if age_lower and text[age_lower.end():].strip(' ,;:–—-.'):
            boundaries = sorted({*boundaries, age_lower.end()})
        for a, b in zip(boundaries, boundaries[1:]):
            while b > a and text[b-1].isspace():b -= 1
            if section_name(text[a:b]):
                continue
            if re.fullmatch(r'(?i)\s*extra highlights\s*[:：]?\s*', text[a:b]):
                continue
            if a < b and not re.fullmatch(r'\s*(?:\d+[.)/]|[.!?+⁃−•●▪*-])\s*',text[a:b]):
                section = span.section
                if (section in {'description', 'responsibilities'}
                        and re.match(r'(?i)^\s*we (?:seek|are looking for) (?:someone|an? (?:ideal )?candidate) with\s+', text[a:b])):
                    section = 'requirements'
                if (section in {'description', 'responsibilities', 'requirements'}
                        and re.fullmatch(r'(?i)\s*(?:an?\s+)?degree\s+in\s+[^.;!?]{1,130}'
                            r'\s+is ideal(?:,\s*(?:though|although)\s+equivalent\s+'
                            r'(?:(?:hands-on|real-world|professional|work)\s+)?experience\s+is\s+(?:welcomed|accepted))?\s*[.]?', text[a:b])):
                    section = 'preferred'
                # User policy: accepting inexperienced applicants makes this
                # experience criterion preferred. Do not weaken neighboring
                # degrees, explicit mandatory clauses, or activate benefits.
                if (section not in NON_ACTIVE_SECTIONS
                        and re.match(r'(?i)^\s*(?:(?:ưu tiên|preferred)\s+(?:đã\s+)?)?(?:có\s+)?kinh nghiệm\b', text[a:b])
                        and not re.search(r'(?i)\b(?:must|required|mandatory|bắt buộc|yêu cầu)\b', text[a:b])
                        and any(b <= offer.start() and not text[b:offer.start()].strip() for offer in training_offers)):
                    section = 'preferred'
                sentences.append(ClauseSpan(span.start+a, span.start+b, section, span.scope))
    from .preference_scope import split_preference, local_preference_parts
    local=[]
    for span in sentences:
        parts=local_preference_parts(document.canonical_text[span.start:span.end]) if span.section not in NON_ACTIVE_SECTIONS and span.section!='preferred' else []
        if parts:
            local.extend(ClauseSpan(span.start+a,span.start+b,'preferred' if preferred else span.section,span.scope)
                         for a,b,preferred in parts)
        else:local.append(span)
    output=[]
    for span in local:
        parts=split_preference(document.canonical_text[span.start:span.end]) if span.section not in NON_ACTIVE_SECTIONS and span.section!='preferred' else []
        if not parts:
            output.append(span)
        else:
            output.extend(ClauseSpan(span.start+a,span.start+b,'preferred' if preferred else span.section,span.scope)
                          for a,b,preferred in parts)
    return output



# A repeated applicant predicate is a source boundary, not another item in
# the preceding technology list. Capitalization is deliberate: lowercase
# embedded clauses still need their existing owner/scope analysis.
INDEPENDENT_PREDICATE = re.compile(
    r"(?<!\w)(?:Có\s+(?i:kinh nghiệm|kiến thức|hiểu biết|khả năng|kỹ năng|kĩ năng|khái niệm|tư duy|tiếng|ngoại ngữ)\b"
    r"|Thành\s+thạo\b|Biết\s+(?i:cách|sử dụng|vẽ)\b|Hiểu\s+(?i:biết|về|rõ)\b|Nắm\s+(?i:vững|chắc)\b"
    r"|Experience\s+(?i:with|in)\b|Knowledge\s+(?i:of)\b|Proficient\s+(?i:in|with)\b"
    r"|Familiar\s+(?i:with)\b|Ability\s+(?i:to)\b)"
)


def explicit_requirement_lines(text):
    """Split explicit Vietnamese predicates that start their own source line."""
    from .editorial_headings import outside_source_positions

    if re.search(r'(?i)\b(?:nếu|trừ khi|một trong các điều kiện|either|unless)\b', text):
        return
    outside = outside_source_positions(text)
    for match in re.finditer(
        r'\n[ \t]*(?=(?:Tốt nghiệp\b|Có (?:tối thiểu|ít nhất)\s+\d|Có kiến thức\b))', text
    ):
        start = match.end()
        previous = text[:match.start()].rstrip()
        if (start in outside and previous
                and not re.search(r'(?i)(?:\b(?:và|hoặc|hay|and|or|bao gồm|including)|[:,/–—-])$', previous)):
            yield start


def independent_predicate_boundaries(text):
    """Recover flattened statements without dropping shared logical operators.

    Never split an enclosing condition, preference, exemption or counted choice.
    Existing section/scope and literal offsets survive on the resulting spans.
    """
    if re.match(
        r'(?i)^\s*(?:nếu|khi|trong trường hợp|đối với|ưu tiên|không|chưa|if|when|unless|for candidates|preferred|not|no)\b',
        text,
    ):
        return
    if re.search(r'(?i)\b(?:một trong|\d+\s+trong|one of|either|following conditions)\b', text):
        return
    # Do not reinterpret an existing layout separator or an education/other
    # field's scope. This pass only owns repeated applicant predicates in a
    # prose field; layout recovery and cross-field ownership stay separate.
    if re.search(r'[·•●▪⁃−✓✔►◦\uf0b7]|\.[-–—]\s+', text):
        return
    head = re.sub(r'^\s*(?:\d+[.)/]\s*)?', '', text)
    if not (INDEPENDENT_PREDICATE.match(head) or re.match(
        r'(?i)^(?:từ\s+\d|ít nhất\s+\d|tối thiểu\s+\d|có\s+(?:từ\s+|ít nhất\s+|tối thiểu\s+)?\d|\d+\s*(?:years?|months?|năm|tháng))\b', head
    )):
        return
    # Compute nesting once. Parenthetical examples and quoted clauses cannot
    # acquire independent requirement status from their internal capitalization.
    depth = 0
    quote = None
    outside = set()
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
            continue
        if char in ('"', '“'):
            quote = '”' if char == '“' else char
            continue
        if char in '([{':
            depth += 1
        elif char in ')]}':
            depth = max(0, depth - 1)
        elif depth == 0:
            outside.add(index)
    # An internal preference with an unsegmented tail has no proven local
    # owner. Cutting only later predicates can downgrade the required prefix
    # or promote a preferred tail. Preserve the original reviewable span.
    preference = re.compile(
        r'(?i)\b(?:ưu tiên|lợi thế|điểm cộng|preferred|optional|nice[- ]to[- ]have|'
        r'is\s+(?:a\s+plus|an\s+advantage))\b'
    )
    for marker in preference.finditer(text):
        if marker.start() in outside and text[marker.end():].strip(' \t\r\n.,;!?'):
            return
    for match in INDEPENDENT_PREDICATE.finditer(text):
        start = match.start()
        if start == 0 or start not in outside or not text[start - 1].isspace():
            continue
        prefix = text[:start].rstrip()
        if prefix.endswith(('-', '–', '—')):
            continue
        if match.group().isascii() and not prefix.endswith(','):
            continue
        if re.fullmatch(r'\s*(?:(?:\d+[.)/]|[·•●▪⁃−✓✔►◦*+-])\s*)*', prefix):
            continue
        if not prefix or re.search(
            r'(?i)(?:\b(?:hoặc|hay|và|or|and|but|nhưng|nếu|if|khi|when|trong đó|bao gồm|including|như|such as)|[:/])\s*$',
            prefix.rstrip(' ,'),
        ):
            continue
        yield start


def sentence_boundaries(text):
    """Sentence stops outside parentheses; preserve abbreviations and products."""
    depth = 0
    numbered = list(re.finditer(r'(?<!\S)(\d+)[.)/]\s+(?=[A-ZÀ-Ỹ])', text))
    enumerated = (len(numbered) > 1 and numbered[0].start() == len(text)-len(text.lstrip())
                  and all(int(m[1]) == i+1 for i,m in enumerate(numbered)))
    item_starts = {m.start() for m in numbered[1:]} if enumerated else set()
    item_stops = {m.start()+len(m[1]) for m in numbered} if enumerated else set()
    for index, char in enumerate(text):
        if index in item_starts:
            yield index
        if index in item_stops:
            continue
        if char == '(':
            depth += 1
        elif char == ')':
            depth = max(0, depth - 1)
        if depth or char not in '.!?':
            continue
        tail = text[index + 1:]
        if char == '.' and re.fullmatch(r'\s*\d+\.', text[:index + 1]):
            continue
        if char == '.' and (index == 0 or text[index - 1].isspace()) and re.match(r'(?i)\s+net\b', tail):
            continue
        if (char=='.' and re.match(r'[A-ZĐÀ-Ỹ]',tail)
                and re.search(r'[^\x00-\x7f]\w*$',text[:index])
                and is_metadata(re.split(r'[!?]|\.(?=\s)|\s[-–—]\s+',text[:index])[-1]+'.')):
            yield index+1
            continue
        if not re.match(r'\s+(?:[-–—]\s+)?[A-ZĐÀ-Ỹ]', tail):
            continue
        if re.search(r'(?i)(?:\be\.g|\bi\.e|\betc|\bmr|\bms|\bdr|\bvs)\.$', text[:index + 1]):
            continue
        bullet = re.match(r'\s+[-–—]\s+(?=[A-ZĐÀ-Ỹ])', tail)
        if bullet:
            # Keep the preceding sentence's punctuation and the following
            # predicate's exact start; the intervening bullet is layout only.
            yield index + 1
            yield index + 1 + bullet.end()
            continue
        yield index + 1 + len(tail) - len(tail.lstrip())


def offered_statement_prefix(text):
    return bool(re.match(r'(?i)^\s*(?:in return,?\s+we\s+(?:offer|provide)|'
                r'(?:(?:additional|employee|company)\s+)?(?:benefits|perks)\s+include\b|'
                r'our (?:team|company|organization)\b[^.!?]{0,140}\b(?:providing|offering)\s+(?:sponsored|paid)|'
                r'work from (?:a|our)\b[^.!?]{0,100}\boffice\b)', text))


def is_offered_benefit(text):
    from .section_recovery import future_experience_offer
    if future_experience_offer(text):return True
    if (offered_statement_prefix(text) and not re.search(
            r'(?i)\b(?:candidates?|applicants?)\s+(?:must|need|should)|'
            r'\b(?:must|bắt buộc|yêu cầu)\s+(?:know|have|use|biết|có|thành thạo)',text)):
        return True
    if re.match(r'(?i)^\s*(?:competitive|attractive|negotiable|market[- ]leading)'
                r'(?:\s*(?:&|and)\s*(?:competitive|attractive|negotiable))?\s+'
                r'(?:salary|compensation|remuneration)(?=\s*(?:[(:.!]|$|up to\b|package\b))',text):
        return True
    text = re.sub(r'^\s*(?:\d+[.)/]\s*|[+•●▪⁃−*-]\s*)', '', text)
    if (re.match(r'(?i)^enjoy\b', text)
            and re.search(r'(?i)\bcompetitive salary\b', text)
            and re.search(r'(?i)\b(?:health benefits|healthcare|perks)\b', text)
            and not re.search(r'(?i)\b(?:must|required|need to|should|yêu cầu|bắt buộc)\b', text)):
        return True
    if re.fullmatch(r'(?i)\s*(?:engaging work culture with regular team outings|'
                    r'flexible work hours and the chance to shape your role)[.!]?\s*', text):
        return True
    if re.fullmatch(
        r'(?i)\s*(?:enjoy|receive)\s+(?:competitive|attractive)\s+'
        r'(?:salary|compensation)\s+(?:packages?|and benefits)'
        r'(?:\s*,\s*(?:and\s+)?(?:comprehensive healthcare|professional development programs))*[.!]?\s*',
        text,
    ):
        return True
    if re.match(r'(?i)^\s*(?:(?:các\s+)?bạn|ứng viên|nhân viên)\s+(?:sẽ\s+)?được\s+đào tạo\b', text):
        return True
    return bool(re.match(r'(?i)^\s*(?:được\s+(?:đào tạo|khám sức khỏe|cấp thiết bị)|cơ hội\s+(?:được đào tạo|hỗ trợ thi)|(?:we\s+)?(?:offer|provide)\b[^.!?]{0,100}\btraining|(?:receive|offered)\s+[^.!?]{0,60}\btraining)', text))


TRAINING_EXEMPTION_PAREN = r'\(\s*không\s+(?:có\s+)?kinh nghiệm\s+sẽ\s+(?:được\s+)?đào tạo\s*\)'


def is_exemption(text: str) -> bool:
    """An exemption describes absence of a requirement, never candidate negation."""
    text = re.sub(r'^\s*(?:\d+[.)/]\s*|[+•●▪⁃−*-]\s*)', '', text)
    if re.fullmatch(TRAINING_EXEMPTION_PAREN, text.strip(), re.I):
        return True
    if re.fullmatch(r'(?i)\s*(?:kinh nghiệm|ngoại ngữ)\s*:\s*không yêu cầu[,.!;]?\s*', text):
        return True
    return bool(re.search(
        r'(?i)^\s*(?:không\s+(?:cần|yêu cầu|bắt buộc)\b|'
        r'no\s+(?:prior\s+)?(?:experience|knowledge)\b[^;.!?]*\brequired\b)'
        r'|\b(?:is|are)\s+not\s+(?:required|necessary)\b', text))


def is_metadata(text: str) -> bool:
    # Employer descriptions are not applicant role/industry qualifications.
    # Require an explicit employer subject and descriptive predicate, and do
    # not consume a sentence which also contains an applicant obligation.
    if (re.match(r'(?i)^\s*(?:(?:our|the)\s+(?:company|organization|organisation|team)|'
                 r'<ORGANIZATION>|\[ORG\])(?=\s|,)[^.!?\n]{0,100}\b(?:is|are|boasts)\b',text)
            and re.search(r'(?i)\b(?:global leader|leading provider|culture of)\b',text)
            and not re.search(r'(?i)\b(?:candidates?|applicants?|must|required|need to|yêu cầu|ứng viên)\b',text)):
        return True
    # Application paperwork is an instruction to the applicant, not evidence
    # of a competency. Require explicit document/history syntax.
    value=re.sub(r'^\s*[-*•]+\s*','',text).strip()
    if re.fullmatch(r'(?i)(?:năm sinh|sinh năm|year of birth|born in)\s*:?\s*(?:từ\s+|from\s+)?(?:19|20)\d{2}(?:\s*(?:[-–—]|đến|to)\s*(?:19|20)\d{2})?[.!]?\s*',value):
        return True
    if re.fullmatch(r'(?i)(?:nam\s*/\s*nữ|nữ\s*/\s*nam|nam|nữ)\s*,?\s*tuổi\s*(?:từ\s*)?\d+\s*(?:[-–—]|đến)\s*\d+[.!]?\s*',value):
        return True
    if re.fullmatch(r'(?i)(?:vị trí|số lượng) tuyển dụng\s*:\s*\d+[.!]?\s*',value):
        return True
    if re.fullmatch(r'(?i)(?:nam|nữ)(?:\s*/\s*(?:nam|nữ))?\s+(?:từ\s+)?\d+\s+tuổi\s+(?:trở lên|trở xuống)\s+không\s+(?:yêu cầu|cần)\s+kinh nghiệm[.!]?\s*',value):
        return True
    if (re.match(r'(?i)^(?:nêu rõ|ghi rõ|liệt kê)\s+(?:quá trình|lịch sử|thông tin)\s+(?:học tập|đào tạo|công tác|kinh nghiệm làm việc)\b',value)
            and not re.search(r'(?i)\b(?:có khả năng|có kinh nghiệm|thành thạo)\b',value)):
        return True
    if re.fullmatch(r'(?i)(?:bằng cấp|chứng chỉ)(?:\s*,\s*(?:bằng cấp|chứng chỉ))?\s+(?:liên quan\s*)?:\s*(?:bản sao|bản scan|bản chụp)(?:\s+có chứng thực)?[.!]?',value):
        return True
    from .eligibility_policy import ignored_eligibility
    if ignored_eligibility(text):return True
    # Operational conditions have source evidence for display/review, but no
    # technical skill or AND/OR interpretation. Keep health-tech capabilities active.
    text = re.sub(r'^\s*(?:\d+[.)/]\s*|[+•●▪⁃−*-]\s*)', '', text).strip(' ,;:–—-')
    if re.fullmatch(r'(?i)(?:và\s+)?(?:những|các)\s+(?:yêu cầu|thông tin|chi tiết)\s+khác\s+(?:sẽ\s+)?(?:được\s+)?(?:trao đổi|thảo luận|cung cấp)\s+(?:thêm\s+)?(?:trong|tại|khi)\s+(?:lúc\s+)?phỏng vấn[.!]?',text):return True
    age_text=text.strip('() ')
    if re.fullmatch(r'(?i)(?:độ tuổi|tuổi|age)\s*(?:dưới|không quá|tối đa|under|at most)\s*\d+\s*(?:tuổi)?[.!]?',age_text):return True
    if re.fullmatch(r'(?i)làm việc theo\s+\d+\s+ca\s+xoay tuần',text):return True
    if re.fullmatch(r'(?i)sẵn sàng làm việc ngoài giờ(?: hành chính)?[.!]?', text):return True
    if re.fullmatch(r'(?i)(?:(?:nam|nữ)\s*[:;,]?\s*)?(?:(?:độ\s+)?tuổi\s*(?:từ\s*)?:?\s*|từ\s+|không quá\s+)\d+\s*(?:[-–]\s*\d+)?\s*(?:tuổi)?',age_text):return True
    if re.fullmatch(r'(?i)\d+\s*[-–]\s*\d+\s*tuổi',age_text):return True
    if re.fullmatch(r'(?i)\s*chịu khó đi lại giữa các địa bàn\s+[^.!?]+(?:\.{3})?\s*',text):return True
    if re.fullmatch(r'(?i)\s*(?:làm việc theo chế độ\s+\d+\s+ca\s*\(bắt buộc\)|có thể đi công trình\s*\(nếu có\))\s*[.!]?\s*', text):return True
    if re.fullmatch(r'(?i)\s*(?:số lượng cần tuyển\s*:\s*\d+|yêu cầu\s*:\s*giới tính\s+(?:nam|nữ)|preferably available for full-?\s*time internship|ca làm việc linh hoạt, phù hợp với sinh viên có lịch học cố định|phỏng vấn online làm việc tại miền bắc|phải hỗ trợ ngoài giờ\s*\(CN, ngày nghỉ hoặc buổi tối\)\s*nếu sự không thể xử lý từ xa|mắt không bị cận quá \d+ đi-ốp nam\s*-\s*sức khỏe tốt)\s*[.!]?\s*',text):return True
    if re.fullmatch(r'(?i)\s*(?:làm việc tại\s+[^.!?]+|địa điểm làm việc\s*[:：][^.!?]+|yêu cầu đi làm tối thiểu\s+\d+\s+buổi/tuần|xoay ca theo tuần|đáp ứng thời gian fulltime|sẵn sàng làm việc ngoài giờ và đi công tác|sẵn sàng di chuyển,?\s+tại các nhà máy sản xuất khác nhau)\s*[.!]?\s*', text):return True
    if re.fullmatch(r'(?i)\s*yêu cầu sức khỏe tốt, không có vấn đề thị lực[.!]?\s*',text):return True
    if re.fullmatch(r'(?i)\s*(?:nam\s*/\s*nữ|nam|nữ)(?:\s*,?\s*(?:không giói hạn độ tuổi|tuổi từ \d+ đến \d+))?[.!]?\s*',text):return True
    if re.fullmatch(r'(?i)\s*(?:có thể tăng ca(?: đáp ứng tiến độ công việc| theo yêu cầu công việc)|ứng viên đáp ứng được yêu cầu làm việc theo ca 8 tiếng/ngày gồm:[^.!?]+)\s*[.!]?\s*',text):return True
    if re.fullmatch(r'(?i)\s*(?:có|đảm bảo|yêu cầu)?\s*sức khỏe\s+(?:tốt|đảm bảo)(?:[.!]\s*)?', text):return True
    if re.match(r'(?i)^\s*(?:giới tính|gender|sex)\s*[:：]?\s*(?:nam|nữ|male|female)\b', text):return True
    if re.match(r'(?i)^\s*(?:sẵn sàng|chấp nhận|có thể|có khả năng)\s+đi công tác\b', text):return True
    if re.match(r'(?i)^\s*(?:độ tuổi|tuổi)\s*/\s*(?:ngoại hình|sức khỏe)[^:：]*[:：]',text):return True
    if re.match(r'(?i)^\s*(?:(?:có|sở hữu|tự trang bị|yêu cầu có)\s+(?:laptop|máy tính)(?:\s+cá nhân)?\b|(?:độ tuổi|tuổi|age)\s+(?:từ\s+)?\d+|(?:working hours|work hours|giờ làm(?: việc)?|thời gian làm việc)\b)', text):return True
    if re.fullmatch(r'(?i)\s*(?:từ\s+)?\d+\s*(?:[–~\-]|đến)\s*\d+\s*tuổi[.]?\s*',text):return True
    return bool(re.match(r'(?i)^\s*(?:lương|mức lương|salary|compensation|độ tuổi|tuổi|age|giờ làm|giờ làm việc|working hours|work hours)\s*[:：]', text))


def requiredness(text: str, section: str) -> Requiredness:
    # Structural context wins over lexical cues. Benefits/location/description
    # must never become REQUIRED merely because they contain words such as
    # "kinh nghiệm", "khả năng" or a taxonomy concept.
    if section in NON_ACTIVE_SECTIONS:
        return SECTION_REQUIREDNESS.get(section, Requiredness.INFORMATIONAL)
    if is_metadata(text) or is_exemption(text) or is_offered_benefit(text):
        return Requiredness.INFORMATIONAL
    if re.fullmatch(r'(?i)\s*your (?:insights|work|contributions) will feed directly into our\s+'
                    r'[^.!?]+[.!]?\s*', text) and not re.search(
                    r'(?i)\b(?:must|required|need to|expected to|yêu cầu|bắt buộc)\b', text):
        return Requiredness.RESPONSIBILITY
    if re.search(r'\b(?:công ty|company)\s+(?:có|has|with)\b', text, re.I):
        return Requiredness.INFORMATIONAL
    if re.match(r'\s*(?:ưu tiên|preferred)\b', text, re.I):
        return Requiredness.PREFERRED
    if re.match(r'(?i)^\s*preference\s+(?:for|given to)\s+(?:candidates|applicants)\b',text):
        return Requiredness.PREFERRED
    from app.services.source_actions import unquantified_experience
    if unquantified_experience(text):return Requiredness.PREFERRED
    optional_knowledge=re.fullmatch(
        r'(?is)\s*(?:nếu\s+)?biết\s+(?P<object>[^;\n]+?)\s+là\s+(?:một\s+)?lợi thế'
        r'\s+nhưng\s+không\s+bắt buộc[.!]?\s*',text)
    if optional_knowledge and not re.search(r'(?i)\b(?:phải|yêu cầu|bắt buộc|must|required)\b',optional_knowledge['object']):
        return Requiredness.PREFERRED
    from .source_frames import preferred_predicate
    if preferred_predicate(text):
        return Requiredness.PREFERRED
    if (re.fullmatch(r'(?is)[^()]+\(\s*not a must\s*,\s*but (?:always )?a plus\s*\)[.!]?\s*', text)
            and not re.search(r'(?i)\b(?:must|required|mandatory|bắt buộc|yêu cầu)\b', text.split('(', 1)[0])):
        return Requiredness.PREFERRED
    if (re.fullmatch(r'(?is)\s*(?:có kinh nghiệm|experience with|familiarity with)\s+[^;\n]+\s+(?:là (?:một )?(?:lợi thế|điểm cộng)|is (?:a plus|an advantage))[.!]?\s*', text)
            and not re.search(r'(?i)\b(?:must|required|mandatory|bắt buộc|yêu cầu)\b', text)):
        return Requiredness.PREFERRED
    preferred = re.search(r'\b(?:preferred|optional|nice[- ]to[- ]have|is (?:a plus|an advantage)|ưu tiên|lợi thế|điểm cộng)\b', text, re.I)
    explicit_required = re.search(r'\b(?:must|required|bắt buộc|yêu cầu|có kinh nghiệm|tốt nghiệp|ít nhất|tối thiểu|khả năng)\b', text, re.I)
    # A trailing preferred sub-condition must not downgrade the whole mandatory
    # clause (e.g. "3 năm BA, ưu tiên 1 năm EdTech"). Keep it reviewable as
    # REQUIRED; expression/constraint ambiguity is handled separately.
    if section == 'preferred' or preferred and not explicit_required:
        return Requiredness.PREFERRED
    if section in SECTION_REQUIREDNESS:
        return SECTION_REQUIREDNESS[section]
    if explicit_required:
        return Requiredness.REQUIRED
    return Requiredness.INFORMATIONAL


def evidence(document: ParsedDocument, document_id: str, start: int, end: int,
             section: str, parent: str | None = None) -> Evidence:
    block = next((b for b in document.blocks if b.start <= start and end <= b.end), None)
    item = Evidence(document_id=document_id, text=document.canonical_text[start:end], start=start, end=end,
                    section=section, block_id=block.id if block else None, page=block.page if block else None,
                    source_parent_id=parent)
    return item.validate_against({document_id: document.canonical_text})


def evidence_parts(document: ParsedDocument, document_id: str, span: ClauseSpan, parent: str) -> list[Evidence]:
    # Split audit spans at real block boundaries, never invent a page for cross-page clauses.
    cuts = {span.start, span.end}
    for block in document.blocks:
        cuts.update(p for p in (block.start, block.end) if span.start < p < span.end)
    ordered = sorted(cuts)
    return [evidence(document, document_id, a, b, span.section, parent) for a, b in zip(ordered, ordered[1:])
            if document.canonical_text[a:b].strip()]




