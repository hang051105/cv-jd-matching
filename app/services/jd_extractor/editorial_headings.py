"""Closed editorial label grammar; never match the content after a heading."""
import re

LABELS=(
 ('requirements',r'technical essentials|kỹ năng kỹ thuật|kiến thức nền tảng\s*\(bắt buộc\)|what we are looking for|bạn là ứng viên phù hợp nếu'),
 ('soft_skills',r'thái độ\s*(?:&|và)\s*tư duy'),
 ('requirements',r'language skills'),
 ('preferred',r'preferred plusses\s*\(nice-to-haves\)|bạn sẽ có lợi thế nếu|ưu tiên cao'),
 ('benefits',r'culture\s*(?:&|and)\s*career|why (?:work with us|choose \[org\])\??'),
 ('responsibilities',r'responsibilities merged with expectations'),
 ('requirements',r'yêu cầu chuyên môn'),
 ('soft_skills',r'phẩm chất mong muốn'),
 ('preferred',r'sẽ là lợi thế\s*\(nice to have\)'),
 ('benefits',r"why you['’]ll love(?: (?:it|working here|joining us))?"),
 ('requirements',r'(?:kỹ|kĩ) năng bắt buộc|yêu cầu khác'),
 ('responsibilities',r'a day in(?: (?:the|your) life)?'),
 ('responsibilities',r'your day[- ]to[- ]day will include'),
 ('requirements',r'we also value'),
 ('requirements',r'what (?:we (?:need|look for)|you (?:bring|provide|need)|you[’\']ll need)|who we believe you are|about you'),
 ('responsibilities',r'your (?:role encompasses|adventure(?: here)? will include|challenge)|what you will achieve|a day in your role|responsibilities\s*(?:and|&)\s*challenges'),
 ('benefits',r'extra goodies|highlights of the role|exclusive perks|perks\s*(?:and|&)\s*rewards|highlights\s*(?:and|&)\s*perks'),
 ('description',r'who we are|a bit about us|story of impact|work environment\s*&?'),
 ('benefits',r'a few extras'),
 ('requirements',r'minimum requirements?'),
 ('benefits',r'what you will gain|why join us|quyền lợi công việc'),
 ('responsibilities',r'what you will build'),
 ('application_instructions',r'apply here'),
 ('requirements',r'requirements?\s+(?:and|&)\s+(?:skills?|knowledge)(?:\s+(?:and|&)\s+(?:skills?|knowledge))?'),
 ('requirements',r'yêu cầu\s+(?:kinh nghiệm|bắt buộc)'),
 ('requirements',r'must\s*[- ]\s*have(?:\s+skills?)?|what\s+you\s+will\s+bring'),
 ('preferred',r'nice\s*[- ]\s*to\s*[- ]\s*have(?:\s+skills?)?'),
 ('requirements',r'professional\s+(?:competenc(?:ies|y)|qualifications?|skills?)'),
 ('soft_skills',r'(?:(?:strong|good|excellent)\s+)?soft\s+skills'),
 ('requirements',r'(?:job|candidate)\s+requirements?|request'),
 ('requirements',r'(?:requirements?\s+)?(?:(?:required|essential|technical|general)\s+)?(?:knowledge|skills?|qualifications?|experiences?|education)(?:\s*(?:and|&|/)\s*(?:knowledge|skills?|qualifications?|experiences?|education))*'),
 ('requirements',r'ngoại ngữ'),
 ('application_instructions',r'(?:application|submission)\s+(?:instructions?|process|procedure)|how\s+to\s+apply|hướng dẫn\s+(?:ứng tuyển|nộp\s+(?:hồ sơ|cv))|cách thức nộp hồ sơ'),
 ('information',r'thông tin cá nhân|nguồn tuyển dụng|thông tin liên hệ'),
 ('information',r'(?:(?:work|working|office)\s+)?locations?'),
 ('description',r'(?:position|job) (?:summary|overview)'),
 ('responsibilities',r'(?:role|roles|duties)\s*(?:and|&)\s*responsibilities'),
 ('requirements',r'your qualifications?'),
 ('preferred',r'(?:nice[- ]to[- ]have|preferred|desirable|desired)(?:\s+(?:skills?|qualifications?|knowledge))?(?:\s*\(optional\))?'),
 ('preferred',r"(?:(?:it['’]s|it is)\s+)?(?:a\s+)?(?:big\s+)?plus(?:\s+if\s+you)?|extra credit if you"),
 ('preferred',r'(?:điểm cộng(?:\s+nếu\s+(?:bạn|ứng viên)\s+có)?|ưu tiên\s*\(điểm cộng\)(?:\s+nếu\s+(?:bạn|ứng viên)\s+có)?)'),
 ('preferred',r'kiến thức nâng cao\s*\(lợi thế\)'),
 ('requirements',r'(?:(?:required|essential|technical|general)\s+)?(?:skills?|qualifications?|experiences?|education)(?:\s*(?:and|&|/)\s*(?:skills?|qualifications?|experiences?|education))*'),
 ('requirements',r'educational background|requirements?|yêu cầu chung|năng lực\s*/\s*(?:kỹ|kĩ) năng|kiến thức bắt buộc'),
 ('requirements',r'what\s+(?:essential\s+)?skills\s+you\s+will\s+need|you will have'),
 ('benefits',r'what do we offer\??|chế độ lương và đãi ngộ'),
 ('information',r'additional information|contact(?: information)?|hồ sơ bao gồm|the office'),
)


def employer_question(value, following):
    """A company pitch needs an actual offer in its following paragraph.

    A short 'Why X?' alone cannot identify X as an employer rather than a tool.
    """
    return bool(re.fullmatch(r'(?i)\s*why\s+[^:;!?\n]{1,60}\?\s*', value)
                and re.search(r'(?i)\b(?:we (?:offer|provide)|our (?:benefits|perks)|'
                              r'competitive (?:salary|benefits)|sponsored certifications|'
                              r'work from (?:a|our) .*office)\b', following))


def editorial_section(value):
    """Input is a normalized whole label, with terminal colon already removed."""
    return next((section for section,pattern in LABELS if re.fullmatch(pattern,value)),None)


def applicant_value_proposition(following):
    """The value proposition can be either an applicant profile or an offer."""
    first = following.lstrip(' \t\r\n•●▪*-')
    return bool(re.match(r'(?i)(?:(?:a\s+)?minimum of|at least|proficien\w* in|'
                         r'expertise in|experience with|knowledge of|'
                         r'(?:a\s+)?bachelor[’\']?s? degree)\b', first))


def outside_source_positions(text):
    """Top-level positions; quoted examples cannot open a document section."""
    depth=0
    quote=None
    outside=set()
    for index,char in enumerate(text):
        if quote:
            if char==quote:quote=None
            continue
        if depth==0:outside.add(index)
        if char in ('"','“'):quote='”' if char=='“' else char
        elif char in '([':depth+=1
        elif char in ')]':depth=max(0,depth-1)
    return outside


def application_instruction_spans(text):
    """An explicit request for application documents opens a non-scoring list.

    The subject, submission verb, document object and terminal colon are all
    required. An applicant's ability to collect business requirements is not
    an application instruction. Employer names are deliberately not matched.
    """
    pattern = (r'(?i)(?<!\w)(?:ứng viên|applicants?|candidates?)\b'
               r'[^.!?;:\n]{0,70}\b(?:cung cấp|nộp|gửi|provide|submit|send)\b'
               r'[^.!?;:\n]{0,80}\b(?:thông tin|hồ sơ|cv|résumé|resume|documents?)\b'
               r'[^.!?;:\n]{0,40}:')
    outside=outside_source_positions(text)
    spans=[m.span() for m in re.finditer(pattern, text) if m.start() in outside
            and re.search(r'(?i)\b(?:ứng tuyển|applications?|applying|hồ sơ|cv|résumé|resume)\b|'
                          r'\b(?:thông tin\s+(?:cá nhân|liên hệ)|(?:personal|contact)\s+information)\b',m.group())]
    result=[]
    for start,end in spans:
        request=re.search(r'(?i)\b(?:yêu cầu|requires?|asks?)\s*$',text[:start])
        # Retain an uncertain issuer's literal text; never guess its name by
        # consuming neighboring capitalized technology names.
        if request and request.start() in outside:start=request.start()
        result.append((start,end))
    return result
