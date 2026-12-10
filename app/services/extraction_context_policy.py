"""Reject contextual homographs and prose promoted to technical identifiers.

Rules describe grammatical/contextual evidence, never benchmark record IDs.
"""
import re

BARE_NON_SKILLS=frozenset('by during of our which several solid high modern popular daily weekly year years meet exceed built written configure formulate respond working move know mention exceptional firm epic partners institutions components environments technologies product project clients application appreciation performance'.split())

def context_error(text,start,end,kind,canonical=None):
    surface=text[start:end];key=' '.join(surface.casefold().strip(' \t\r\n.,;:()').split())
    before=text[max(0,start-100):start];after=text[end:end+100]
    local=before+surface+after
    if kind=='SOFT_SKILL':
        from app.services.professional_traits import trait_context_is_safe
        if not trait_context_is_safe(text,start,end):
            return 'TRAIT_NAMES_ASSET_OR_SYSTEM_NOT_APPLICANT'
        predicate_prefix=re.split(r'[.!?;\n]',text[:start])[-1]
        if re.match(r'(?i)^\s*(?:(?:the|our|this|a|an|các|một)\s+)?'
                    r'(?:mô hình|hệ thống|phần mềm|nền tảng|ứng dụng|models?|systems?|software|platforms?|applications?)\s+'
                    r'(?:có|phải|cần|được|has|have|is|are|can|must|should)\b',predicate_prefix):
            return 'NONHUMAN_SUBJECT_NOT_APPLICANT_SOFT_TRAIT'
        if key in {'flexible','adaptable'} and re.match(r'(?i)\s+(?:(?:and\s+(?:flexible|adaptable)|work|working)\s+)?(?:hours?|times?|week|arrangements?|environment|architecture|workhours|work-time)\b',after):return 'SOFT_ADJECTIVE_DESCRIBES_WORK_CONDITIONS_OR_SYSTEM'
        if key=='flexible' and re.match(r'(?i)\s+working\s+with\s+remote\b',after):return 'SOFT_ADJECTIVE_DESCRIBES_WORK_CONDITIONS_OR_SYSTEM'
        if key=='creative' and re.match(r'(?i)\s+(?:solutions?|projects?|technology manager)\b',after):return 'SOFT_ADJECTIVE_DESCRIBES_PRODUCT_OR_TITLE'
        if key in {'initiative','initiatives'} and (re.search(r'(?i)\b(?:business|solutions?|data|responsibility events and)\s+$',before) or re.match(r'(?i)\s+that are part\b',after)):return 'INITIATIVE_IS_BUSINESS_PROJECT_NOT_PERSONAL_TRAIT'
        if key in {'communication','communications'} and (re.search(r'(?i)\b(?:wireless|source|sunrise)\s+$',before) or re.match(r'(?i)\s+(?:products?|systems?|office productivity)\b',after)):return 'COMMUNICATION_IS_TECHNOLOGY_OR_ORGANIZATION'
        if key=='analytical' and re.match(r'(?i)\s+platform\b',after):return 'ANALYTICAL_DESCRIBES_SYSTEM_NOT_PERSON'
    if kind!='TECHNICAL_SKILL':return None
    if key=='access' and (re.match(r'(?i)\s+to\b',after) or re.search(r'(?i)\b(?:remote computer|table)\s+$',before)):return 'ACCESS_IS_ORDINARY_ACCESS_NOT_DATABASE_TOOL'
    if key=='less' and (re.match(r'(?i)\s+(?:than|busy|time|waste|work|effort|complex|expensive|frequent)\b',after)
            or re.search(r'(?i)\b(?:more or|much|far|waste)\s+$',before)):return 'LESS_IS_COMPARATIVE_NOT_STYLESHEET'
    if key=='go' and re.match(r'(?i)-lives?\b',after):return 'GO_LIVE_IS_DEPLOYMENT_NOT_LANGUAGE'
    if key=='r' and (re.match(r'(?i)&[AD]\b|\\x[0-9a-f]{2}',after)
            or (surface=='r' and (re.search(r'(?:\b[A-Za-z]\s+){3,}$',before)
                or re.match(r'\s+[A-Za-z]\s+[A-Za-z]\b',after)))):return 'R_IS_ACRONYM_FRAGMENT_OR_ENCODING_NOISE'
    if key=='spring' and re.match(r'\s+(?:19|20)\d{2}\b',after):return 'SPRING_IS_SEASON_NOT_FRAMEWORK'
    if key=='ip' and re.match(r'(?i)\s+university\b',after):return 'IP_IS_UNIVERSITY_NAME_NOT_NETWORK_PROTOCOL'
    if key=='move' and re.match(r'(?i)\s+(?:faster|from|to)\b',after):return 'MOVE_IS_VERB_NOT_PROGRAMMING_LANGUAGE'
    if key=='solid' and re.match(r'(?i)\s+(?:knowledge|understanding|experience|system|theoretical|programming|coding)\b',after):return 'SOLID_IS_PROFICIENCY_MODIFIER_NOT_DESIGN_PRINCIPLES'
    if key=='fluent' and re.match(r'(?i)\s+(?:in|written|spoken|English|German)\b',after):return 'FLUENT_IS_PROFICIENCY_MODIFIER_NOT_TECHNOLOGY'
    if key in {'diversity and inclusion','career development','training and development','learning and development'} and re.search(r'(?i)\b(?:equal opportunity|offer|we invest|in-house|benefits?|programmes?|journey|environment and encourage)\b',local):return 'EMPLOYER_POLICY_OR_BENEFIT_NOT_SKILL'
    if key=='recruitment' and re.search(r'(?i)\b(?:process(?:ing|ed)?|applications?|agreed|consent|registered|proceedings|procedure)\b',local):return 'RECRUITMENT_PROCESS_OR_PRIVACY_NOTICE_NOT_SKILL'
    if key in {'compensation','options'} and (key=='compensation' or re.search(r'(?i)\b(?:location|stock|fitness)\s+$',before)):return 'BENEFIT_OR_LOCATION_METADATA_NOT_TECHNOLOGY'
    if key=='recruitment' and re.search(r'(?i)\b(?:personal data|data.{0,30}process|consent|application|procedure|proceedings|contact|ongoing|registered)\b|<CONTACT>',local):return 'RECRUITMENT_PROCESS_OR_PRIVACY_NOTICE_NOT_SKILL'
    if not canonical:
        if re.fullmatch(r'(?:[A-Z]\.\s*){1,3}[A-Z][a-z]+',surface):return 'PERSON_INITIALS_NOT_TECHNOLOGY'
        if (re.fullmatch(r'[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}',surface)
                and re.search(r'[A-Z]\.\s*[A-Z][a-z]+,\s*$',before)
                and re.match(r',\s*[A-Z]\.',after)):return 'PUBLICATION_AUTHOR_NOT_TECHNOLOGY'
        if key in BARE_NON_SKILLS:return 'BARE_GRAMMATICAL_OR_GENERIC_WORD_NOT_SKILL'
        if re.search(r'(?i)\b(?:equal opportunity|protected under applicable law|veteran status|gender expression|national origin)\b',local):return 'EQUAL_OPPORTUNITY_NOTICE_NOT_SKILL'
        if len(surface.split())>8 or len(surface)>100:return 'UNRESOLVED_TECHNICAL_CANDIDATE_TOO_BROAD'
        if re.search(r'[.!?]\s+[A-Z]|\\x[0-9a-fA-F]{2}',surface):return 'CANDIDATE_CROSSES_SENTENCE_OR_ENCODING_BOUNDARY'
        if re.search(r'(?i)\b(?:19|20)\d{2}\s+to\s+(?:(?:19|20)\d{2}|present)|\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+(?:19|20)\d{2}|\bG\.?P\.?A\.?\b',surface):return 'DATE_OR_GRADE_NOT_TECHNICAL_IDENTIFIER'
        if re.match(r'(?i)^(?:the|a|an|our|your|their|this|that|these|those|both|all|every|which|who|what|we|you|my|as|on|in|for|of|to|with|also|more)\s+',surface.strip()):return 'UNRESOLVED_PROSE_LEAD_IN_NOT_TECHNICAL_IDENTIFIER'
        if re.search(r'(?i)\b(?:were|was|is|are|will|could|would|should|that|which|who)\b',surface):return 'UNRESOLVED_FINITE_OR_RELATIVE_CLAUSE_NOT_IDENTIFIER'
        if re.search(r'(?i)\b(?:benefits?|holidays?|overtime pay|working from home|work from home|wellbeing programme|entertainment program|confidentiality is guaranteed|key responsibilities|location options)\b',surface):return 'BENEFIT_OR_DOCUMENT_METADATA_NOT_SKILL'
        if (re.fullmatch(r'(?i)(?:year|years)\)?|\d+(?:\.x)?(?:\s+and\s+\d+\.x)?',surface)
                or re.match(r'(?i)^\d+(?:[.,]\d+)?\s+(?:value|software)\b',surface)):return 'NUMERIC_OR_DURATION_FRAGMENT_NOT_SKILL'
    return None
