"""ParsedDocument -> JDExtractionResult. No file parsing, storage writes or matching."""
import re
import json
from pydantic import ValidationError
from typing import Literal

from app.domain.common import Category, ReviewItem
from app.domain.document import ParsedDocument
from app.domain.entity import EntityMention, EntityType, NormalizationMethod
from app.domain.requirement import (ExperienceConstraint, ExpressionType, JDExtractionResult, RequirementAtom,
                                    RequirementClause, RequirementExpression, Requiredness)
from app.services.taxonomy_service import TaxonomyService
from app.services.driver_licenses import license_spans
from app.services.software_classes import TOOL_CLASSES

from .clause_partition import partition_clauses
from app.services.source_quantities import duration_unit
from .constraints import DURATION, SCORE, NUMERIC, numeric, numeric_duration, qualifier, duration_matches, generic_experience_scope
from .expressions import build_expression, group_experience_conditions, group_education_conditions
from .relations import example_choice_context
from .mentions import MentionExtractor, TEST_NAME
from .structure import EXTRACTOR_VERSION, evidence_parts, requiredness, segment, stable_id, ClauseSpan, section_name, evidence,scope_heading,is_exemption,is_metadata

CATEGORIES = {
    EntityType.TECHNICAL_SKILL: Category.TECHNICAL, EntityType.CAPABILITY: Category.TECHNICAL,
    EntityType.SOFT_SKILL: Category.SOFT_SKILL, EntityType.ROLE: Category.EXPERIENCE,
    EntityType.INDUSTRY: Category.EXPERIENCE, EntityType.DEGREE: Category.EDUCATION,
    EntityType.MAJOR: Category.EDUCATION, EntityType.CERTIFICATION: Category.CERTIFICATION,
    EntityType.LANGUAGE: Category.LANGUAGE,
}


class JDExtractor:
    def __init__(self, taxonomy: TaxonomyService, *, semantic=None, automatic=False):
        self.automatic = automatic
        from app.services.semantic.suggestions import ConceptSuggestions
        self.suggestions = ConceptSuggestions(taxonomy, semantic)
        from app.services.semantic.sections import SectionClassifier
        self.sections = SectionClassifier(semantic)
        self.mentions = MentionExtractor(taxonomy)
        self.taxonomy_version = self.mentions.version

    def extract(self, document: ParsedDocument, *, document_id: str, automatic: bool | None = None,
                input_context: Literal['AUTO', 'REQUIREMENTS'] = 'AUTO') -> JDExtractionResult:
        if input_context not in ('AUTO', 'REQUIREMENTS'):
            raise ValueError('input_context must be AUTO or REQUIREMENTS')
        if automatic is None:
            automatic = self.automatic
        if not isinstance(document, ParsedDocument):
            raise TypeError('JDExtractor requires ParsedDocument; use Phase 3 for file parsing')
        # Catch caller mutations to Pydantic nested instances before producing audit spans.
        document = ParsedDocument.model_validate(document.model_dump())
        output = JDExtractionResult(document_id=document_id, taxonomy_version=self.taxonomy_version,
                                    extractor_version=EXTRACTOR_VERSION)
        output.review_items.append(ReviewItem(id=stable_id('review', document_id, 'confirm'),
            message='RECRUITER_CONFIRMATION_REQUIRED: Review and confirm JD interpretation before publication.',
            source_id=document_id, mandatory=True))
        fallback_role = None
        title_block = next((b for b in document.blocks if b.section == 'job_title'), None)
        title_line = re.search(r'(?im)^\s*(?:job title|chức danh|vị trí(?: tuyển dụng)?)\s*:\s*(?P<title>[^\r\n]+)', document.canonical_text) if not title_block else None
        if title_block or title_line:
            label = document.canonical_text.index('Vị trí: ', title_block.start) if title_block else title_line.start('title')
            title_end = title_block.end if title_block else title_line.end()
            role_span = ClauseSpan(label, title_end, 'job_title')
            title_mentions, _ = self.mentions.extract(document, document_id, role_span, 'job_title_metadata')
            roles = [m for m in title_mentions if m.entity_type == EntityType.ROLE]
            title_start = label + len('Vị trí: ') if title_block else title_line.start('title')
            if not any(m.concept_id for m in roles):
                from app.services.taxonomy_normalization import normalize_taxonomy_text
                base = re.fullmatch(r'(?i)\s*(?:senior|junior|middle|mid[- ]level)\s+(?P<role>[^\n]+?)\s*',
                                    document.canonical_text[title_start:title_end])
                if base:
                    concept = self.mentions.canonical.get(('ROLE', normalize_taxonomy_text(base['role'])))
                    if concept:
                        a, b = (title_start+i for i in base.span('role'))
                        roles = [EntityMention(id=stable_id('mention', document_id, 'job_title', a, b),
                            entity_type=EntityType.ROLE, surface=document.canonical_text[a:b],
                            concept_id=concept['concept_id'], canonical_name=concept['canonical'],
                            normalization_method=NormalizationMethod.EXACT,
                            evidence=evidence(document, document_id, a, b, 'job_title', 'job_title_metadata'),
                            detection_reasons=['JOB_TITLE_BASE_ROLE'])]
            if not roles:
                # A job title is explicitly typed metadata. Preserve an unknown
                # title for taxonomy retrieval/recruiter selection instead of
                # silently turning its duration into unrestricted experience.
                start = title_start
                while start < title_end and document.canonical_text[start].isspace():
                    start += 1
                end = title_end
                while end > start and document.canonical_text[end-1].isspace():
                    end -= 1
                if start < end:
                    roles = [EntityMention(id=stable_id('mention', document_id, 'job_title', start, end),
                        entity_type=EntityType.ROLE, surface=document.canonical_text[start:end],
                        normalization_method=NormalizationMethod.UNRESOLVED,
                        evidence=evidence(document, document_id, start, end, 'job_title', 'job_title_metadata'),
                        detection_reasons=['JOB_TITLE_METADATA'])]
            if len(roles) == 1:
                fallback_role = roles[0]
                output.mentions.append(fallback_role)
        from app.services.semantic.sections import heading_shaped
        source_lines, offset, headings = [], 0, []
        for raw in document.canonical_text.splitlines(keepends=True):
            source_lines.append((offset,raw.rstrip('\r\n')))
            offset += len(raw)
        overrides, proposals = {}, []
        known_heading = any(section_name(line) not in (None, 'job_title') for start,line in source_lines
            if not any(b.section == 'job_title' and b.start <= start < b.end for b in document.blocks))
        heading_candidates=[]
        for i,(start,line) in enumerate(source_lines):
            if scope_heading(line):continue
            if section_name(line):
                headings.append(start)
                continue
            if not heading_shaped(line) or len(line.split())<2:
                continue
            if i and source_lines[i-1][1].strip() and not line.rstrip().endswith((':','?')):
                continue
            context = '\n'.join(t for _,t in source_lines[i+1:i+4] if t.strip())
            block=next((b for b in document.blocks if b.start<=start<b.end),None)
            if block and block.text.strip()!=line.strip():continue
            heading_candidates.append((start,line,context))
        decisions=self.sections.classify_many([(t,c) for _,t,c in heading_candidates],minimum=.75,margin=.15)
        for (start,line,context),decision in zip(heading_candidates,decisions):
            if decision:
                overrides[start] = decision.label
                headings.append(start)
                proposals.append((start,start+len(line),decision))
        for start,end,decision in proposals:
            scope_end = min((p for p in headings if p>start), default=len(document.canonical_text))
            output.review_items.append(ReviewItem(id=stable_id('review',document_id,'section',start),
                message='SEMANTIC_SECTION_APPLIED: '+document.canonical_text[start:end],
                source_id=document_id,mandatory=False,resolved=True,details={**decision.details(),'review_status':'AUTOMATIC',
                    'evidence':evidence(document,document_id,start,end,'heading').model_dump(mode='json'),
                    'scope_start':end,'scope_end':scope_end,'clause_ids':[]}))
        gap_candidates = []
        gap_reviews = {}
        for span in segment(document,overrides,input_context=input_context,field_names=self.mentions.pattern):
            if title_line and title_line.start() <= span.start and span.end <= title_line.end():
                continue
            if title_block and span.start >= title_block.start:
                continue
            text = document.canonical_text[span.start:span.end]
            if automatic and span.section == 'description' and re.match(
                    r"(?i)^\s*(?:(?:the|an) ideal candidate\b|applicants? must\b|candidates? (?:must|should|need to)\b|you must\b|we require\b)", text):
                span = ClauseSpan(span.start, span.end, 'requirements', span.scope)
            cid = stable_id('clause', document_id, span.start, span.end)
            proposal = next((r for r in output.review_items if r.message.startswith('SEMANTIC_SECTION_APPLIED:')
                and r.details['scope_start']<=span.start<r.details['scope_end']),None)
            if proposal is None and not known_heading and span.section=='description' and len(text.split())>=4:
                decision = self.sections.classify(text,kind='JD',minimum=.78,margin=.15)
                if decision and decision.label in ('requirements','preferred','responsibilities'):
                    span = ClauseSpan(span.start,span.end,decision.label,span.scope)
                    proposal = ReviewItem(id=stable_id('review',cid,'semantic-clause'),
                        message='SEMANTIC_CLAUSE_APPLIED: '+text,source_id=cid,mandatory=False,resolved=True,
                        details={**decision.details(),'evidence':evidence(document,document_id,span.start,span.end,span.section).model_dump(mode='json'),
                                 'scope_start':span.start,'scope_end':span.end,'clause_ids':[]})
                    output.review_items.append(proposal)
            if is_metadata(text):
                output.review_items.append(ReviewItem(id=stable_id('review', cid, 'metadata'),
                    message='NON_SCORING_METADATA: '+text, source_id=cid, mandatory=False, resolved=True,
                    details={'requiredness': 'INFORMATIONAL', 'evidence': evidence(document,document_id,span.start,span.end,span.section,cid).model_dump(mode='json')}))
                continue
            from .source_frames import build_source_frame
            source_frame = build_source_frame(text, span.start, span.section)
            mentions, ambiguous = self.mentions.extract(document, document_id, span, cid)
            from .source_frames import refine_source_frame
            source_frame=refine_source_frame(source_frame,text,mentions)
            software_objects=set(getattr(self.mentions,'tool_class_objects',[]))
            if software_objects:
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'software-object'),source_id=cid,
                    message='SOFTWARE_CLASS_OBJECT_SCOPE_REQUIRES_REVIEW: A software-development object is not proof of software use.',
                    mandatory=requiredness(text,span.section) in (Requiredness.REQUIRED,Requiredness.PREFERRED),
                    details={'source_text':text,'evidence':evidence(document,document_id,span.start,span.end,span.section,cid).model_dump(mode='json'),
                             'object_ranges':[list(v) for v in sorted(software_objects)]}))
            from .domain_knowledge import ignored_regions
            from .non_scoring_policy import regions as policy_regions
            exclusions=[{'start':a,'end':b,'policy':'DOMAIN_KNOWLEDGE_NOT_SCORED_V1','kind':'DOMAIN_KNOWLEDGE'}
                        for a,b in ignored_regions(text,mentions,span.start)]
            exclusions.extend(policy_regions(text,mentions,span.start))
            ignored_knowledge=[(r['start'],r['end']) for r in exclusions]
            from .relations import illustrative_relation,counted_field_examples
            example_relation = illustrative_relation(text,mentions,span.start)
            field_examples=counted_field_examples(text,mentions,span.start)
            example_ranges = [(example_relation['start'],example_relation['end'])] if example_relation else []
            example_ranges.extend((r['start'],r['end']) for r in field_examples)
            example_ranges.extend(getattr(self.mentions,'interaction_context_ranges',[]))
            example_ranges.extend((span.start+a,span.start+b) for a,b in ignored_knowledge)
            for relation in field_examples:
                for mention in mentions:
                    if mention.id in relation['argument_ids']:
                        mention.detection_reasons.append('COUNTED_FIELD_EXAMPLE')
            if example_relation:
                for mention in mentions:
                    if mention.id in example_relation['argument_ids']:
                        mention.detection_reasons.append('ILLUSTRATIVE_ARGUMENT')
            proposals=getattr(self.mentions,'unclassified_proposals',[])
            if proposals:
                from .admission import proposal_explanation
                for source_proposal in proposals:
                    covered,residual,explained=proposal_explanation(source_proposal,mentions,source_frame,example_ranges)
                    source_proposal.update(covered_by=covered,unexplained_residual=residual,fully_explained=explained)
                unresolved=[p for p in proposals if not p['fully_explained'] and p['decision']
                    not in ('GENERIC_LIST_HEAD','GRAMMATICAL_FRAGMENT')]
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'unclassified-proposals'),
                    message='UNCLASSIFIED_SOURCE_PROPOSALS: Discovery does not establish entity type.',
                    source_id=cid,mandatory=bool(unresolved) and requiredness(text,span.section) in (Requiredness.REQUIRED,Requiredness.PREFERRED),
                    resolved=not bool(unresolved),
                    details={'review_status':'PENDING' if unresolved else 'AUTOMATICALLY_EXPLAINED','proposals':proposals,'evidence':evidence(document,document_id,
                        span.start,span.end,span.section,cid).model_dump(mode='json')}))
            clock_field=re.search(r'(?i)\b(?:thời gian làm việc|giờ làm việc|working hours)\s*:\s*[\d\s:hHmM–—-]+[.!]?\s*$',text)
            if clock_field and clock_field.start()>0 and text[:clock_field.start()].count('(')==text[:clock_field.start()].count(')'):
                a,b=clock_field.span()
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'clock-metadata',a,b),
                    message='NON_SCORING_METADATA: '+text[a:b],source_id=cid,mandatory=False,resolved=True,
                    details={'requiredness':'INFORMATIONAL','evidence':evidence(document,document_id,span.start+a,span.start+b,span.section,cid).model_dump(mode='json')}))
                mentions=[m for m in mentions if not (span.start+a<=m.evidence.start and m.evidence.end<=span.start+b)]
            if ignored_knowledge:
                for exclusion in exclusions:
                    a,b=exclusion['start'],exclusion['end']
                    output.review_items.append(ReviewItem(id=stable_id('review',cid,'ignored-domain-knowledge',a,b,exclusion['kind'],exclusion['policy']),
                        message='NON_SCORING_METADATA: '+text[a:b],source_id=cid,mandatory=False,resolved=True,
                        details={'policy':exclusion['policy'],'ignored_kind':exclusion['kind'],
                            'evidence':evidence(document,document_id,span.start+a,span.start+b,span.section,cid).model_dump(mode='json')}))
                mentions=[m for m in mentions if not any(span.start+a<=m.evidence.start and m.evidence.end<=span.start+b for a,b in ignored_knowledge)]
                remaining=list(text)
                for a,b in ignored_knowledge:remaining[a:b]=[' ']*(b-a)
                tail=re.sub(r'(?i)\b(?:and|và|có|required|must|bắt buộc|yêu cầu)\b','',''.join(remaining)).strip(' ,;:.()–-')
                tail=re.sub(r'(?i)\b(?:is an? (?:advantage|plus)|is preferred|preferred|ưu tiên|cần|strong|practical)\b','',tail).strip(' ,;:.()–-')
                if not mentions and not tail:continue
            output.mentions.extend(mentions)
            mode = requiredness(text, span.section)
            if re.fullmatch(r'(?i)\s*full[- ]?time\s+(?:commitment|employment)\s*[.]?',text):
                output.requirement_clauses.append(RequirementClause(id=cid,requiredness='INFORMATIONAL',
                    expression=RequirementExpression(type='AMBIGUOUS',source_text=text),evidence=evidence_parts(document,document_id,span,cid)))
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'arrangement'),message='WORK_ARRANGEMENT_METADATA: '+text,
                    source_id=cid,mandatory=False,resolved=True))
                continue
            if is_exemption(text):
                output.review_items.append(ReviewItem(id=stable_id('review', cid, 'exemption'),
                    message='REQUIREMENT_EXEMPTION: '+text, source_id=cid,
                    mandatory=False, resolved=True, details={'evidence': evidence(
                        document, document_id, span.start, span.end, span.section, cid).model_dump(mode='json')}))
            # Preserve lexical levels as source qualifiers, never guessed scores
            # or new scoring weights (e.g. business-level is not a CEFR level).
            descriptors = list(re.finditer(r'(?i)\b(?:business[- ]level|strong|hands[- ]on|proficien(?:t|cy)|understanding|mandatory)\b', text))
            if descriptors:
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'source-qualifiers'),
                    message='SOURCE_QUALIFIERS: '+', '.join(d.group() for d in descriptors),
                    source_id=cid, mandatory=False, resolved=True,
                    details={'qualifiers': [evidence(document,document_id,span.start+d.start(),span.start+d.end(),span.section,cid).model_dump(mode='json') for d in descriptors]}))
            # Unresolved mentions outside active recruiter requirements remain
            # auditable evidence but do not flood the review queue.
            if mode in (Requiredness.REQUIRED, Requiredness.PREFERRED):
                from .coverage import analyze_clause
                coverage = analyze_clause(text,span.start,mentions,noncriterion_ranges=ignored_knowledge)
                coverage['source_frame'] = source_frame.details()
                coverage['source_relations'] = [
                    {'type':'CAPABILITY_ARGUMENT','owner_id':owner.id,'argument_id':argument.id,
                     'argument_is_independent_requirement':False}
                    for argument in mentions if 'CAPABILITY_ARGUMENT' in argument.detection_reasons
                    for owner in mentions if owner.entity_type==EntityType.CAPABILITY
                    and owner.evidence.start<=argument.evidence.start
                    and argument.evidence.end<=owner.evidence.end]
                if example_relation:coverage['source_relations'].append(example_relation)
                coverage['source_relations'].extend(field_examples)
                coverage['source_relations'].extend(
                    {'type':'INTERACTION_RECIPIENT_CONTEXT','owner_id':m.detection_metadata['interaction_owner_id'],
                     'argument_id':m.id,'argument_is_independent_requirement':False,
                     'policy':m.detection_metadata['interaction_policy']}
                    for m in mentions if 'interaction_owner_id' in m.detection_metadata)
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'coverage'),
                    message='EXTRACTION_COVERAGE: Explained source regions',source_id=cid,
                    mandatory=False,details=coverage))
                from .coverage import uncovered_names
                missed = uncovered_names(text, mentions, span.start,noncriterion_ranges=ignored_knowledge)
                if missed:
                    output.review_items.append(ReviewItem(id=stable_id('review', cid, 'uncovered'),
                        message='UNCOVERED_TEXT: ' + ', '.join(missed), source_id=cid, mandatory=False))
                for gap in coverage['uncovered_spans']:
                    if len(gap['text'])>250 or not gap['text'].strip():
                        continue
                    # Candidates are suggestions only and do not enter the tree.
                    candidate = EntityMention(id=stable_id('candidate',cid,gap['start'],gap['end']),
                        entity_type='CAPABILITY',surface=gap['text'],normalization_method='UNRESOLVED',
                        evidence=evidence(document,document_id,gap['start'],gap['end'],span.section,cid),
                        detection_reasons=['JD_UNEXPLAINED_EVIDENCE'])
                    # Collect useful source gaps into the same semantic batch.
                    # Bound optional assistance without dropping source review.
                    from app.services.semantic.guards import meaningful
                    if meaningful(candidate.surface) and len(gap_candidates) < 32:
                        gap_candidates.append(candidate)
                        gap_reviews[candidate.id] = stable_id('review',candidate.id)
                    suggestions=[]
                    output.review_items.append(ReviewItem(id=stable_id('review',candidate.id),
                        message='UNEXPLAINED_SPAN: '+gap['text'],source_id=cid,mandatory=False,
                        details={'evidence':candidate.evidence.model_dump(mode='json'),
                            'suggestions':[s.model_dump(mode='json') for s in suggestions],
                            'suggested_type':suggestions[0].entity_type.value if suggestions and
                                (len(suggestions)==1 or suggestions[0].similarity-suggestions[1].similarity>=.08) else None,
                            'review_status':'PENDING'}))
                for mention in mentions:
                    if any(reason in mention.detection_reasons for reason in ('INTERACTION_RECIPIENT','INTERACTION_CONTEXT_ARGUMENT')):continue
                    if mention.normalization_method == NormalizationMethod.UNRESOLVED:
                        output.review_items.append(ReviewItem(id=stable_id('review', mention.id, 'unresolved'),
                            message=f'UNRESOLVED_CONCEPT: {mention.surface}', source_id=mention.id,
                            mandatory=mention.entity_type == EntityType.ROLE and 'INTERACTION_RECIPIENT' not in mention.detection_reasons,details={'entity_type':mention.entity_type.value,
                                'evidence':mention.evidence.model_dump(mode='json'),'reason':'MISSING_CONCEPT'}))
                if re.search(r'\bK\s*[-–]?\s*12\b', text, re.I):
                    output.review_items.append(ReviewItem(id=stable_id('review', cid, 'k12-scope'),
                        message='UNRESOLVED_SCOPE: Confirm how the K12 education scope applies to this requirement.',
                        source_id=cid, mandatory=True))
            audit = evidence_parts(document, document_id, span, cid)
            atoms: list[RequirementAtom] = []
            ranges: list[tuple[int, int]] = []
            consumed: set[str] = set()
            domain_knowledge = not ignored_knowledge and bool(any(m.entity_type == EntityType.INDUSTRY for m in mentions)
                and re.search(r'\b(?:domain knowledge|industry knowledge|knowledge\s+(?:of|in|about)\b[^.;\n]{0,80}\b(?:industry|sector|domain)|(?:kiến thức|hiểu biết|am hiểu)\s+(?:(?:về|trong)\s+)?(?:ngành|lĩnh vực))\b', text, re.I))
            durations = [d for d in duration_matches(text) if not any(a<=d.start() and d.end()<=b for a,b in ignored_knowledge)] if mode in (Requiredness.REQUIRED, Requiredness.PREFERRED) else []
            valid_durations = []
            for quantity in durations:
                try:
                    numeric_duration(quantity, duration_unit(quantity['unit']))
                except (ValidationError,ValueError) as exc:
                    output.review_items.append(ReviewItem(
                        id=stable_id('review', cid, 'invalid-duration', quantity.start()),
                        message='INVALID_SOURCE_DURATION: Invalid numeric range; review source without reversing bounds.',
                        source_id=cid, mandatory=True, details={'raw': quantity.group(),
                            'start': span.start + quantity.start(), 'end': span.start + quantity.end(),
                            'validation_errors': json.loads(exc.json(include_url=False, include_context=False)) if isinstance(exc,ValidationError) else [{'type':'value_error','msg':str(exc)}]}))
                else:
                    valid_durations.append(quantity)
            durations = valid_durations
            from .constraints import generic_industry_tenure
            unspecified_industry_tenure = generic_industry_tenure(text, durations)
            if unspecified_industry_tenure:
                consumed.update(m.id for m in mentions)
            # An unresolved noun after "years of experience in" does not
            # establish a technology or authorize credit for any career.
            unresolved_experience_object = None
            if len(durations) == len(mentions) == 1:
                duration, mention = durations[0], mentions[0]
                start = mention.evidence.start - span.start
                end = mention.evidence.end - span.start
                if (mention.entity_type == EntityType.TECHNICAL_SKILL
                        and mention.normalization_method == NormalizationMethod.UNRESOLVED
                        and duration.end() <= start
                        and re.fullmatch(r"(?i)\s*(?:['’]\s*|of\s+)?(?:experience\s+in|kinh nghiệm\s+(?:làm việc\s+)?trong)\s+",
                                         text[duration.end():start])
                        and re.fullmatch(r'[\s.!?]*', text[end:])):
                    unresolved_experience_object = mention
            roles = [m for m in mentions if m.id not in consumed and m.entity_type == EntityType.ROLE
                     and 'INTERACTION_RECIPIENT' not in m.detection_reasons]
            # Each quantity has a local scope. A technology embedded in a role
            # title does not turn its years into a skill-duration requirement.
            role_bindings = {}
            inferred_role_list = False
            skill_bindings = {}
            explicit_tool_duration_proof = None
            for duration in durations:
                management_roles=[r for r in roles if r.detection_metadata.get('scope_kind')=='GENERIC_MANAGEMENT'
                    and r.detection_metadata.get('duration_start')==span.start+duration.start()
                    and r.detection_metadata.get('duration_end')==span.start+duration.end()]
                # A proven management head can still begin a role choice.
                # Send it through the same list-scope expansion as any title.
                candidates = list(management_roles) if len(management_roles)==1 else []
                for role in roles:
                    if role in candidates:continue
                    a, b = role.evidence.start-span.start, role.evidence.end-span.start
                    if duration.end() <= a:
                        bridge = text[duration.end():a]
                        explicit_role_bridge=bool(re.fullmatch(
                            r'(?i)\s*(?:kinh nghiệm\s*)?(?:(?:làm việc\s*)?(?:ở|tại|trong)\s+)?'
                            r'(?:vai trò|vị trí)\s*:?\s*',bridge))
                        if explicit_role_bridge:
                            candidates.append(role)
                            continue
                        if re.fullmatch(r'(?i)\s*(?:of\s+)?(?:(?:professional|commercial)\s+)?experience\s+(?:in|as)\s+(?:the\s+)?(?:positions?|roles?)\s*:\s*', bridge) or re.fullmatch(r"(?i)\s*(?:(?:of\s+)?(?:(?:professional|commercial)\s+)?experience\s*|kinh nghiệm\s*(?:làm việc\s*)?(?:(?:tại|ở)\s*)?(?:(?:các\s+)?vị trí\s*:?)?\s*)?(?:(?:working|serving|functioning)\s+)?(?:as\s+)?(?:a[n]?\s+)?", bridge) or (len(bridge)<100 and not re.search(r'[,;\n]|\b(?:and|or|years?|months?)\b',bridge,re.I) and re.search(r'(?i)\b(?:as|in)\s+(?:an?\s+)?$',bridge)):
                            candidates.append(role)
                    elif b <= duration.start() and re.fullmatch(r'(?i)\s*(?:for\s*)?', text[b:duration.start()]):
                        candidates.append(role)
                if len(candidates) == 1:
                    selected = [candidates[0]]
                    ordered_roles = sorted(roles, key=lambda role: role.evidence.start)
                    local_gaps = []
                    for role in ordered_roles[ordered_roles.index(candidates[0])+1:]:
                        bridge = text[selected[-1].evidence.end-span.start:role.evidence.start-span.start]
                        from app.services.role_spans import role_list_connector
                        if not role_list_connector(text, selected[-1].evidence.end-span.start, role.evidence.start-span.start):
                            break
                        local_gaps.append(bridge)
                        selected.append(role)
                    from app.services.role_spans import role_list_operator
                    operators = [role_list_operator(gap) for gap in local_gaps]
                    explicit_choice = 'OR' in operators and all(op in ('OR','SLASH','COMMA') for op in operators)
                    inferred_role_list |= not explicit_choice and 'COMMA' in operators
                    role_bindings[duration.start()] = selected
                    continue
                technical = [m for m in mentions if m.entity_type == EntityType.TECHNICAL_SKILL
                             and m.id not in consumed and m is not unresolved_experience_object]
                # A closed technology list governed by the backend usage
                # predicate receives the same bound on each listed member.
                backend_use = re.match(
                    r'(?i)\s*(?:(?:of\s+)?(?:(?:professional|commercial|hands-on)\s+)?experience\s+'
                    r'(?:in\s+)?developing\s+backend\s+(?:applications?|services?|systems?)\s+(?:using|with)'
                    r'|(?:of\s+)?experience\s+in\s+developing\s+[^,;.!?]{1,80}?\s+using\s+frameworks?\s+like'
                    r'|(?:kinh nghiệm\s+)?(?:viết mã|lập trình|phát triển)\s+backend\s+(?:bằng|với|sử dụng))\s+'
                    r'(?:(?:ngôn ngữ(?: lập trình)?)\s+)?', text[duration.end():])
                if backend_use and len(durations) == 1 and not roles:
                    start = duration.end() + backend_use.end()
                    targets = sorted((m for m in technical if m.evidence.start >= span.start + start),
                                     key=lambda m: m.evidence.start)
                    spans = [(m.evidence.start-span.start, m.evidence.end-span.start) for m in targets]
                    if (len(targets) >= 2 and all(m.concept_id for m in targets)
                            and all(m in technical for m in mentions)
                            and not text[start:spans[0][0]].strip()
                            and re.fullmatch(r'[\s.!?]*', text[spans[-1][1]:])
                            and all(re.fullmatch(r'(?i)\s*(?:,|(?:,\s*)?(?:and|và|or|hoặc))\s*',
                                                 text[left[1]:right[0]])
                                    for left,right in zip(spans,spans[1:]))):
                        for target in targets:
                            skill_bindings.setdefault(target.id, []).append(duration)
                        explicit_tool_duration_proof = {'policy': 'EXPLICIT_BACKEND_TOOL_LIST_DURATION_V1',
                            'mention_ids': [m.id for m in targets], 'quantity_start': span.start+duration.start(),
                            'quantity_end': span.start+duration.end()}
                        continue
                for mention in technical:
                    a, b = mention.evidence.start-span.start, mention.evidence.end-span.start
                    bridge = text[duration.end():a] if duration.end() <= a else text[b:duration.start()] if b <= duration.start() else None
                    if (len(durations) == 1 and not roles and bridge is not None and duration.end() <= a
                            and mention.concept_id and re.fullmatch(r'[\s.!?]*', text[b:])
                            and all(m.id == mention.id or (m in technical and m.surface.casefold() == 'backend')
                                    for m in mentions)
                            and re.fullmatch(r'(?i)\s*(?:(?:kinh nghiệm\s+làm)|'
                                r'(?:kinh nghiệm\s+)?(?:viết mã|lập trình)\s+backend\s+'
                                r'(?:bằng|với)\s+(?:ngôn ngữ(?: lập trình)?\s+)?)\s*', bridge)):
                        skill_bindings.setdefault(mention.id, []).append(duration)
                        explicit_tool_duration_proof = {'policy': 'EXPLICIT_LOCAL_TOOL_DURATION_V1',
                            'mention_id': mention.id, 'quantity_start': span.start+duration.start(),
                            'quantity_end': span.start+duration.end()}
                        continue
                    if bridge is not None and re.fullmatch(r"(?i)\s*[,)]?\s*(?:(?:of\s+)?(?:(?:professional|commercial|hands-on)\s+)?(?:experience|kinh nghiệm)\s*(?:(?:working|làm việc)\s*)?)?(?:(?:in(?:\s+(?:the\s+)?(?:field|area|domain)\s+of)?|with|using|of|for|sử dụng|với|trong(?:\s+lĩnh\s+vực)?)\s*)?(?:các\s+công\s+nghệ\s*)?[(:]?\s*", bridge):
                        skill_bindings.setdefault(mention.id, []).append(duration)
                    if (len(durations) == 1 and not roles and duration.end() <= a and mention.concept_id
                            and re.fullmatch(r'(?i)\s*(?:experience)?[\s.!?]*', text[b:])
                            and re.fullmatch(r'(?i)\s*(?:(?:of\s+)?(?:hands-on\s+)?|chuyên sâu\s+với\s+|kinh nghiệm\s+làm\s+)', bridge or '')
                            and (re.search(r'(?i)\bexperience\b', text[b:]) or re.search(r'(?i)\b(?:kinh nghiệm|chuyên sâu)\b', bridge or ''))):
                        skill_bindings.setdefault(mention.id, []).append(duration)
                    if (bridge is not None and len(technical)==1 and not roles
                            and duration.end()<=a and re.fullmatch(
                                r'(?i)\s*(?:(?:of\s+)?(?:experience|kinh nghiệm)\s+)?'
                                r'(?:lập trình|viết mã|coding|programming)\s+'
                                r'(?:với|bằng|with|using|in)\s+'
                                r'(?:(?:ngôn ngữ(?: lập trình)?|(?:the\s+)?(?:programming\s+)?language)\s+)?',bridge)):
                        # One explicit action/tool owner, not a role or a
                        # conjunction of separate technologies/activities.
                        skill_bindings.setdefault(mention.id, []).append(duration)
                    # A closed typed choice explicitly assigns the amount to
                    # one listed member. Examples introduced by such-as/như or
                    # an ellipsis are not silently converted into a closed list.
                    closed_choice = (bridge is not None and len(durations)==1
                        and not re.search(r'(?i)\b(?:như|such as|including|e\.g)\b|\.\.\.|…',text)
                        and re.fullmatch(r'(?i)\s*(?:(?:kinh nghiệm|experience)\s*)?(?:với|with|in)\s+'
                            r'(?:một trong|one of)\s+(?:(?:các|the following|the)\s+)?'
                            r'(?:frameworks?|ngôn ngữ(?: lập trình)?|languages?|databases?|cơ sở dữ liệu|công nghệ|technologies)\s*:\s*',bridge))
                    if closed_choice:skill_bindings.setdefault(mention.id,[]).append(duration)
                # A shared quantity on an explicit technology list is retained
                # on each member with the existing mandatory scope review.
                if not candidates and technical and not roles:
                    ordered_tech = sorted(technical,key=lambda m:m.evidence.start)
                    connectors = [text[left.evidence.end-span.start:right.evidence.start-span.start] for left,right in zip(ordered_tech,ordered_tech[1:])]
                    if all(re.fullmatch(r'(?i)\s*(?:,|and|or|và|hoặc|/)\s*', c) for c in connectors):
                        if any(duration in skill_bindings.get(m.id,[]) for m in technical):
                            for m in technical:
                                if duration not in skill_bindings.get(m.id,[]):skill_bindings.setdefault(m.id,[]).append(duration)
            skill_durations = [d for ds in skill_bindings.values() for d in ds]
            unbound = [d for d in durations if d.start() not in role_bindings and d not in skill_durations]
            mixed_quantity = bool(durations and re.search(r'(?i)\b(?:additional|subsequent(?:ly)?|progression|followed by)\b',text)) or (len(durations)>1
                and len({duration_unit(d['unit']) for d in durations})>1)
            from .source_frames import homogeneous_duration_graph
            duration_graph=homogeneous_duration_graph(text,durations,skill_bindings,role_bindings,mentions,span.start)
            if duration_graph is not None:mixed_quantity=False
            # Explicit user policy: local role/year thresholds are independent,
            # even when the source says "followed by" or "additional". Do not
            # extend this interpretation to choices, shared/unbound roles,
            # industries or unspecified career progression.
            independent_role_policy = bool(len(durations)>1 and not unbound and not skill_durations
                and all(len(role_bindings.get(d.start(),[]))==1 for d in durations)
                and all(m.entity_type==EntityType.ROLE for m in mentions)
                and not re.search(r'(?i)\b(?:or|hoặc|hay)\b',text)
                and re.search(r'(?i)\b(?:additional|subsequent(?:ly)?|followed by|sau đó|thêm)\b',text))
            if independent_role_policy:
                mixed_quantity = False
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'independent-role-duration-policy'),
                    message='INDEPENDENT_ROLE_DURATION_POLICY: Evaluate each dated role duration independently; source order is not a scoring condition under the selected policy.',
                    source_id=cid,mandatory=False,resolved=True,details={'policy':'INDEPENDENT_ROLE_DURATIONS_V1',
                        'source_text':text,'source_order_enforced':False,
                        'quantities':[{'raw':d.group(),'start':span.start+d.start(),'end':span.start+d.end()} for d in durations]}))
            has_technical_scope = any(m.entity_type == EntityType.TECHNICAL_SKILL
                                      and m.id not in consumed and m is not unresolved_experience_object for m in mentions)
            if mixed_quantity or unbound and (roles or has_technical_scope):
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'quantity-scope'),
                    message='UNSUPPORTED_QUANTITY_SCOPE: Preserve explicit quantities; confirm local/progression scope.',
                    source_id=cid,mandatory=True,details={'source_text':text,'quantities':[{'start':span.start+d.start(),'end':span.start+d.end(),'raw':d.group(),'normalized':numeric_duration(d,duration_unit(d['unit'])).model_dump(mode='json')} for d in durations]}))
            if skill_durations:
                from .source_frames import independent_skill_duration_proof, independent_typed_duration_proof, role_choice_duration_proof
                duration_proof = duration_graph or explicit_tool_duration_proof or independent_skill_duration_proof(text,durations,skill_bindings,mentions)
                if duration_proof is None and not mixed_quantity:
                    duration_proof = independent_typed_duration_proof(text,durations,skill_bindings,role_bindings,mentions,span.start)
                if duration_proof is None and not mixed_quantity:
                    duration_proof = role_choice_duration_proof(text,durations,skill_bindings,role_bindings,mentions,span.start)
                if duration_proof is None and not mixed_quantity:
                    from .source_frames import overall_skill_with_role_scope
                    duration_proof = overall_skill_with_role_scope(text,durations,skill_bindings,mentions,span.start)
                scope_review = (len(mentions)>1 or len(durations)>1) and duration_proof is None
                output.review_items.append(ReviewItem(id=stable_id('review', cid, 'skill-duration'),
                    message='SKILL_DURATION_BOUND: Duration is scored only from direct skill evidence in dated employment.',
                    source_id=cid, mandatory=scope_review, details={'scope_review_required': scope_review,
                        'binding_proof':duration_proof}))
            experience_durations = [d for d in durations if d.start() in role_bindings or d in unbound and not has_technical_scope]
            role_reference=bool(re.search(r'(?i)\b(?:ở|tại|trong)\s+(?:vị trí|vai trò)\s+(?:tương đương|tương tự)\b|\b(?:in|at)\s+(?:(?:an?|the)\s+)?(?:similar|equivalent|same)\s+(?:role|position)\b',text))
            explicit_experience_heading = bool(re.search(r'(?i)(?:kinh nghiệm|experience)\s*:\s*$', document.canonical_text[max(0,span.start-80):span.start]))
            if experience_durations and (explicit_experience_heading or role_reference or re.search(r'kinh nghiệm|experience|\b(?:kn|domain|lĩnh vực)\b', text, re.I) or any(m.entity_type == EntityType.ROLE for m in mentions)
                              or DURATION.fullmatch(text.strip())):
                roles = [m for m in mentions if m.id not in consumed and m.entity_type == EntityType.ROLE
                         and 'INTERACTION_RECIPIENT' not in m.detection_reasons]
                from app.services.management_scope import management_claims
                management_unbound = not roles and bool(management_claims(text))
                if (not roles and fallback_role and not management_unbound and unresolved_experience_object is None
                        and not any(m.entity_type == EntityType.INDUSTRY and m.concept_id for m in mentions)
                        and not getattr(self.mentions,'interaction_context_ranges',[])):
                    roles = [fallback_role]
                    if role_reference and fallback_role.concept_id:
                        output.review_items.append(ReviewItem(id=stable_id('review',cid,'title-role-reference'),
                            message='TITLE_ROLE_REFERENCE: Explicit relative position uses the reviewed job-title role; unrelated career duration is excluded.',
                            source_id=cid,mandatory=False,resolved=True,details={'policy':'EXPLICIT_ROLE_REFERENCE_FROM_JD_TITLE_V1',
                                'role_mention_id':fallback_role.id,'source_text':text}))
                industries = [m for m in mentions if m.id not in consumed and m.entity_type == EntityType.INDUSTRY]
                ambiguous |= len(industries) > 1 or mixed_quantity
                if management_unbound:
                    output.review_items.append(ReviewItem(id=stable_id('review', cid, 'experience-scope'),
                        message='UNSUPPORTED_EXPERIENCE_SCOPE: Management duration scope requires explicit review.',
                        source_id=cid, mandatory=True, details={'source_text': text}))
                independent_criteria=[(m.evidence.start-span.start,m.evidence.end-span.start) for m in mentions
                    if m.concept_id and m.entity_type in ('SOFT_SKILL','CAPABILITY','DEGREE','MAJOR','LANGUAGE','CERTIFICATION')
                    and span.start<=m.evidence.start and m.evidence.end<=span.end]
                for index, duration in enumerate(experience_durations):
                    local_roles = role_bindings[duration.start()] if duration.start() in role_bindings else roles
                    if duration.start() not in role_bindings and any(
                            r.detection_metadata.get('scope_kind')=='GENERIC_MANAGEMENT' for r in roles):
                        # A separate total-career amount must not inherit a
                        # management role bound to another local quantity.
                        local_roles=[]
                    # A scalar duration scope cannot encode a domain list.
                    # Keep the domains as separate editable conditions rather
                    # than consuming them into an unbound year constraint.
                    related = local_roles + (industries if len(industries) == 1 else [])
                    from app.services.role_titles import literal_scope, REASON as TITLE_LITERAL
                    # ROLE_TITLE_LITERAL_V1: clean titles outside the taxonomy are compared
                    # by their own words. A choice that also holds an unclear title, an
                    # 'equivalent/similar' position, a grade or a place stays in review.
                    unresolved_roles = [m for m in local_roles if m.normalization_method == NormalizationMethod.UNRESOLVED]
                    if unresolved_roles and all(literal_scope(m, text, span.start) for m in unresolved_roles):
                        for role in unresolved_roles:
                            if TITLE_LITERAL not in role.detection_reasons:
                                role.detection_reasons.append(TITLE_LITERAL)
                    unit = duration_unit(duration['unit'])
                    duration_value = numeric_duration(duration, unit)
                    from app.services.qualification_choice import degree_experience_boundary
                    choice_boundary=degree_experience_boundary(text,duration.start())
                    scope_text=text[choice_boundary.end():] if choice_boundary else text
                    if choice_boundary:
                        from .constraints import duration_matches as choice_durations
                        generic_scope=generic_experience_scope(scope_text,choice_durations(scope_text),[],[])
                    else:generic_scope=generic_experience_scope(text,durations,ignored_knowledge,independent_criteria)
                    unreviewed_object_scope = unresolved_experience_object is not None or not related and not generic_scope
                    if unreviewed_object_scope and not management_unbound and not domain_knowledge:
                        output.review_items.append(ReviewItem(id=stable_id('review',cid,'unreviewed-experience-object',index),
                            message='UNSUPPORTED_EXPERIENCE_SCOPE: Preserve the explicit source object; unrelated career years cannot establish it.',
                            source_id=cid,mandatory=True,details={'policy':'EXPERIENCE_OBJECT_SCOPE_REVIEW_V1',
                                'source_text':text,'constraint':duration_value.model_dump(mode='json')}))
                    related_role_scope = bool(local_roles and re.search(r'(?i)\bor\s+(?:a\s+)?(?:similar|related)\s+role\b', text))
                    if related_role_scope:
                        output.review_items.append(ReviewItem(id=stable_id('review',cid,'related-role-scope',index),
                            message='RELATED_ROLE_SCOPE_REQUIRES_REVIEW: Source permits similar roles; retain role-specific duration without inventing equivalence.',
                            source_id=cid,mandatory=True,details={'source_text':text,'constraint':duration_value.model_dump(mode='json'),
                                'role_mention_ids':[m.id for m in local_roles]}))
                    if duration_value.comparator_inferred:
                        output.review_items.append(ReviewItem(id=stable_id('review', cid, 'duration', index),
                            message='COMPARATOR_INFERRED: Unqualified duration interpreted as a minimum; review before publishing.',
                            source_id=cid, mandatory=False))
                    atoms.append(RequirementAtom(id=stable_id('atom', cid, 'experience', index), category=Category.EXPERIENCE,
                        unsupported_scope='RELATED_ROLE_SCOPE_REQUIRES_REVIEW' if related_role_scope else
                            'QUANTITY_SCOPE_REQUIRES_REVIEW' if mixed_quantity else
                            'MULTI_ROLE_SCOPE_REQUIRES_REVIEW' if len(local_roles)>1 and duration.start() not in role_bindings else
                            'ROLE_SPECIALIZATION_REQUIRES_SCOPE_REVIEW' if any(m.normalization_method == NormalizationMethod.UNRESOLVED and TITLE_LITERAL not in m.detection_reasons for m in local_roles) or local_roles and re.search(r'(?i)\benvironment\b',text) else
                            'MANAGEMENT_DURATION_REQUIRES_SCOPE_REVIEW' if management_unbound else
                            'INDUSTRY_KNOWLEDGE_REQUIRES_SCOPE_REVIEW' if domain_knowledge else
                            'EXPERIENCE_OBJECT_REQUIRES_SCOPE_REVIEW' if unreviewed_object_scope else None,
                        mention_ids=[m.id for m in related], evidence=audit,
                        experience_constraint=ExperienceConstraint(duration=duration_value,
                            role_mention_id=local_roles[0].id if len(local_roles) == 1 else None,
                            industry_mention_id=industries[0].id if len(industries) == 1 else None)))
                    positions = [(m.evidence.start - span.start, m.evidence.end - span.start) for m in related if span.start <= m.evidence.start < span.end]
                    ranges.append((min([duration.start(), *[a for a, _ in positions]]), max([duration.end(), *[b for _, b in positions]])))
                    consumed.update(m.id for m in related)
                    if unresolved_experience_object is not None:
                        consumed.add(unresolved_experience_object.id)
            # A shared quantity over explicit role alternatives becomes complete
            # duration branches. Never use an unscoped duration OR a bare role.
            role_choice = False
            expanded_atoms, expanded_ranges = [], []
            for atom, atom_range in zip(atoms, ranges):
                scoped_roles = [m for m in mentions if m.id in atom.mention_ids and m.entity_type == EntityType.ROLE]
                if atom.experience_constraint and len(scoped_roles) > 1 and any(
                        group == scoped_roles for group in role_bindings.values()):
                    role_choice = True
                    other_ids = [mid for mid in atom.mention_ids if mid not in {m.id for m in scoped_roles}]
                    for role in scoped_roles:
                        expanded_atoms.append(atom.model_copy(update={
                            'id': stable_id('atom', atom.id, role.id),
                            'mention_ids': [role.id, *other_ids],
                            'experience_constraint': atom.experience_constraint.model_copy(update={'role_mention_id': role.id}),
                            'unsupported_scope': (
                                'ROLE_SPECIALIZATION_REQUIRES_SCOPE_REVIEW' if role.normalization_method == NormalizationMethod.UNRESOLVED
                                and 'ROLE_TITLE_LITERAL' not in role.detection_reasons else None
                            ) if atom.unsupported_scope == 'ROLE_SPECIALIZATION_REQUIRES_SCOPE_REVIEW' else atom.unsupported_scope}))
                        expanded_ranges.append(atom_range)
                else:
                    expanded_atoms.append(atom); expanded_ranges.append(atom_range)
            atoms, ranges = expanded_atoms, expanded_ranges
            language_tests = [m for m in mentions if m.entity_type == EntityType.CERTIFICATION and TEST_NAME.fullmatch(m.surface)]
            languages = [m for m in mentions if m.entity_type == EntityType.LANGUAGE]
            if language_tests and len(languages) > 1:
                ambiguous = True
            choice_context = example_choice_context(text, [
                (m.evidence.start - span.start, m.evidence.end - span.start)
                for m in mentions if m.entity_type == EntityType.TECHNICAL_SKILL])
            from .relations import counted_source_members
            counted_fields = counted_source_members(text)
            skill_choice_head = re.match(
                r'(?i)^\s*(?:(?:basic|strong|practical)\s+)?(?P<head>scripting|programming)\s+skills?\s+in\s+', text)
            if skill_choice_head:
                alternatives = [m for m in mentions if m.entity_type == EntityType.TECHNICAL_SKILL
                                and m.concept_id and m.evidence.start >= span.start+skill_choice_head.end()]
                if (len(alternatives) == 2
                        and not text[skill_choice_head.end():alternatives[0].evidence.start-span.start].strip()
                        and re.fullmatch(r'(?i)\s+or\s+', text[alternatives[0].evidence.end-span.start:
                                                               alternatives[1].evidence.start-span.start])
                        and not text[alternatives[1].evidence.end-span.start:].strip(' .')):
                    # The skill head qualifies the alternatives and is retained
                    # in their clause evidence without a separate scoring atom.
                    consumed.update(m.id for m in mentions if m.evidence.start == span.start+skill_choice_head.start('head')
                                    and m.evidence.end == span.start+skill_choice_head.end('head'))
            if domain_knowledge:
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'domain-knowledge-scope'),
                    message='DOMAIN_KNOWLEDGE_SCOPE: Industry knowledge is not proof of industry employment; review the intended criterion.',
                    source_id=cid, mandatory=True, details={'source_text': text}))
            seen_domains = set()
            for mention in mentions:
                if mention.id in consumed or mention.entity_type not in CATEGORIES:
                    continue
                # Recognition of an argument does not prove its whole action
                # capability or manufacture another scoring requirement.
                if any(reason in mention.detection_reasons for reason in ('CAPABILITY_ARGUMENT','NAMED_OBJECT_CONTEXT_ARGUMENT','ILLUSTRATIVE_ARGUMENT','INTERACTION_RECIPIENT','INTERACTION_CONTEXT_ARGUMENT','SOURCE_CLASS_CONTEXT')):
                    continue
                if 'COUNTED_FIELD_EXAMPLE' in mention.detection_reasons and not mention.concept_id:
                    continue
                if (mention.entity_type == EntityType.TECHNICAL_SKILL
                        and re.fullmatch(r'quy trình phát triển phần mềm|software development process', mention.surface, re.I)
                        and re.search(r'\(\s*SDLC\s*\)', text, re.I)):
                    continue
                if mention.entity_type == EntityType.LANGUAGE and language_tests and len(languages) == 1:
                    continue
                a, b = mention.evidence.start - span.start, mention.evidence.end - span.start
                if (mention.entity_type == EntityType.TECHNICAL_SKILL and choice_context
                        and choice_context[0] <= a and b <= choice_context[1]):
                    continue
                # In an explicit one-of list, "Back-end"/"Front-end" names
                # the list's scope, not an additional mandatory skill.
                if re.match(r'\s*(?:framework|language|ngôn ngữ)?\s*\(', text[b:], re.I) and re.search(
                        r'\b(?:tối thiểu|ít nhất|và|at least|and)\s*(?:1|một|one)\s+[^(),;]*$', text[:a], re.I):
                    continue
                # A technology-family label introducing named examples scopes
                # the list; it is not another independently mandatory technology.
                if (mention.entity_type == EntityType.TECHNICAL_SKILL
                        and re.match(r'\s+(?:technologies|frameworks?|languages?|platforms?)\s+(?:such as|including)\b', text[b:], re.I)
                        and sum(m.entity_type == EntityType.TECHNICAL_SKILL and m.evidence.start > mention.evidence.end for m in mentions) >= 2):
                    continue
                # A generic cloud label followed by named providers describes their scope.
                if not counted_fields and re.fullmatch(r'cloud(?: computing)?', mention.surface, re.I) and re.match(r'\s*(?:platforms?\s*)?\([^)]*[/,][^)]*\)', text[b:]):
                    continue
                if mention.entity_type == EntityType.INDUSTRY:
                    key = mention.concept_id or mention.surface.casefold()
                    if key in seen_domains:
                        continue
                    seen_domains.add(key)
                category = CATEGORIES[mention.entity_type]
                action_metadata=json.loads(mention.detection_metadata['source_action_frame']) if mention.detection_metadata.get('source_action_frame') else {}
                from app.services.source_criteria import experience_predicate
                source_experience = experience_predicate(text, a, b) if action_metadata.get('modality') == 'EXPERIENCE' else None
                if mention.entity_type==EntityType.CAPABILITY:
                    from app.services.source_criteria import whole_predicate
                    source_predicate=whole_predicate(mention.surface)
                    if source_predicate is not None:category=Category(source_predicate.category)
                if mention.detection_metadata.get('unquantified_experience'):
                    category=Category.EXPERIENCE
                if (mention.entity_type == EntityType.CAPABILITY and category != Category.SOFT_SKILL
                        and re.search(r'side project|dự án cá nhân|sản phẩm cá nhân|startup|hackathon|ý tưởng khởi nghiệp', mention.surface, re.I)):
                    category = Category.TECHNICAL
                constraint = None
                if mention.entity_type == EntityType.CERTIFICATION and TEST_NAME.fullmatch(mention.surface):
                    category = Category.LANGUAGE
                    score = SCORE.match(text, b)
                    if score:
                        constraint = numeric(score, 'score')
                        b = score.end()
                    elif mention.surface.casefold() == 'toeic':
                        # A source bound can precede the test name: 650+ TOEIC.
                        score = re.search(rf'(?<![\w.,]){NUMERIC}(?=\+\s*$)', text[:a], re.I)
                        if score and not score['upper'] and not score['prefix'].strip():
                            constraint = numeric(score, 'score')
                            a = score.start('value')
                related_language = [languages[0].id] if mention in language_tests and len(languages) == 1 else []
                skill_duration = None
                if mention.id in skill_bindings:
                    nearest = skill_bindings[mention.id][0]
                    unit = duration_unit(nearest['unit'])
                    skill_duration = numeric_duration(nearest, unit)
                from app.services.role_titles import literal_scope as bare_title
                if (mention.entity_type == EntityType.ROLE and category == Category.EXPERIENCE and bare_title(mention, text, span.start)
                        and 'ROLE_TITLE_LITERAL' not in mention.detection_reasons):
                    mention.detection_reasons.append('ROLE_TITLE_LITERAL')
                atoms.append(RequirementAtom(id=stable_id('atom', cid, mention.id), category=category,
                    resolution_status='RESOLVED' if mention.entity_type==EntityType.TECHNICAL_SKILL
                        and mention.canonical_name in TOOL_CLASSES
                        and mention.normalization_method in (NormalizationMethod.EXACT,NormalizationMethod.ALIAS)
                        and not any(left<mention.evidence.end and mention.evidence.start<right for left,right in software_objects) else None,
                    mention_ids=[mention.id, *related_language], qualifier=qualifier(text, a, mention.entity_type.value, b, mention.canonical_name),
                    numeric_constraint=constraint, skill_duration=skill_duration,
                    unsupported_scope='UNQUANTIFIED_EXPERIENCE_REQUIRES_REVIEW' if mention.detection_metadata.get('unquantified_experience') else
                        'INTEREST_NOT_PROFICIENCY_REQUIRES_REVIEW' if category==Category.TECHNICAL and re.match(
                            r'(?i)^\s*(?:yêu thích|đam mê|interest(?:ed)?\s+in|passion\s+for|passionate\s+about)\b',text) else
                        'SOURCE_ACTION_EXPERIENCE_REQUIRES_REVIEW' if action_metadata.get('modality')=='EXPERIENCE'
                            and not (source_experience and source_experience.category == category) else
                        'SOURCE_ACTION_OBJECT_REQUIRES_REVIEW' if action_metadata and not action_metadata['object_text'] else
                        'SOURCE_ACTION_CHOICE_REQUIRES_REVIEW' if action_metadata and action_metadata['operator']!='ALL_OF' else
                        'SOFTWARE_CLASS_OBJECT_SCOPE_REQUIRES_REVIEW' if any(left<mention.evidence.end and mention.evidence.start<right for left,right in software_objects) else
                        'DRIVER_LICENSE_CLASS_REQUIRES_REVIEW' if mention.entity_type==EntityType.CERTIFICATION
                        and any(a<=mention.evidence.start-span.start<b and grade is None for a,b,grade in license_spans(text)) else
                        'QUANTITY_SCOPE_REQUIRES_REVIEW' if mixed_quantity or unbound and mention.entity_type == EntityType.TECHNICAL_SKILL else
                        'ROLE_SPECIALIZATION_REQUIRES_SCOPE_REVIEW' if mention.entity_type == EntityType.ROLE and (mention.normalization_method == NormalizationMethod.UNRESOLVED)
                            and 'ROLE_TITLE_LITERAL' not in mention.detection_reasons else
                        'INDUSTRY_KNOWLEDGE_REQUIRES_SCOPE_REVIEW' if domain_knowledge and mention.entity_type == EntityType.INDUSTRY else None,
                    evidence=audit))
                ranges.append((a, b))
            if not atoms:
                # Preserve unrecognized requirement text rather than inventing a concept/category.
                if mode not in (Requiredness.REQUIRED, Requiredness.PREFERRED):
                    continue
                ambiguous = True
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'missing-concept'),
                    message='MISSING_CONCEPT_REQUIRES_REVIEW: Source scope has no supported atom; not a detected logical choice.',
                    source_id=cid,mandatory=True,details={'suggested_type':'CAPABILITY','review_status':'PENDING',
                        'evidence':audit[0].model_dump(mode='json')}))
            # Wishes and experience are not equivalent alternatives. Keep their
            # detected concepts, but require clarification before scoring.
            if len(atoms) > 1 and re.search(r'\b(?:mong muốn|thực sự muốn|thích|tham vọng|ấp ủ|aspire|want to)\b', text, re.I):
                ambiguous = True
            ordered = sorted(zip(ranges, atoms), key=lambda item: (item[0], item[1].id))
            ranges, atoms = [r for r, _ in ordered], [a for _, a in ordered]
            expression = build_expression(text, atoms, ranges, ambiguous=ambiguous)
            if expression.type == ExpressionType.AT_LEAST_N and re.search(r'(?i)\betc\s*\.|\.\.\.|…', text):
                # An open database-platform list accepts every approved SQL or
                # NoSQL database platform, not arbitrary related technologies.
                from .platforms import database_platform_ids
                accepted = database_platform_ids(self.mentions.canonical.values())
                if re.search(r'(?i)\b(?:database|db)\s+(?:platforms?|systems?)\b|\b(?:nền tảng|hệ thống)\s+cơ sở dữ liệu\b', text) and accepted:
                    expression = expression.model_copy(update={'accepted_concept_ids': accepted})
                else:
                    expression = RequirementExpression(type=ExpressionType.AMBIGUOUS,
                        children=expression.children, source_text=text)
            if atoms and not durations and fallback_role and any(a.category == Category.EXPERIENCE for a in atoms) and not any(m.entity_type == EntityType.ROLE for m in mentions):
                role_atom = RequirementAtom(id=stable_id('atom', cid, 'fallback_role'),
                    category=Category.EXPERIENCE, mention_ids=[fallback_role.id], evidence=[fallback_role.evidence])
                atoms.append(role_atom)
                expression = RequirementExpression(type=ExpressionType.ALL_OF, children=[expression,
                    RequirementExpression(type=ExpressionType.ATOM, atom_id=role_atom.id)], source_text=text)

            if atoms and all(a.experience_constraint and a.experience_constraint.role_mention_id for a in atoms) and (
                    role_choice or len(atoms) > 1 and re.search(r'\b(?:or|hoặc|hay)\b', text, re.I)) and not re.search(r'\b(?:and|và)\b', text, re.I):
                expression = RequirementExpression(type=ExpressionType.AMBIGUOUS if inferred_role_list else ExpressionType.ANY_OF,
                    children=[RequirementExpression(type=ExpressionType.ATOM, atom_id=a.id) for a in atoms], source_text=text)
                if inferred_role_list:
                    output.review_items.append(ReviewItem(id=stable_id('review',cid,'role-list-relation'),
                        message='ROLE_LIST_RELATION_REQUIRES_REVIEW: Complete duration branches retained; comma list does not establish AND/OR.',
                        source_id=cid,mandatory=True,details={'source_text':text}))
            expression = group_education_conditions(group_experience_conditions(expression, atoms, output.mentions), atoms, output.mentions)
            from app.services.qualification_choice import group_choice
            qualification_choice=group_choice(text,atoms,mentions)
            if qualification_choice is not None:expression=qualification_choice
            from .eligibility_policy import degree_student_alternative
            if degree_student_alternative(text) and any(m.entity_type==EntityType.DEGREE for m in mentions):
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'degree-student-policy'),
                    message='DEGREE_STUDENT_ALTERNATIVE_POLICY: Source alternative is interpreted as a degree requirement under the selected JD policy.',
                    source_id=cid,mandatory=False,resolved=True,details={'policy':'DEGREE_STUDENT_AS_DEGREE_V1','source_text':text,
                        'cv_obtained_degree_still_required':True}))
            # An unquantified experience alternative is still a real OR. It
            # must not disappear as an education equivalence qualifier.
            from app.services.qualification_choice import UNQUANTIFIED
            degree_experience_choice = UNQUANTIFIED.search(text)
            if degree_experience_choice and any(a.category == Category.EDUCATION for a in atoms) and not any(a.category == Category.EXPERIENCE for a in atoms):
                alternative = RequirementAtom(id=stable_id('atom',cid,'degree-experience-alternative'),
                    category=Category.EXPERIENCE, mention_ids=[], evidence=audit,
                    resolution_status='RESOLVED')
                education_only = all(a.category == Category.EDUCATION for a in atoms)
                expression = RequirementExpression(
                    type=ExpressionType.ANY_OF if education_only else ExpressionType.AMBIGUOUS,
                    children=[expression,RequirementExpression(type=ExpressionType.ATOM,atom_id=alternative.id)],source_text=text)
                atoms.append(alternative)
                output.review_items.append(ReviewItem(id=stable_id('review',cid,'degree-experience-policy'),
                    message='EQUIVALENT_EXPERIENCE_POLICY: Positive professional employment evidence satisfies the unquantified alternative under the approved policy.',
                    source_id=cid,mandatory=False,resolved=True,details={'source_text':text,'relation':'ANY_OF',
                        'experience_alternative':degree_experience_choice.group(),'policy':'POSITIVE_PROFESSIONAL_EXPERIENCE_V1'}))
            output.requirement_atoms.extend(atoms)
            output.requirement_clauses.append(RequirementClause(id=cid,scope=span.scope,
                requiredness=mode, expression=expression, evidence=audit))
            if proposal:
                proposal.details['clause_ids'].append(cid)
            def has_ambiguity(node):
                return node.type == ExpressionType.AMBIGUOUS or any(has_ambiguity(child) for child in node.children)
            if has_ambiguity(expression):
                output.review_items.append(ReviewItem(id=stable_id('review', cid, 'ambiguous'),
                    message='AMBIGUOUS_INTERPRETATION: Preserve source grouping/context for recruiter review.', source_id=cid, mandatory=True))
        contexts = {m.id: (m.evidence.section or '')+'\n'+ '\n'.join(
            ev.text for a in output.requirement_atoms if m.id in a.mention_ids for ev in a.evidence)
            for m in output.mentions}
        anchor_groups={m.id:{self.suggestions.taxonomy.by_id[n.concept_id].get('group')
            for n in output.mentions if n.concept_id in self.suggestions.taxonomy.by_id
            and n.evidence.source_parent_id==m.evidence.source_parent_id
            and self.suggestions.taxonomy.by_id[n.concept_id].get('group')} for m in output.mentions}
        self.suggestions.normalize_mentions([*output.mentions, *gap_candidates],contexts=contexts,anchor_groups=anchor_groups,include_typed=True,preserve_source=True)
        review_by_id = {item.id: item for item in output.review_items}
        for candidate in gap_candidates:
            item = review_by_id[gap_reviews[candidate.id]]
            item.details['suggestions'] = [s.model_dump(mode='json') for s in candidate.semantic_suggestions]
            item.details['suggested_type'] = (candidate.semantic_suggestions[0].entity_type.value
                if candidate.semantic_suggestions and (len(candidate.semantic_suggestions) == 1
                    or candidate.semantic_suggestions[0].similarity - candidate.semantic_suggestions[1].similarity >= .08) else None)
        by_mention={m.id:m for m in output.mentions}
        for atom in output.requirement_atoms:
            if len(atom.mention_ids)==1:
                mention=by_mention[atom.mention_ids[0]]
                if mention.normalization_method==NormalizationMethod.SEMANTIC:
                    atom.category=CATEGORIES[mention.entity_type]
        output.review_items=[i for i in output.review_items if not (i.message.startswith('UNRESOLVED_CONCEPT:')
            and i.source_id in by_mention and by_mention[i.source_id].concept_id)]
        # Repeated simple skills do not become extra scoring requirements.
        # Do not deduplicate alternatives, numeric constraints or unclear scopes.
        by_atom = {a.id: a for a in output.requirement_atoms}
        by_mention = {m.id: m for m in output.mentions}
        pending_sources = {r.source_id for r in output.review_items if r.mandatory and not r.resolved
                           and not r.message.startswith(('RECRUITER_CONFIRMATION_REQUIRED', 'AMBIGUOUS_INTERPRETATION:'))}
        seen, removed, clauses = {}, set(), []
        for clause in output.requirement_clauses:
            node = clause.expression
            leaves = [node] if node.type == 'ATOM' else node.children if node.type == 'ALL_OF' and all(c.type == 'ATOM' for c in node.children) else None
            if leaves is None or clause.requiredness not in ('REQUIRED', 'PREFERRED') or clause.id in pending_sources:
                clauses.append(clause)
                continue
            kept = []
            for leaf in leaves:
                atom = by_atom[leaf.atom_id]
                concepts = tuple(by_mention[mid].concept_id for mid in atom.mention_ids)
                # Only repeated unresolved acronym tokens in this same source
                # clause can share one requirement. Arbitrary unknown prose and
                # unknown terms from different owning clauses remain distinct.
                unresolved_acronym = (len(atom.mention_ids)==1 and not any(concepts)
                    and by_mention[atom.mention_ids[0]].entity_type == EntityType.TECHNICAL_SKILL
                    and bool(re.fullmatch(r'[A-Z][A-Z0-9]{1,7}', by_mention[atom.mention_ids[0]].surface)))
                identity = concepts if all(concepts) else ('unresolved-acronym', clause.id,
                    tuple(by_mention[mid].surface for mid in atom.mention_ids))
                key = (clause.scope,clause.requiredness, clause.importance, atom.category, atom.qualifier, identity)
                eligible = atom.category in ('technical', 'soft_skill') and bool(concepts) and (all(concepts) or unresolved_acronym) and not atom.numeric_constraint and not atom.skill_duration and not atom.experience_constraint
                if eligible and key in seen:
                    first = by_atom[seen[key]]
                    first.evidence.extend(ev for ev in atom.evidence if ev not in first.evidence)
                    removed.add(atom.id)
                else:
                    kept.append(leaf)
                    if eligible:
                        seen[key] = atom.id
            if kept:
                clause.expression = kept[0] if len(kept) == 1 else node.model_copy(update={'children': kept})
                clauses.append(clause)
        output.requirement_clauses = clauses
        output.requirement_atoms = [a for a in output.requirement_atoms if a.id not in removed]
        output.requirement_clauses = partition_clauses(output.requirement_clauses, output.requirement_atoms, output.review_items)
        branches={c.scope for c in output.requirement_clauses if c.scope}
        if len(branches)>1:
            modes={c.id:c.requiredness.value for c in output.requirement_clauses if c.scope}
            for clause in output.requirement_clauses:
                if clause.scope:clause.requiredness=Requiredness.INFORMATIONAL;clause.importance=None
            output.review_items.append(ReviewItem(id=stable_id('review',document_id,'branch-scope'),
                message='BRANCH_SCOPE_REQUIRED: Choose the position being recruited.',source_id=document_id,mandatory=True,
                details={'branches':sorted(branches),'original_requiredness':modes}))
        active = [c.expression for c in output.requirement_clauses if c.requiredness in (Requiredness.REQUIRED, Requiredness.PREFERRED)]
        output.requirement_tree = (active[0] if len(active) == 1 else RequirementExpression(type=ExpressionType.ALL_OF, children=active)) if active else None
        if not active and not branches:
            output.review_items.append(ReviewItem(id=stable_id('review', document_id, 'no-requirements'),
                message='NO_REQUIREMENT_SECTION_DETECTED: Review headings and scoring requirements.',
                source_id=document_id, mandatory=False))
        if self.suggestions.unavailable or getattr(self.suggestions.provider,'unavailable',False):
            output.review_items.append(ReviewItem(id=stable_id('review',document_id,'semantic-unavailable'),
                message='SEMANTIC_UNAVAILABLE: Rule extraction preserved; semantic assistance unavailable.',
                source_id=document_id,mandatory=False))
        # Audit explicit professional amounts outside supported active atoms too.
        # Never silently discard a threshold in a summary or unfamiliar layout.
        for quantity in duration_matches(document.canonical_text):
            line_start = document.canonical_text.rfind('\n',0,quantity.start())+1
            line_end = document.canonical_text.find('\n',quantity.end())
            if line_end < 0:line_end = len(document.canonical_text)
            context = document.canonical_text[line_start:line_end]
            if not re.search(r'(?i)\b(?:experience|kinh nghiệm)\b',context):continue
            try:
                source_duration = numeric_duration(quantity,duration_unit(quantity['unit']))
            except (ValidationError,ValueError) as exc:
                output.review_items.append(ReviewItem(
                    id=stable_id('review', document_id, 'invalid-source-duration', quantity.start()),
                    message='INVALID_SOURCE_DURATION: Diagnostic range is invalid; extraction retained for review.',
                    source_id=document_id, mandatory=True, details={'raw': quantity.group(),
                        'evidence': evidence(document,document_id,quantity.start(),quantity.end(),'invalid_duration').model_dump(mode='json'),
                        'validation_errors': json.loads(exc.json(include_url=False, include_context=False)) if isinstance(exc,ValidationError) else [{'type':'value_error','msg':str(exc)}]}))
                continue
            months = source_duration.value*(12 if source_duration.unit=='years' else 1)
            def retains(atom):
                constraints = [atom.skill_duration,atom.experience_constraint.duration if atom.experience_constraint else None]
                return any(c and c.value*(12 if c.unit in ('year','years') else 1)==months for c in constraints) and any(
                    ev.start<=quantity.start() and quantity.end()<=ev.end for ev in atom.evidence)
            if any(retains(atom) for atom in output.requirement_atoms):continue
            output.review_items.append(ReviewItem(id=stable_id('review',document_id,'unbound-duration',quantity.start()),
                message='UNBOUND_SOURCE_DURATION: Professional duration has no structured scoring constraint; review source scope.',
                source_id=document_id,mandatory=False,details={'source_constraint':source_duration.model_dump(mode='json'),
                    'evidence':evidence(document,document_id,quantity.start(),quantity.end(),'unbound_duration').model_dump(mode='json')}))
        output = JDExtractionResult.model_validate(output.model_dump(), context={'canonical_texts': {document_id: document.canonical_text}})
        if automatic:
            from .automatic_policy import automatic_interpretation
            output = automatic_interpretation(output)
        return output

