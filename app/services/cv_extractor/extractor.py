"""CV-local fact extraction. No database, JD input, durations or match decisions."""
import re

from app.domain.candidate import (
    CVExtractionResult, EmploymentFact, ProjectFact, EducationFact,
    CertificationFact, LanguageFact,
)
from app.domain.common import CandidateAssertion as A, ReviewItem
from app.domain.document import ParsedDocument
from app.domain.entity import CandidateMention
from app.services.taxonomy_service import TaxonomyService
from app.services.taxonomy_normalization import normalize_taxonomy_text
from app.services.jd_extractor.structure import stable_id
from .assertions import employment_type, OBTAINED, LEARNING, narrative_assertion, limited_proficiency
from .consistency import validate_result, attached_score
from .dates import item_dates, RANGE
from .mentions import CVMentionExtractor, SKILL_TYPES
from .structure import EXTRACTOR_VERSION, evidence, segment, heading, is_item_header, project_title_after_role
from .structural import structural_fields, profile_line


def single_reference(mentions, kind):
    candidates = [m for m in mentions if m.entity_type.value == kind]
    identities = {m.concept_id or m.surface.casefold() for m in candidates}
    return candidates[0].id if len(identities) == 1 else None


class CVExtractor:
    """Use one immutable snapshot of an already loaded, published taxonomy."""

    def __init__(self, taxonomy: TaxonomyService, *, semantic=None):
        from app.services.semantic.suggestions import ConceptSuggestions
        self.suggestions = ConceptSuggestions(taxonomy, semantic)
        from app.services.semantic.sections import SectionClassifier
        self.sections = SectionClassifier(semantic)
        self.scanner = CVMentionExtractor(taxonomy)

    def extract(self, document: ParsedDocument, *, document_id: str) -> CVExtractionResult:
        document = ParsedDocument.model_validate(document.model_dump())
        result = CVExtractionResult(document_id=document_id,
            taxonomy_version=self.scanner.version, extractor_version=EXTRACTOR_VERSION,
            warnings=list(document.warnings))
        from app.services.semantic.sections import heading_shaped
        overrides,source_lines,offset = {},[],0
        for raw in document.canonical_text.splitlines(keepends=True):
            source_lines.append((offset,raw.rstrip('\r\n')));offset+=len(raw)
        heading_candidates=[]
        for i,(start,text) in enumerate(source_lines):
            if heading(text) or not heading_shaped(text) or len(text.split())<2:
                continue
            if i and source_lines[i-1][1].strip() and not text.rstrip().endswith(':'):
                continue
            context='\n'.join(line for _,line in source_lines[i+1:i+4])
            block=next((b for b in document.blocks if b.start<=start<b.end),None)
            if block and block.text.strip()!=text.strip():continue
            if re.search(r'(?i)\b(?:engineer|developer|tester|analyst|thực tập sinh)\b',text):continue
            heading_candidates.append((start,text,context))
        decisions=self.sections.classify_many([(t,c) for _,t,c in heading_candidates],kind='CV',minimum=.70,margin=.10)
        for (start,text,context),decision in zip(heading_candidates,decisions):
            if decision:
                overrides[start]=decision.label
                result.review_items.append(ReviewItem(id=stable_id('cvsection',document_id,start),
                    message='SEMANTIC_SECTION_APPLIED: '+text,source_id=document_id,mandatory=False,
                    resolved=True,details={**decision.details(),'review_status':'AUTOMATIC',
                        'evidence':evidence(document,document_id,start,start+len(text),'heading').model_dump(mode='json')}))
        known_skill_terms={term for term,choices in self.scanner.terms.items()
            if any(kind in SKILL_TYPES for kind in choices)}
        known_roles={term for term,choices in self.scanner.terms.items() if 'ROLE' in choices}
        from app.services.role_acronyms import role_header_keys
        known_roles.update(role_header_keys(self.scanner.canonical,known_skill_terms))
        source_items=segment(document,overrides,known_skill_terms)
        for item in source_items:
            parent = stable_id('cvitem', document_id, item.section, item.lines[0].start, item.lines[-1].end)
            company, school, position, blocked, headers = structural_fields(item,known_roles)
            first_text = item.lines[0].text
            from .structural import action_sentence
            project_named = (item.section == 'PROJECTS' and len(item.lines) > 1
                and not action_sentence(first_text)
                and not re.match(r'(?i)^(?:tech(?:nology)? stack|technologies|công nghệ|skills)\s*:', first_text)
                and normalize_taxonomy_text(first_text) not in known_skill_terms)
            owns_skill_defaults = bool(position or (company and any(RANGE.search(line.text) for line in item.lines)) or project_named)
            local, per_line, item_evidence = [], [], []
            context_start = item.lines[0].start
            for index, line in enumerate(item.lines):
                if profile_line(document, document_id, line, result.profile):
                    continue
                # Whole original line evidence keeps local relation ownership; mention
                # evidence independently retains its block/page when available.
                ev = evidence(document, document_id, line.start, line.end, item.section, parent)
                item_evidence.append(ev)
                allowed = {'ROLE'} if index in headers else None
                if item.section in ('WORK_EXPERIENCE', 'PROJECTS') and allowed is None:
                    allowed = SKILL_TYPES | {'INDUSTRY', 'CERTIFICATION', 'LANGUAGE'}
                elif item.section == 'SKILLS':
                    # 'Skills: English, Python' lists a natural language too; only a
                    # reviewed LANGUAGE concept is admitted, never a typed fallback.
                    allowed = SKILL_TYPES | {'LANGUAGE'}
                    # 'Lĩnh vực: Bảo hiểm, Ngân hàng' inside Skills names industries.
                    if re.search(r'(?i)(?:^|[\n•*-]\s*)(?:(?:business |industry )?domains?|industr(?:y|ies)|sectors?|lĩnh vực(?: kinh doanh)?|nghiệp vụ|business(?: knowledge)?)\s*:', line.text):
                        allowed = allowed | {'INDUSTRY'}
                    # 'English: IELTS 6.5' keeps its test and score. Only a reviewed
                    # language-test certificate (taxonomy group CERT_LANGUAGE) opens
                    # certificates here, so tool names do not become credentials.
                    from app.services.taxonomy_normalization import normalized_spans
                    normalized,_=normalized_spans(line.text)
                    for hit in self.scanner.pattern.finditer(normalized) if self.scanner.pattern else []:
                        certificate=self.scanner.terms[hit.group()].get('CERTIFICATION')
                        if certificate and (certificate[0] or {}).get('group')=='CERT_LANGUAGE':
                            allowed=allowed|{'CERTIFICATION'}
                            break
                elif item.section == 'EDUCATION':
                    allowed = {'DEGREE', 'MAJOR'}
                    # \s+: a narrow column wraps 'Cử\nnhân' inside one joined line.
                    if index>0 and not re.search(r'(?i)\b(?:degree|major|bằng|chuyên\s+ngành|cử\s+nhân|thạc\s+sĩ|tiến\s+sĩ|kỹ\s+sư|bachelor|master)\b',line.text):
                        allowed = SKILL_TYPES
                elif item.section == 'CERTIFICATIONS':
                    allowed = {'CERTIFICATION'}
                elif item.section == 'LANGUAGES':
                    allowed = {'LANGUAGE', 'CERTIFICATION'}
                    # "Languages" can enumerate programming languages. Admit
                    # technical types only when this line contains a reviewed
                    # technical name, while retaining natural-language matches.
                    from app.services.taxonomy_normalization import normalized_spans
                    normalized,mapping=normalized_spans(line.text)
                    for hit in self.scanner.pattern.finditer(normalized) if self.scanner.pattern else []:
                        choices=self.scanner.terms[hit.group()]
                        a,b=mapping[hit.start()][0],mapping[hit.end()-1][1]
                        surface=line.text[a:b]
                        if ('TECHNICAL_SKILL' in choices and 'LANGUAGE' not in choices and
                                (len(hit.group())>3 or surface==surface.upper() or re.search(r'[+#.]',surface))):
                            allowed=allowed|SKILL_TYPES
                            break
                # Continue wrapped prose only; never carry a usage/negation cue
                # across bullets, headers or completed sentences.
                previous = item.lines[index - 1] if index else None
                continuation = (previous is not None and index not in headers and index not in blocked
                    and index - 1 not in headers and index - 1 not in blocked
                    and line.page == previous.page and not line.bullet
                    and line.text[:1].islower() and not re.search(r'[.;:!?]$', previous.text))
                if not continuation:
                    context_start = line.start
                elif context_start < line.start:
                    ev = evidence(document, document_id, context_start, line.end, item.section, parent)
                    item_evidence[-1] = ev
                found, ambiguous = self.scanner.scan(document, document_id, line, parent,
                    blocked=blocked.get(index, []), allowed=allowed, context_start=context_start)
                if item.section=='SKILLS':
                    from app.services.source_criteria import predicates,POLICY as SOURCE_PREDICATE_POLICY
                    from .assertions import detect
                    for predicate in predicates(line.text):
                        a,b=predicate.start,predicate.end
                        if any(m.entity_type=='TECHNICAL_SKILL' and m.concept_id
                               and line.start+a<=m.evidence.start<m.evidence.end<=line.start+b for m in found):continue
                        if any(left<b and a<right for left,right in blocked.get(index,[])):continue
                        if any(m.entity_type=='CAPABILITY' and (m.evidence.start,m.evidence.end)==(line.start+a,line.start+b) for m in found):continue
                        # A separate name: 'ev' is the whole line's evidence used below.
                        predicate_ev=evidence(document,document_id,line.start+a,line.start+b,item.section,parent)
                        state=detect(line.text,a,b,item.section,'CAPABILITY')
                        branch=re.split(r'[;\n]|\b(?:but|however|nhưng)\b',line.text[:a],flags=re.I)[-1]
                        if re.search(r"(?i)\b(?:không|chưa|never|not(?!\s+only)|without|no|don['’]t|didn['’]t|doesn['’]t|cannot)\b",branch):state=A.NEGATED
                        elif state in (A.UNKNOWN,A.USED):state=A.STATED
                        found.append(CandidateMention(id=stable_id('cvmention',document_id,predicate_ev.start,predicate_ev.end,'CAPABILITY'),
                            entity_type='CAPABILITY',surface=predicate_ev.text,normalization_method='UNRESOLVED',assertion=state,
                            evidence=predicate_ev,detection_reasons=['CV_SOURCE_PREDICATE'],
                            detection_metadata={'source_predicate_policy':SOURCE_PREDICATE_POLICY,'source_predicate_key':predicate.key}))
                for mention in found:
                    mention.detection_reasons = mention.detection_reasons or ['CV_TAXONOMY' if mention.concept_id else 'CV_CONTEXT_RULE']
                    if (item.section=='SUMMARY' and mention.entity_type=='ROLE' and mention.concept_id
                            and mention.normalization_method in ('EXACT','ALIAS') and mention.assertion==A.UNKNOWN
                            and line.text.strip()==mention.surface):
                        mention.assertion=A.STATED
                        mention.detection_reasons.append('CV_STATED_ROLE_HEADLINE')
                for mention in found:
                    limited = limited_proficiency(document.canonical_text[context_start:line.end],
                        mention.evidence.start - context_start, mention.evidence.end - context_start)
                    if limited:
                        mention.detection_reasons.append('LIMITED_PROFICIENCY')
                        self._warn(result, mention.id, 'LIMITED_PROFICIENCY')
                    elif (item.section in ('WORK_EXPERIENCE', 'PROJECTS')
                            and index not in headers and index not in blocked
                            and mention.entity_type.value in SKILL_TYPES
                            and 'CV_INTERACTION_CONTEXT_ARGUMENT' not in mention.detection_reasons
                            and mention.assertion in (A.UNKNOWN, A.STATED)):
                        # Only skills that will belong to this concrete fact may
                        # inherit use; structural/company/contact spans are excluded.
                        if owns_skill_defaults:
                            mention.assertion = A.USED
                        else:
                            mention.assertion = A.UNKNOWN
                            mention.detection_reasons.append('SKILL_OWNERSHIP_UNRESOLVED')
                # Retain narrative evidence even when no dictionary term fired.
                # Store evidence separately; narrative text is not a skill mention.
                from app.services.source_criteria import explicit_past_predicate
                past_predicate=explicit_past_predicate(line.text)
                if (item.section in ('WORK_EXPERIENCE','PROJECTS')
                        and (past_predicate or (index not in headers and index not in blocked and not is_item_header(line)))
                        and not RANGE.fullmatch(line.text)):
                    for part in re.finditer(r'[^;\n]+',line.text):
                        a,b=part.span();a+=len(part.group())-len(part.group().lstrip(' -•*'))
                        b=a+len(line.text[a:b].rstrip())
                        if b<=a or (len(line.text[a:b].split())<4 and not explicit_past_predicate(line.text[a:b])) or b-a>600:
                            continue
                        if any(m.evidence.start<=line.start+a and line.start+b<=m.evidence.end for m in found):
                            continue
                        source=evidence(document,document_id,line.start+a,line.start+b,item.section,parent)
                        assertion=narrative_assertion(source.text,[m for m in found
                            if source.start<=m.evidence.start and m.evidence.end<=source.end])
                        if assertion==A.UNKNOWN and explicit_past_predicate(source.text):assertion=A.USED
                        from app.domain.candidate import NarrativeEvidence
                        result.narrative_evidence.append(NarrativeEvidence(
                            id=stable_id('cvparagraph',document_id,source.start,source.end),
                            owner_id=parent,assertion=assertion,evidence=source))
                if ambiguous:
                    self._warn(result, parent, 'AMBIGUOUS_ENTITY_TYPE')
                local.extend(found)
                per_line.append((line, found, ev))
            if item.section == 'EDUCATION':
                self._wrapped_education_terms(document, document_id, item, parent, blocked, local, item_evidence)
            if not item_evidence:
                continue
            text = '\n'.join(line.text for line in item.lines)
            project_title = project_title_after_role(item.lines[:3]) if item.section == 'PROJECTS' else None
            date_text = text if project_title is None else '\n'.join(line.text for line in item.lines if line is not project_title)
            start, end, uncertain = item_dates(date_text)
            if uncertain:
                self._warn(result, parent, 'AMBIGUOUS_DATE_RANGE')
            if item.section == 'WORK_EXPERIENCE':
                role_mentions = [m for m in local if m.entity_type == 'ROLE' and any(
                    item.lines[i].start <= m.evidence.start < item.lines[i].end for i in headers)]
                if role_mentions and single_reference(role_mentions, 'ROLE') is None:
                    self._warn(result, parent, 'AMBIGUOUS_ROLE_ASSOCIATION')
                if position and not any(m.surface == position for m in role_mentions):
                    # Preserve unknown positions without inventing taxonomy concepts.
                    # A dated one-line entry keeps its title outside the header rows.
                    for index in [*sorted(headers), *(i for i in range(len(item.lines)) if i not in headers)]:
                        line = item.lines[index]
                        offset = line.text.find(position)
                        if offset >= 0:
                            ev = evidence(document, document_id, line.start + offset,
                                line.start + offset + len(position), item.section, parent)
                            # A generic substring must not erase a specialty or
                            # seniority. Resolve only the full structural title.
                            key=('ROLE',normalize_taxonomy_text(position))
                            concept=self.scanner.canonical.get(key) or self.scanner.aliases.get(key)
                            expansion=None
                            seniority=None
                            if concept is None:
                                # A pure seniority grade qualifies the same role:
                                # resolve the base title, keep the grade as metadata.
                                from .structural import split_seniority
                                base,seniority=split_seniority(position)
                                base_key=('ROLE',normalize_taxonomy_text(base))
                                concept=(self.scanner.canonical.get(base_key) or self.scanner.aliases.get(base_key)) if seniority else None
                                if concept is not None:
                                    key=base_key
                                else:
                                    seniority=None
                            if concept is None:
                                from app.services.role_acronyms import scoped_role_expansions
                                expanded=scoped_role_expansions(position,self.scanner.canonical,role_header=True)
                                if len(expanded)==1 and (expanded[0].start,expanded[0].end)==(0,len(position)):
                                    expansion=expanded[0];concept=expansion.concept
                            local[:]=[m for m in local if m not in role_mentions]
                            role_mentions=[]
                            unknown_role = CandidateMention(id=stable_id('cvmention', document_id, ev.start, ev.end, 'ROLE'),
                                entity_type='ROLE', surface=position, normalization_method='UNRESOLVED',
                                assertion=A.UNKNOWN, evidence=ev, detection_reasons=['CV_UNRESOLVED_POSITION'])
                            if concept:
                                # model_copy(update=...) bypasses validation: enums
                                # and numeric source offsets must retain the public
                                # CandidateMention contract when serialized.
                                payload=unknown_role.model_dump(mode='python')
                                payload.update({'concept_id':concept['concept_id'],'canonical_name':concept['canonical'],
                                    'normalization_method':'EXACT' if key in self.scanner.canonical else 'ALIAS','normalization_score':1.0})
                                if expansion:
                                    payload.update({'detection_reasons':['CV_POSITION_SCOPED_ROLE_INITIALS'],
                                        'detection_metadata':expansion.proof(position,line.start+offset)})
                                elif seniority:
                                    payload.update({'detection_reasons':['CV_POSITION_SENIORITY_QUALIFIER'],
                                        'detection_metadata':{'seniority':seniority,'base_title':base}})
                                unknown_role=CandidateMention.model_validate(payload)
                            local.append(unknown_role)
                            role_mentions.append(unknown_role)
                            if concept is None:self._warn(result, parent, 'UNRESOLVED_POSITION')
                            break
                industry_mentions = [m for line, found, _ in per_line
                    if re.match(r'(?i)\s*(?:industry|sector|lĩnh vực|ngành)\s*:', line.text)
                    for m in found if m.entity_type == 'INDUSTRY']
                type_text = '\n'.join(line.text for i, line in enumerate(item.lines)
                    if i in headers or re.match(r'(?i)(?:employment type|hình thức)\s*:', line.text))
                result.employments.append(EmploymentFact(id=parent, evidence=item_evidence,
                    position_raw=position, company=company, role_mention_id=single_reference(role_mentions, 'ROLE'),
                    industry_mention_id=single_reference(industry_mentions, 'INDUSTRY'),
                    employment_type=employment_type(type_text), start_date=start, end_date=end,
                    skill_mention_ids=[m.id for m in local if m.entity_type.value in SKILL_TYPES and 'CV_INTERACTION_CONTEXT_ARGUMENT' not in m.detection_reasons],
                    responsibility_texts=[line.text for i, line in enumerate(item.lines)
                        if i not in headers and i not in blocked and not RANGE.fullmatch(line.text)],
                    review_required=uncertain))
            elif item.section == 'PROJECTS':
                name = re.sub(r'(?i)^(?:project|dự án)\s*:\s*', '', (project_title or item.lines[0]).text)
                result.projects.append(ProjectFact(id=parent, evidence=item_evidence, name=name,
                    description=text, start_date=start, end_date=end,
                    skill_mention_ids=[m.id for m in local if m.entity_type.value in SKILL_TYPES and 'CV_INTERACTION_CONTEXT_ARGUMENT' not in m.detection_reasons],
                    review_required=uncertain))
            elif item.section == 'EDUCATION':
                # 'dự kiến tốt nghiệp' / 'expected graduation' is a future
                # completion, never an obtained degree.
                expected = re.search(r'(?i)(?:dự\s+kiến|sắp\s+tốt\s+nghiệp|expected|anticipated)', text)
                studying = bool(end and end.is_present) or bool(re.search(LEARNING, text, re.I)) or bool(expected)
                explicit_majors=[m for m in local if m.entity_type=='MAJOR' and any(
                    'chuyên ngành' in ev.text.casefold() and ev.start<=m.evidence.start and m.evidence.end<=ev.end
                    and ev.text.casefold().find('chuyên ngành')<m.evidence.start-ev.start for ev in item_evidence)]
                degree_subjects = [m for m in local if m.entity_type == 'MAJOR' and any(
                    ev.start <= m.evidence.start and m.evidence.end <= ev.end and any(
                        d.entity_type == 'DEGREE' and ev.start <= d.evidence.start and d.evidence.end <= ev.end
                        for d in local) for _, _, ev in per_line)]
                primary_majors = degree_subjects or explicit_majors or local
                assertion = A.STUDYING if studying else A.OBTAINED if re.search(OBTAINED, text, re.I) else A.UNKNOWN
                for kind in ('DEGREE', 'MAJOR'):
                    references=primary_majors if kind=='MAJOR' else local
                    if any(m.entity_type == kind for m in references) and single_reference(references, kind) is None:
                        self._warn(result, parent, 'AMBIGUOUS_EDUCATION_ASSOCIATION')
                for mention in local:
                    if mention.assertion == A.UNKNOWN:
                        mention.assertion = assertion
                result.educations.append(EducationFact(id=parent, evidence=item_evidence, school=school,
                    degree_mention_id=single_reference(local, 'DEGREE'), major_mention_id=single_reference(primary_majors, 'MAJOR'),
                    start_date=start, end_date=end, assertion=assertion, review_required=uncertain))
            # Certificate/score and language relations are line-local, never global.
            for line, found, ev in per_line:
                self._credentials(result, line, found, ev)
            result.mentions.extend(local)
        # Preserve explicit undated management-duration claims as claims, even
        # in a Profile/contact block. Never create a job or attach these to a
        # dated engineering role merely because the claim is in its paragraph.
        from app.services.management_scope import management_claims
        from .assertions import detect
        manager=self.scanner.canonical.get(('ROLE',normalize_taxonomy_text('Manager')))
        if manager:
            for item in source_items:
                for line in item.lines:
                    for claim in management_claims(line.text):
                        start,end=line.start+claim.start,line.start+claim.end
                        if any(m.entity_type=='ROLE' and m.evidence.start==start and m.evidence.end==end for m in result.mentions):continue
                        parent=stable_id('cvclaim',document_id,start,end)
                        ev=evidence(document,document_id,start,end,line.section,parent)
                        assertion=detect(line.text,claim.start,claim.end,line.section,'ROLE')
                        if assertion==A.UNKNOWN:assertion=A.STATED
                        result.mentions.append(CandidateMention(id=stable_id('cvmention',document_id,start,end,'ROLE'),
                            entity_type='ROLE',surface=ev.text,concept_id=manager['concept_id'],canonical_name=manager['canonical'],
                            normalization_method='ALIAS',normalization_score=1.0,evidence=ev,assertion=assertion,
                            detection_reasons=['CV_UNVERIFIED_MANAGEMENT_CLAIM']))
                        self._warn(result,parent,'UNVERIFIED_MANAGEMENT_DURATION_CLAIM')
        # Automatic enrichment; source facts and assertions remain authoritative.
        contexts={m.id:(m.evidence.section or '')+'\n'+ '\n'.join(e.text for fact in
            [*result.employments,*result.projects,*result.educations] for e in fact.evidence
            if e.start<=m.evidence.start and m.evidence.end<=e.end) for m in result.mentions}
        self.suggestions.normalize_mentions(result.mentions,contexts=contexts)
        if getattr(self.suggestions.provider,'unavailable',False):
            self._warn(result,document_id,'SEMANTIC_UNAVAILABLE')
        return validate_result(result, document)

    @staticmethod
    def _warn(result, parent, code):
        if code not in result.warnings:
            result.warnings.append(code)
        result.review_items.append(ReviewItem(id=stable_id('cvreview', parent, code),
            message=code, source_id=parent, mandatory=False))

    def _wrapped_education_terms(self, document, document_id, item, parent, blocked, local, item_evidence):
        """Narrow columns wrap 'Cử nhân Kỹ thuật' / 'phần mềm'. Rescan each lower-case
        wrap seam for a degree/major crossing it; the longer source term replaces the
        truncated one ('Kỹ thuật' → 'Kỹ thuật phần mềm'). No term is invented."""
        from .structure import Line
        for index, (first, second) in enumerate(zip(item.lines, item.lines[1:])):
            if (second.bullet or not second.text.lstrip()[:1].islower() or first.page != second.page
                    or re.search(r'[.;:!?|]\s*$', first.text)):
                continue
            joined = Line(first.start, second.end, document.canonical_text[first.start:second.end],
                          first.section, page=first.page)
            found, _ = self.scanner.scan(document, document_id, joined, parent, blocked=blocked.get(index, []),
                                         allowed={'MAJOR', 'DEGREE'}, context_start=joined.start)
            for mention in found:
                if not mention.concept_id or not (mention.evidence.start < first.end < mention.evidence.end):
                    continue
                shorter = [m for m in local if m.entity_type == mention.entity_type
                           and mention.evidence.start <= m.evidence.start and m.evidence.end <= mention.evidence.end]
                for m in shorter:
                    local.remove(m)
                mention.detection_reasons = [*mention.detection_reasons, 'CV_WRAPPED_EDUCATION_TERM']
                local.append(mention)
                if not any(ev.start <= joined.start and joined.end <= ev.end for ev in item_evidence):
                    item_evidence.append(evidence(document, document_id, joined.start, joined.end, item.section, parent))

    @staticmethod
    def _credentials(result, line, mentions, ev):
        certificates = [m for m in mentions if m.entity_type == 'CERTIFICATION']
        scores = {}
        for certificate in certificates:
            after = certificate.evidence.end - line.start
            limit = min((m.evidence.start - line.start for m in mentions if m.evidence.start >= certificate.evidence.end), default=len(line.text))
            # Only immediately attached numbers or an explicit score label. A year
            # after a dash is not a score; no language conversion table is involved.
            scores[certificate.id] = attached_score(line.text[after:limit])
            status = certificate.assertion.value if certificate.assertion in (A.OBTAINED, A.PREPARING) else 'UNKNOWN'
            result.certifications.append(CertificationFact(id=stable_id('cvcert', certificate.id),
                evidence=[ev], certification_mention_id=certificate.id, status=status, score=scores[certificate.id]))
        languages = [m for m in mentions if m.entity_type == 'LANGUAGE']
        if line.section not in ('LANGUAGES','SKILLS') and not re.search(r'(?i)\b(?:giao tiếp|đọc hiểu|communicat\w*|fluent|proficien\w*|language proficiency)\b',line.text):
            languages=[]
        for i, language in enumerate(languages):
            limit = languages[i + 1].evidence.start if i + 1 < len(languages) else line.end
            linked = [m for m in certificates if language.evidence.end <= m.evidence.start < limit]
            stop = linked[0].evidence.start if linked else limit
            proficiency = line.text[language.evidence.end - line.start:stop - line.start].strip(' :;,-–—') or None
            for certificate in linked or [None]:
                result.languages.append(LanguageFact(id=stable_id('cvlang', language.id, certificate.id if certificate else ''),
                    evidence=[ev], language_mention_id=language.id, proficiency_text=proficiency,
                    certificate_mention_id=certificate.id if certificate else None,
                    score=scores.get(certificate.id) if certificate else None, assertion=language.assertion))
