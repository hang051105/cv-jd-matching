"""Shared validity guards for all skill detection paths; never resolve concepts."""
import re
from app.services.source_candidates import GRAMMATICAL_ITEMS

SKILL_TYPES={'TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY'}
ROLE_NAME=re.compile(r'(?i)^(?:(?:junior|senior|lead|principal|technical|software|test|automation|systems?|support|application|full.stack|data|cloud|web|mobile)\s+)*(?:developer|programmer|analyst|consultant|architect|engineer|administrator)$')

def mixed_role_list(text):
    """A title/metadata slash list is not an open-ended technology list."""
    return '/' in text and any(ROLE_NAME.fullmatch(p.strip()) for p in text.split('/'))

def technical_lookup_key(surface):
    """Recognize notation without changing taxonomy identities/source offsets."""
    from app.services.taxonomy_normalization import normalize_taxonomy_text
    if re.fullmatch(r'(?i)(?:Oracle\s+)?PL[-/]SQL',surface.strip()):return 'pl/sql'
    return normalize_taxonomy_text(surface)

def product_alias_context_is_safe(text,start,end,kind,canonical=None,*,section=None):
    """A product/profession homonym needs typing context, not just an alias."""
    if kind!='TECHNICAL_SKILL' or canonical!='Adobe Illustrator' or text[start:end].casefold().strip()!='illustrator':return True
    if section=='SKILLS':return True
    if re.search(r'(?i)\b(?:hiring|looking for|as|position|role|vị trí|họa sĩ|tuyển(?: dụng)?)\s+(?:an?\s+)?$',text[:start]):return False
    return bool(re.search(r'(?i)\b(?:adobe|photoshop|figma|indesign|coreldraw|phần mềm|software|tools?|công cụ|thành thạo|sử dụng|proficien\w*|use(?:d|s)?|using|worked with)\b',text[max(0,start-100):end+100]))


# 'a robust creative culture', 'creative hackathons', 'passion projects' and
# 'a team that's passionate about...' describe the company or a thing, not the
# applicant ('a creative thinker', 'a proactive approach' still do).
SOFT_MODIFIED_THING = re.compile(r'(?i)\s+(?:cultures?|environments?|atmosphere|workplaces?|work environment|teams?|'
                                 r'compan(?:y|ies)|hackathons?|events?|projects?|industr(?:y|ies)|spaces?|communit(?:y|ies)|'
                                 r'offices?|agenc(?:y|ies)|studios?|brands?|start-?ups?|organi[sz]ations?)\b')
SOFT_ORGANISATION_SUBJECT = re.compile(r"(?i)\b(?:team|teams|company|we|culture|organi[sz]ation|community|people)\s+"
                                       r"(?:that'?s|that\s+is|that\s+are|who\s+are|which\s+is|is|are)\s+"
                                       r"(?:(?:very|truly|highly|deeply|so)\s+)?$")


# 'Experience working in global or multicultural collaboration environments' and
# 'comfortable in team leadership environments' put the applicant in that setting;
# 'guiding creative teams' or 'a creative environment' do not.
SOFT_APPLICANT_CUE = re.compile(r'(?i)\b(?:experience[ds]?|comfortable|thrive|thriving)\s+(?:working\s+)?(?:in|with|within)\s+'
                                r'(?:(?:a|an|the)\s+)?(?:[\w-]+\s+(?:or|and)\s+)?(?:[\w-]+\s+){0,2}$')

# 23/11/2026: a soft-skill word that qualifies a work product or a technical
# action is not a personal quality: 'analytical solutions', 'analytical work',
# 'confident with joins', 'write complex SQL independently'.
SOFT_QUALIFIED_PRODUCT = re.compile(r'(?i)\s+(?:solutions?|work|tasks?|reports?|reporting|outputs?|insights?|tools?|'
                                    r'models?|methods?|techniques?|frameworks?|dashboards?|platforms?|pipelines?|'
                                    r'workflows?|use cases?|requirements?|capabilities|productivity|efficiency|results?|data)\b')
SOFT_PROFICIENCY_OBJECT = re.compile(r'(?i)\s+(?:with|in|using|at)\s+(?!(?:a|an|the)?\s*(?:team|teams|group|people|others|'
                                     r'public|front of|ambiguity|change|pressure|uncertainty|fast-paced)\b)')
SOFT_WORK_VERB = re.compile(r"(?i)\b(?:work|works|working|worked|operate|operating|function|functioning|act|acting|"
                            r"perform|performing|think|thinking|learn|learning|study|studying|manage|managing|"
                            r"làm việc|tự)\b(?:\s+\S+){0,4}\s*$")


def soft_skill_describes_person(text,start,end):
    if SOFT_MODIFIED_THING.match(text,end) and not SOFT_APPLICANT_CUE.search(text[max(0,start-120):start]):return False
    if SOFT_ORGANISATION_SUBJECT.search(text[max(0,start-60):start]):return False
    surface=text[start:end].strip()
    single=bool(re.fullmatch(r"[A-Za-z][a-z-]+",surface))
    if single and SOFT_QUALIFIED_PRODUCT.match(text,end) and re.fullmatch(r'(?i)\w+(?:al|ive|ic)',surface):return False
    if single and surface.casefold() in ('confident','comfortable') and SOFT_PROFICIENCY_OBJECT.match(text,end):return False
    if single and surface.casefold().endswith('ly'):
        clause=re.split(r'[.;:\n,]',text[:start])[-1]
        if clause.strip() and not SOFT_WORK_VERB.search(clause):return False
    return True


def skill_context_is_safe(text,start,end,kind,canonical=None,*,section=None):
    from app.services.extraction_context_policy import context_error
    if context_error(text,start,end,kind,canonical):return False
    if not product_alias_context_is_safe(text,start,end,kind,canonical,section=section):return False
    surface=text[start:end];key=surface.casefold().strip();before=text[:start]
    if kind=='ROLE' and canonical=='Manager':
        usage=re.search(r'(?i)\b(?:using|use|sử dụng|work(?:ing)? with|experience with|kinh nghiệm(?: làm việc)? với|knowledge of|kiến thức về)\b[^.;\n]{0,80}$',before)
        explicit=re.search(r'(?i)\b(?:as|roles?|positions?|vị trí|vai trò)\s+(?:an?\s+)?$',before)
        if usage and not explicit:return False
    if kind=='ROLE' and not canonical:
        if (len(surface.split())>8 or re.match(r'(?i)^(?:to|but|could|will|is|are|requires?|please|overview|model\s+for|a\s+completed|[A-F][+]?(?:\s+average)?)\b',surface)
                or re.search(r'(?i)\b(?:requires?|will|please|based on|could|immediately)\b',surface)):
            return False
    if kind=='INDUSTRY':
        if key=='education' and not re.search(r'(?i)\b(?:industry|sector|domain|lĩnh vực|ngành)\b',text[max(0,start-30):end+30]):return False
        if not canonical:
            labelled=bool(re.search(r'(?i)\b(?:industry|sector|domain|lĩnh vực|ngành)\s*:\s*$',before))
            declared=bool(re.search(r'(?i)\b(?:ngành|industr(?:y|ies)|sectors?)\s*:?\s*$',before)
                          or re.match(r'(?i)\s+(?:industr(?:y|ies)|sectors?)\b',text[end:]))
            named=len(surface.split())<=4 and (any(c.isupper() or c.isdigit() for c in surface)
                or bool(re.search(r'(?i)\b(?:lĩnh vực|ngành)\s+$',before)))
            if not labelled and not named and not declared:return False
        if key in {'business','financial','construction','wholesale','media','medical','bank'}:
            if not re.search(r'(?i)\b(?:industry|sector|domain|lĩnh vực|ngành|services|providers)\b',text[max(0,start-60):end+60]):return False
    if kind=='LANGUAGE' or (kind=='TECHNICAL_SKILL' and not canonical):
        if re.match(r'(?i)\s+(?:Nadu|University|cars?|(?:\w+\s+){0,2}(?:manufacturer|specialist))\b',text[end:]):return False
    if kind=='MAJOR' and key in {'business','electrical'}:
        if not re.search(r'(?i)\b(?:degree|bachelor|master|education|university|college|major|chuyên ngành|bằng|tốt nghiệp)\b',text[max(0,start-80):end+30]):return False
    if kind=='CERTIFICATION' and not canonical and re.match(r'(?i)^(?:will|would|into|to|is|are|only)\b',surface):return False
    if kind not in SKILL_TYPES:return True
    if kind=='SOFT_SKILL' and not soft_skill_describes_person(text,start,end):return False
    # 'Đã được đào tạo' is passive: the person received training, which is
    # not the competency of training others. 'chịu được áp lực' is not passive.
    if (kind!='TECHNICAL_SKILL' and surface[:1].islower()
            and re.search(r'(?i)(?:^|[\n.;:•-]\s*|\b(?:đã|đang|sẽ|từng|chưa|không)\s+)(?:được|bị)\s+$',before)):return False
    if kind=='TECHNICAL_SKILL':
        # Case-sensitive architectural acronym: rejecting normalization alone
        # would leave an unsupported taxonomy proposal for the ordinary word.
        if key=='rest' and surface!='REST':return False
        if key=='go' and surface==surface.lower() and (re.search(r'(?i)\b(?:one|a|let)\s+$',before) or re.match(r'\s+to\b',text[end:],re.I)):return False
        if key=='aurora' and canonical=='Amazon Aurora':
            local=text[max(0,start-70):end+70]
            if re.search(r'(?i)\bSAP\b',local) and not re.search(r'(?i)\b(?:AWS|Amazon|RDS|MySQL|PostgreSQL)\b',local):return False
        if key=='access' and surface==surface.lower() and not canonical:return False
        if key=='led' and surface!='LED' and not re.search(r'(?i)\b(?:diodes?|circuits?|displays?|lighting)\b',text):return False
        if not canonical and re.fullmatch(r'(?:[A-Z]\.\s*){1,3}[A-Z][a-z]{2,}',surface):return False
        if not canonical and re.search(r'(?i)\b(?:throughout|based in|located in|location\s*:)\b[^.;\n]{0,70}$',before):return False
    return True

def valid_skill_surface(surface,kind):
    if kind not in SKILL_TYPES:return True
    value=' '.join(surface.strip(' \t\r\n.,:;()').split()).casefold()
    if not value or not any(c.isalpha() for c in value):return False
    if kind=='TECHNICAL_SKILL' and value in GRAMMATICAL_ITEMS:return False
    if kind=='TECHNICAL_SKILL' and re.fullmatch(r'(?:làm việc|work(?:ing)?(?: experience)?)',value):return False
    # List terminators carry no independent competency. Dots in real product
    # names (e.g. usertesting.com) remain valid.
    if re.fullmatch(r'(?:v\s*\.?\s*v|etc|et cetera|and so on|and so forth)\.?',value):return False
    if kind=='TECHNICAL_SKILL' and (value in {'use','maintain','description','responsibilities'} or ROLE_NAME.fullmatch(value)):return False
    # Template fields and duration fragments are evidence metadata, not skills.
    if re.fullmatch(r'(?:experience\s+)?level(?:\s*:\s*.*)?',value):return False
    if re.fullmatch(r'(?:less than\s+)?\d+(?:\.\d+)?\+?\s*(?:years?|months?|năm|tháng)',value):return False
    if re.fullmatch(r'<[^>]+>',value):return False
    return True

def duration_word(text,start,end):
    """Disambiguate technology names such as Less from ordinary duration prose."""
    return (text[start:end].casefold()=='less' and
        bool(re.match(r'\s+than\s+\d+(?:\.\d+)?\s*(?:years?|months?|days?|năm|tháng)\b',text[end:],re.I)))
