"""Published-cache snapshot plus CV-local mention contexts and guarded spans."""
import copy
import re

from app.domain.document import ParsedDocument
from app.domain.entity import CandidateMention, NormalizationMethod
from app.services.taxonomy_service import TaxonomyService
from app.services.taxonomy_normalization import normalize_taxonomy_text, normalized_spans, contextual_alias_is_safe, contextual_concept
from app.services.jd_extractor.mentions import LEXICAL_SLASH, CAPABILITY, TEST_NAME
from app.services.jd_extractor.structure import stable_id
from .assertions import detect, CUE, NEGATION, LEARNING, ASPIRATION
from .structure import Line, evidence
from app.services.skill_candidate_policy import valid_skill_surface, duration_word, skill_context_is_safe, technical_lookup_key

CONTACT = re.compile(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?:https?://|www\.|github\.com/|linkedin\.com/)\S+', re.I)
def metric_accuracy(text: str, start: int, end: int) -> bool:
    """Accuracy of a measured output is not a person's soft skill."""
    if normalize_taxonomy_text(text[start:end]) not in {'chính xác', 'accuracy', 'precision'}:
        return False
    before, after = text[max(0, start-40):start], text[end:end+40]
    return bool(re.search(r'độ\s+$|(?:model|prediction|classification|diagnostic)\s+$', before, re.I)
                or re.match(r'\s*(?:of\b|[:=]|\d+(?:[.,]\d+)?\s*%)', after, re.I))


SKILL_TYPES = {'TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY'}



SKILLS_LINE_LABEL = re.compile(r'\s*[-•*]?\s*(?P<label>[^:\n,;]{1,40}?)\s*:\s+(?=\S)')
DOMAIN_LABEL = re.compile(r'(?:business |industry )?domains?|industr(?:y|ies)|sectors?|lĩnh vực(?: kinh doanh)?')
BUSINESS_LABEL = re.compile(r'nghiệp vụ|business(?: knowledge)?')
CONTEXT_LABEL = re.compile(r'phối hợp|collaboration|leadership|quản lý|management|làm việc nhóm|teamwork')


def top_level_items(text):
    """Comma/semicolon items, never cut inside parentheses ('teams (Singapore, Australia)')."""
    items, depth, start = [], 0, 0
    for index, char in enumerate(text):
        if char in '([':
            depth += 1
        elif char in ')]' and depth:
            depth -= 1
        elif char in ',;' and depth == 0:
            items.append((start, index))
            start = index + 1
    items.append((start, len(text)))
    if depth:
        items = [m.span() for m in re.finditer(r'[^,;]+', text)]
    return [(a, b) for a, b in items if text[a:b].strip()]

class CVMentionExtractor:
    def __init__(self, taxonomy: TaxonomyService):
        if not taxonomy.version:
            raise ValueError('Load a PUBLISHED pinned taxonomy first')
        self.version = taxonomy.version
        self.canonical, self.aliases = copy.deepcopy(taxonomy.by_canonical), copy.deepcopy(taxonomy.by_alias)
        self.terms: dict[str, dict[str, tuple[dict, NormalizationMethod]]] = {}
        for index, method in ((self.aliases, NormalizationMethod.ALIAS), (self.canonical, NormalizationMethod.EXACT)):
            for (kind, term), concept in index.items():
                self.terms.setdefault(term, {})[kind] = concept, method
        # A single-token suffix inside an unknown hyphenated identifier is
        # not a standalone name. Multiword concepts keep their existing match
        # in modifier phrases such as cross-browser compatibility.
        self.pattern = re.compile(r'(?<![\w.+#])(?:' + '|'.join(
            ('(?<!-)' if ' ' not in t else '')+re.escape(t)
            for t in sorted(self.terms,key=lambda t:(-len(t),t))) + r')(?![\w+#]|\.[\w])') if self.terms else None

    def scan(self, document: ParsedDocument, document_id: str, line: Line, parent: str,
             *, blocked: list[tuple[int, int]], allowed: set[str] | None = None,
             context_start: int | None = None) -> tuple[list[CandidateMention], bool]:
        normalized, mapping = normalized_spans(line.text)
        blocked = blocked + [m.span() for m in CONTACT.finditer(line.text)]
        lexical = [*LEXICAL_SLASH.finditer(line.text), *CAPABILITY.finditer(line.text)]
        found: list[tuple[int, int, str, dict | None, NormalizationMethod]] = []
        ambiguous = False
        reasons = {}
        from app.services.taxonomy_normalization import independent_technical_anchors,taxonomy_context_anchor,context_anchor_proof
        hits=list(self.pattern.finditer(normalized)) if self.pattern else []
        anchor_rows=[];alias_anchor_proofs={}
        for hit in hits:
            left,right=mapping[hit.start()][0],mapping[hit.end()-1][1]
            if any(left<y and x<right for x,y in blocked):continue
            if allowed is not None and 'TECHNICAL_SKILL' not in allowed:continue
            choices=self.terms[hit.group()]
            if set(choices)!={'TECHNICAL_SKILL'}:continue
            concept,method=choices['TECHNICAL_SKILL']
            resolved=contextual_concept(line.text[left:right],concept,self.canonical,line.text,left,right)
            anchor_rows.append((left,right,'TECHNICAL_SKILL',resolved,method))
        independent_anchors=independent_technical_anchors(line.text,anchor_rows)
        from app.services.interaction_frames import interaction_frames,singular_role_title,POLICY as INTERACTION_POLICY
        interactions=interaction_frames(line.text) if allowed is None or 'SOFT_SKILL' in allowed else []

        def free(a: int, b: int) -> bool:
            return not any(a < y and x < b for x, y in blocked)

        for match in hits:
            a, b = mapping[match.start()][0], mapping[match.end() - 1][1]
            if not free(a, b) or normalize_taxonomy_text(line.text[a:b]) != match.group():
                continue
            if any(p.start() <= a < p.end() and p.span() != (a, b) for p in lexical):
                continue
            choices = self.terms[match.group()]
            kinds = set(choices) if allowed is None else set(choices) & allowed
            if TEST_NAME.fullmatch(line.text[a:b]):
                kinds &= {'CERTIFICATION'}
            if len(kinds) > 1:
                if line.section == 'EDUCATION' and 'MAJOR' in kinds:
                    kinds = {'MAJOR'}
                elif (kinds == {'MAJOR', 'TECHNICAL_SKILL'}
                        and not re.search(r'(?i)(?:ngành|chuyên ngành|tốt nghiệp|major|degree in)\s*(?:học\s*)?$', line.text[:a])):
                    # Outside education, 'kinh nghiệm phân tích dữ liệu' is the skill;
                    # a study cue ('chuyên ngành …') still names the major.
                    kinds = {'TECHNICAL_SKILL'}
                elif re.search(r'(?i)\b(?:industry|sector|lĩnh vực|ngành)\s*:\s*$', line.text[:a]) and 'INDUSTRY' in kinds:
                    kinds = {'INDUSTRY'}
                else:
                    ambiguous = True
            for kind in sorted(kinds):
                if not valid_skill_surface(line.text[a:b],kind) or (kind=='TECHNICAL_SKILL' and duration_word(line.text,a,b)):
                    continue
                if kind == "SOFT_SKILL" and metric_accuracy(line.text, a, b):
                    continue
                if (kind == 'DEGREE' and line.section != 'EDUCATION'
                        and re.fullmatch(r'(?i)k[ỹĩ]\s+s[ưu]', line.text[a:b].strip())
                        and not re.search(r'(?i)(?:tốt nghiệp|bằng|học vị|văn bằng|degree)\s*(?:là\s*)?$', line.text[:a])):
                    # 'Kỹ sư dữ liệu với 4 năm…' names an occupation; only a degree cue or
                    # the education section makes 'Kỹ sư' the engineering degree.
                    continue
                concept, method = choices[kind] if len(kinds) == 1 else (None, NormalizationMethod.UNRESOLVED)
                resolved = contextual_concept(line.text[a:b], concept, self.canonical, line.text, a, b)
                if resolved is not concept:
                    concept, method = resolved, NormalizationMethod.ALIAS if resolved else NormalizationMethod.UNRESOLVED
                if concept and method == NormalizationMethod.ALIAS and not contextual_alias_is_safe(
                        line.text[a:b], concept['canonical'], line.text, a, b,source_section=line.section):
                    anchor=taxonomy_context_anchor(line.text,a,b,concept,independent_anchors)
                    if anchor and contextual_alias_is_safe(line.text[a:b],concept['canonical'],line.text,a,b,
                            concept_group=concept.get('group'),context_anchor=anchor):
                        alias_anchor_proofs[a,b,kind]=context_anchor_proof(anchor,line.start)
                    else:concept,method=None,NormalizationMethod.UNRESOLVED
                if not skill_context_is_safe(line.text,a,b,kind,(concept or {}).get('canonical'),section=line.section):continue
                found.append((a, b, kind, concept, method))
                reasons[a,b,kind] = "CV_TAXONOMY"

        for frame in interactions:
            if not free(frame.predicate_start,frame.predicate_end):continue
            owner=self.canonical.get(('SOFT_SKILL',normalize_taxonomy_text('Hợp tác')))
            found=[row for row in found if not (frame.predicate_start<row[1] and row[0]<frame.predicate_end)]
            found.append((frame.predicate_start,frame.predicate_end,'SOFT_SKILL',owner,
                          NormalizationMethod.ALIAS if owner else NormalizationMethod.UNRESOLVED))
            reasons[frame.predicate_start,frame.predicate_end,'SOFT_SKILL']='CV_INTERACTION_PREDICATE'
            for a,b in frame.members:
                if not free(a,b):continue
                key=('ROLE',normalize_taxonomy_text(singular_role_title(line.text[a:b])))
                recipient=self.canonical.get(key) or self.aliases.get(key)
                found=[row for row in found if not (a<=row[0] and row[1]<=b and (row[2]=='ROLE' or row[3] is None))]
                found.append((a,b,'ROLE',recipient,NormalizationMethod.ALIAS if recipient else NormalizationMethod.UNRESOLVED))
                reasons[a,b,'ROLE']='CV_INTERACTION_CONTEXT_ARGUMENT'

        from app.services.driver_licenses import license_spans,canonical_license
        for a,b,grade in license_spans(line.text):
            if not free(a,b) or (allowed is not None and 'CERTIFICATION' not in allowed):continue
            concept=self.canonical.get(('CERTIFICATION',normalize_taxonomy_text(canonical_license(grade)))) if grade else None
            found=[row for row in found if not (a<row[1] and row[0]<b)]
            method=(NormalizationMethod.EXACT if concept and normalize_taxonomy_text(line.text[a:b])==normalize_taxonomy_text(concept['canonical'])
                    else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED)
            found.append((a,b,'CERTIFICATION',concept,method))
            reasons[a,b,'CERTIFICATION']='CV_DRIVER_LICENSE_CONTEXT'

        def add(a: int, b: int, kind: str, reason='CV_CONTEXT_RULE') -> None:
            if a >= b or not free(a, b) or (allowed is not None and kind not in allowed):
                return
            if not valid_skill_surface(line.text[a:b],kind) or (kind=='TECHNICAL_SKILL' and duration_word(line.text,a,b)):
                return
            if kind == "SOFT_SKILL" and metric_accuracy(line.text, a, b):
                return
            from app.services.semantic.guards import meaningful
            if not meaningful(line.text[a:b]):return
            if any(a < y and x < b for x, y, *_ in found):
                return
            key = kind, technical_lookup_key(line.text[a:b]) if kind=='TECHNICAL_SKILL' else normalize_taxonomy_text(line.text[a:b])
            concept = self.canonical.get(key) or self.aliases.get(key)
            method = NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
            if concept and normalize_taxonomy_text(line.text[a:b])!=key[1]:method=NormalizationMethod.ALIAS
            resolved = contextual_concept(line.text[a:b], concept, self.canonical, line.text, a, b)
            if resolved is not concept:
                concept, method = resolved, NormalizationMethod.ALIAS if resolved else NormalizationMethod.UNRESOLVED
            if (concept and method == NormalizationMethod.ALIAS and not contextual_alias_is_safe(
                    line.text[a:b], concept['canonical'], line.text, a, b)):
                concept, method = None, NormalizationMethod.UNRESOLVED
            if not skill_context_is_safe(line.text,a,b,kind,(concept or {}).get('canonical'),section=line.section):return
            found.append((a, b, kind, concept, method))
            reasons[a,b,kind] = reason

        for pattern, kind in ((LEXICAL_SLASH, 'TECHNICAL_SKILL'), (CAPABILITY, 'CAPABILITY'), (TEST_NAME, 'CERTIFICATION')):
            for match in pattern.finditer(line.text):
                add(*match.span(), kind, 'CV_SPECIAL_TOKEN')
        for match in re.finditer(r'(?i:\b(?:using|used|learning|know|sử dụng|đang học|tìm hiểu|thành thạo)\s+)(?P<term>[A-Za-z][\w.+#-]*)', line.text):
            add(*match.span('term'), 'TECHNICAL_SKILL', 'CV_ASSERTION_CUE')
        if line.section in ('WORK_EXPERIENCE','PROJECTS'):
            for group in re.finditer(r'\([^()]+\)',line.text):
                for match in re.finditer(r'(?<![\w])(?:[A-Z][A-Za-z0-9.+#-]*)(?:\s+[A-Z][A-Za-z0-9.+#-]*){0,2}(?![\w])',group.group()):
                    add(group.start()+match.start(),group.start()+match.end(),'TECHNICAL_SKILL','CV_NAMED_LIST')
            for match in re.finditer(r'\b(?:bằng|using|with)\s+(?P<term>[A-Z][A-Za-z0-9.+#-]+)',line.text):
                a,b=match.span('term')
                if line.text[a:b].endswith('.'):b-=1
                add(a,b,'TECHNICAL_SKILL','CV_NAMED_LIST')
        label_kind = None
        technical_languages=line.section=='LANGUAGES' and allowed is not None and 'TECHNICAL_SKILL' in allowed
        if line.section == 'SKILLS' or technical_languages:
            # Retain unknown list items, not every word in assertion prose.
            # The explicit cue scanner above already handles learning/using X.
            # The line's sub-label types every item on the line (20/11/2026):
            # domains/industry name industries; people, leadership and product labels
            # describe context, so their unknown items are not technical skills (reviewed
            # soft skills are still found by the taxonomy scan above).
            line_label = SKILLS_LINE_LABEL.match(line.text)
            label_kind = None
            if line_label:
                head = normalize_taxonomy_text(line_label.group('label'))
                label_kind = ('INDUSTRY' if DOMAIN_LABEL.fullmatch(head) else 'BUSINESS' if BUSINESS_LABEL.fullmatch(head)
                              else 'CONTEXT' if CONTEXT_LABEL.fullmatch(head) else None)
            for a, b in top_level_items(line.text):
                while a < b and line.text[a] in ' \t-•*':
                    a += 1
                while b > a and (line.text[b - 1].isspace() or line.text[b - 1] in '.:'):
                    b -= 1
                # A bracket whose pair is on another line is not part of the item.
                if line.text[a:a + 1] == '(' and ')' not in line.text[a:b]:
                    a += 1
                if line.text[b - 1:b] == ')' and '(' not in line.text[a:b]:
                    b -= 1
                # 'SQL: Complex joins' - the sub-label is found separately; the
                # first list item after it is an item of its own.
                label = re.match(r'[^:\n]{1,40}?:\s+(?=\S)', line.text[a:b])
                if label:
                    a += label.end()
                    # A nested label ('Nghiệp vụ: Ngân hàng số: chuyển khoản') is an item too.
                    nested = re.match(r'(?P<item>[^:\n]{1,40}?)\s*:\s+(?=\S)', line.text[a:b])
                    if nested and label_kind != 'CONTEXT':
                        add(a, a + nested.end('item'), 'TECHNICAL_SKILL', 'CV_TYPED_SECTION')
                        a += nested.end()
                if a >= b:
                    continue
                kind = 'TECHNICAL_SKILL'
                if label_kind == 'CONTEXT':
                    b = a + len(re.sub(r'\s*\([^()]*\)?\s*$', '', line.text[a:b]))
                    # A team size is a fact, not the skill: keep 'Dẫn dắt nhóm' from
                    # 'Dẫn dắt nhóm 6 người'; 'Team of 4' leaves only a generic noun.
                    quantity = re.search(r'\s*(?:of\s+)?\d+\s*(?:người|people|persons?|members?|thành viên|nhân sự|engineers?|analysts?)?\s*$', line.text[a:b], re.I)
                    if quantity:
                        b = a + quantity.start()
                    value = line.text[a:b].strip()
                    if (not value or re.search(r'\d', value) or re.fullmatch(r'[A-Z]{1,4}(?:\s*/\s*[A-Z]{1,4})*', value)
                            or re.fullmatch(r'(?i)(?:a\s+)?(?:team|teams|nhóm|phòng|group)', value)):
                        continue
                    kind = 'SOFT_SKILL'
                if label_kind == 'INDUSTRY':
                    kind = 'INDUSTRY'
                elif label_kind == 'BUSINESS':
                    key = ('INDUSTRY', normalize_taxonomy_text(line.text[a:b]))
                    if self.canonical.get(key) or self.aliases.get(key):
                        kind = 'INDUSTRY'
                prefix = re.match(r'(?i)(?:kỹ|kĩ) năng\s+', line.text[a:b])
                if prefix:
                    a += prefix.end()
                if not CUE.search(line.text[a:b]) or (prefix and not re.search('|'.join((NEGATION,LEARNING,ASPIRATION)),line.text[a:b],re.I)):
                    add(a, b, 'CAPABILITY' if prefix else kind, 'CV_TYPED_SECTION')
        from app.services.source_candidates import candidates
        for item in (candidates(line.text,skill_section=line.section=='SKILLS') if label_kind != 'CONTEXT' else ()):
            add(item.start,item.end,item.kind,'CV_SOURCE_STRUCTURE')
        for match in re.finditer(r'(?i)\b(?:industry|sector|lĩnh vực)\s*:\s*(?P<term>[^;]+)', line.text):
            add(*match.span('term'), 'INDUSTRY')
        for match in re.finditer(r'(?i)\b(?:major|chuyên ngành)\s*:\s*(?P<term>[^;]+)', line.text):
            add(*match.span('term'), 'MAJOR')
        for match in re.finditer(r'(?i)\b(?:degree|bằng cấp)\s*:\s*(?P<term>[^;]+)', line.text):
            add(*match.span('term'), 'DEGREE')
        if line.section in ('CERTIFICATIONS', 'LANGUAGES') and not technical_languages and not found and any(c.isalpha() for c in line.text):
            if line.section=='LANGUAGES' and (len(line.text.split())>5 or re.search(r'[.!?]|\b(?:tham gia|hỗ trợ|tổ chức|công cộng|quả)\b',line.text,re.I)):
                return [],False
            if context_start is not None and context_start < line.start:
                # A wrapped tail ('liệu kỹ thuật', 'cơ bản') continues the previous
                # entry; it is not another language or certificate.
                return [],False
            # Explicit section membership supplies a type, not a concept. Keep an
            # unrecognized entry auditable rather than inventing taxonomy knowledge.
            a, b = 0, len(line.text)
            prefix = re.match(r'\s*[-•*]?\s*', line.text)
            a = prefix.end()
            year = re.match(r'(?:19|20)\d{2}\s*\n\s*', line.text[a:])
            if year:
                a += year.end()
            cue = CUE.match(line.text, a)
            if cue:
                a = cue.end()
            while a < b and line.text[a].isspace():
                a += 1
            kind = 'CERTIFICATION' if line.section == 'CERTIFICATIONS' else 'LANGUAGE'
            add(a, b, kind)
        action = re.match(r'(?i)\s*[-•*]?\s*(?P<term>(?:phân tích|đề xuất|cải tiến|analy[sz]ed|proposed|improved)\b[^\n]+)', line.text) if line.section in ('WORK_EXPERIENCE','PROJECTS') and not blocked else None
        if action and not found:
            add(*action.span('term'), 'CAPABILITY', 'CV_ACTION')
        result = []
        context_start = line.start if context_start is None else context_start
        assertion_text = document.canonical_text[context_start:line.end]
        offset = line.start - context_start
        for a, b, kind, concept, method in sorted(found, key=lambda v: (v[0], v[1], v[2])):
            ev = evidence(document, document_id, line.start + a, line.start + b, line.section, parent)
            context=next((frame for frame in interactions if any(left<=a and b<=right for left,right in frame.members)),None)
            owner=next((frame for frame in interactions if (a,b)==(frame.predicate_start,frame.predicate_end)),None)
            assertion='USED' if action and kind=='CAPABILITY' and action.span('term')==(a,b) else detect(assertion_text, offset+a,offset+b,line.section,kind)
            metadata=alias_anchor_proofs.get((a,b,kind),{}) if concept else {}
            detection=[reasons.get((a,b,kind),'CV_CONTEXT_RULE')]
            from app.services.software_classes import TOOL_CLASSES,usage_intent
            if concept and concept['canonical'] in TOOL_CLASSES and not usage_intent(line.text,a,b):
                detection.append('CV_SOFTWARE_CLASS_OBJECT_CONTEXT')
            if context:
                assertion='UNKNOWN'
                if 'CV_INTERACTION_CONTEXT_ARGUMENT' not in detection:detection.append('CV_INTERACTION_CONTEXT_ARGUMENT')
                metadata={**metadata,'interaction_policy':INTERACTION_POLICY,
                    'interaction_owner_id':stable_id('cvmention',document_id,line.start+context.predicate_start,line.start+context.predicate_end,'SOFT_SKILL')}
            elif owner:
                if line.section in ('WORK_EXPERIENCE','PROJECTS') and assertion not in ('NEGATED','LEARNING','ASPIRATIONAL'):
                    assertion='USED'
                elif line.section=='SKILLS' and assertion=='UNKNOWN':assertion='STATED'
            result.append(CandidateMention(id=stable_id('cvmention', document_id, ev.start, ev.end, kind),
                entity_type=kind, surface=ev.text, concept_id=concept['concept_id'] if concept else None,
                canonical_name=concept['canonical'] if concept else None, normalization_method=method,
                normalization_score=1.0 if concept else None, evidence=ev, detection_reasons=detection,
                detection_metadata=metadata,assertion=assertion))
        return result, ambiguous
