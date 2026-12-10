"""Requirement-by-requirement orchestration; no scores or candidate labels."""
from datetime import date

from app.domain.candidate import CVExtractionResult
from app.domain.matching import RequirementMatch
from app.domain.requirement import JDExtractionResult
from app.domain.scoring import ScoringConfig
from app.services.temporal_engine import TemporalEngine
from .concepts import ConceptMatcher, TemporalSemanticAdapter, Link
from .context import CandidateContext, unique, evidence_union
from .experience import experience_match
from .language import LanguageTable
from .models import MatchAudit, MatchingDraft
from .policy import DEGREE_ORDER, STATUS_ORDER, ASSERTION_ORDER, METHOD_ORDER, skill_status, expression_status, numeric_satisfies
from app.services.experience_scope import industry_groups, mixed_experience_choice


EDUCATION_COMPLETION_POLICY = 'EDUCATION_END_DATE_COMPLETION_V1'


def education_completion(fact, reference_date, audit=None):
    """OBTAINED / STUDYING / UNKNOWN for one education fact (decision 13/11/2026).

    An explicit cue from the CV wins ('tốt nghiệp' → OBTAINED, 'dự kiến', 'đang học',
    'Hiện tại' → STUDYING). Otherwise a stated end date decides: before the reference
    month/year → completed; at or after it → still studying. A year-only end in the
    reference year stays UNKNOWN. Inferences are recorded on the audit."""
    state = getattr(fact.assertion, 'value', fact.assertion)
    if state in ('OBTAINED', 'STUDYING', 'NEGATED', 'ASPIRATIONAL'):
        return state
    end = fact.end_date
    if reference_date is None or end is None or end.year is None:
        return state
    if end.is_present:
        inferred = 'STUDYING'
    elif end.month is not None:
        inferred = 'OBTAINED' if (end.year, end.month) < (reference_date.year, reference_date.month) else 'STUDYING'
    elif end.year != reference_date.year:
        inferred = 'OBTAINED' if end.year < reference_date.year else 'STUDYING'
    else:
        return state
    if audit is not None and EDUCATION_COMPLETION_POLICY not in audit.warnings:
        audit.warnings.append(EDUCATION_COMPLETION_POLICY)
    return inferred


FINAL_YEAR_POLICY = 'EDUCATION_FINAL_YEAR_STUDENT_V1'
STUDYING_UNKNOWN_YEAR_POLICY = 'EDUCATION_STUDYING_UNKNOWN_YEAR_V1'


def study_year_unknown(fact, state):
    """Decision 13/11/2026: still studying and no expected end year is stated
    ('2022 – Hiện tại', 'Đang học'), so the final year cannot be determined."""
    end = fact.end_date
    return state == 'STUDYING' and (end is None or end.year is None or end.is_present)
FINAL_YEAR_CUE = r'(?i)(?:năm\s+cuối|năm\s+(?:thứ\s+)?(?:4|tư|bốn)\b|final[- ]year|senior\s+year)'


def final_year_student(fact, reference_date, audit=None):
    """Decision 13/11/2026: a final-year student meets the education requirement.

    Final year is proven by an explicit cue in the education entry ('năm cuối',
    'năm 4', 'final-year') or by an expected end within 12 months of the reference
    date (year-only: this year or next). 'Đang học' without an end date is not proof."""
    import re
    state = getattr(fact.assertion, 'value', fact.assertion)
    if state in ('OBTAINED', 'NEGATED', 'ASPIRATIONAL'):
        return False
    proven = any(re.search(FINAL_YEAR_CUE, ev.text) for ev in fact.evidence)
    end = fact.end_date
    if not proven and reference_date is not None and end is not None and end.year is not None and not end.is_present:
        if end.month is not None:
            months = (end.year - reference_date.year) * 12 + end.month - reference_date.month
            proven = 0 <= months <= 12
        else:
            proven = end.year in (reference_date.year, reference_date.year + 1)
    if proven and audit is not None and FINAL_YEAR_POLICY not in audit.warnings:
        audit.warnings.append(FINAL_YEAR_POLICY)
    return proven


class MatchingEngine:
    def __init__(self, taxonomy, *, semantic=None, language_table=None, temporal=None):
        self.concepts = ConceptMatcher(taxonomy, semantic)
        self.temporal = temporal or TemporalEngine(taxonomy,
            semantic=TemporalSemanticAdapter(self.concepts) if semantic and not hasattr(semantic, 'min_similarity') else None)
        self.language = LanguageTable(language_table) if language_table is not None else None

    def match(self, jd: JDExtractionResult, cv: CVExtractionResult, *, reference_date: date,
              scoring_config: ScoringConfig | None = None) -> MatchingDraft:
        if type(reference_date) is not date:
            raise ValueError('An explicit reference_date is required')
        if jd.taxonomy_version != cv.taxonomy_version or jd.taxonomy_version != self.concepts.version:
            raise ValueError('JD, CV and published taxonomy versions must agree')
        jd = JDExtractionResult.model_validate(jd.model_dump())
        cv = CVExtractionResult.model_validate(cv.model_dump())
        ctx = CandidateContext(cv)
        provider=self.concepts.semantic
        if provider and hasattr(provider,'warm_texts'):
            provider.warm_texts([*(m.surface for m in jd.mentions),*(m.surface for m in ctx.cv.mentions
                if m.entity_type in ('TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY')),
                *(v[:600] for v in ctx.semantic_contexts.values())])
        mentions, atoms = unique(jd.mentions, 'JD mention'), unique(jd.requirement_atoms, 'requirement atom')
        unique(jd.requirement_clauses, 'requirement clause')
        for mention in mentions.values():
            if mention.evidence.document_id != jd.document_id:
                raise ValueError('JD mention references another document')
        for atom in atoms.values():
            if any(identifier not in mentions for identifier in atom.mention_ids):
                raise ValueError('Dangling JD atom mention')
        audit, visited = {}, set()

        def evaluate(expression, path, identifier, equivalent=False, scopes=()):
            if expression.type == 'ATOM':
                if expression.atom_id not in atoms:
                    raise ValueError('Dangling expression atom')
                atom = atoms[expression.atom_id]
                visited.add(atom.id)
                detail = MatchAudit(atom=atom.model_copy(deep=True), expression_type='ATOM')
                audit[path] = detail
                return self._atom(atom, mentions, ctx, jd, reference_date, scoring_config or ScoringConfig(), detail, equivalent, scopes)
            detail = MatchAudit(expression_type=expression.type.value)
            audit[path] = detail
            if expression.type == 'AMBIGUOUS':
                detail.warnings.append('AMBIGUOUS_REQUIREMENT_NOT_RESOLVED')
                return RequirementMatch(requirement_id=identifier, status='UNKNOWN')
            if expression.type == 'AT_LEAST_N':
                return self._at_least_n(expression, identifier, atoms, mentions, ctx, detail)
            child_scopes = list(scopes)
            if expression.type == 'ALL_OF':
                for child in expression.children:
                    child_scopes.extend(industry_groups(child, atoms, mentions) or [])
            children = [evaluate(child, f'{path}/{i}', f'{identifier}/{i}', equivalent or expression.type == 'OPEN_ANY_OF', child_scopes)
                for i, child in enumerate(expression.children)]
            status, warnings = expression_status(expression.type.value, children)
            if mixed_experience_choice(expression, atoms, mentions):
                status = 'UNKNOWN'
                warnings.append('EXPERIENCE_SCOPE_CHOICE_INVALID')
            detail.warnings.extend(warnings)
            return RequirementMatch(requirement_id=identifier, status=status, children=children,
                candidate_mention_ids=sorted({mid for c in children for mid in c.candidate_mention_ids}),
                candidate_fact_ids=sorted({fid for c in children for fid in c.candidate_fact_ids}),
                evidence=evidence_union([ev for c in children for ev in c.evidence]))

        matches = []
        for clause in sorted(jd.requirement_clauses, key=lambda c: c.id):
            matched = evaluate(clause.expression, 'clause:' + clause.id, clause.id)
            if clause.expression.type == 'ATOM':
                # Keep the atomic requirement ID, metadata retains its clause.
                matches.append(matched)
            else:
                matches.append(matched)
        if not jd.requirement_clauses and jd.requirement_tree is not None:
            matches.append(evaluate(jd.requirement_tree, 'tree', 'requirement-tree'))
        for atom in sorted(atoms.values(), key=lambda a: a.id):
            if atom.id not in visited:
                # No assumptions about AND/OR for atoms lacking an expression.
                if jd.requirement_clauses or jd.requirement_tree is not None:
                    continue
                detail = MatchAudit(atom=atom.model_copy(deep=True), expression_type='ATOM')
                audit['atom:' + atom.id] = detail
                matches.append(self._atom(atom, mentions, ctx, jd, reference_date, scoring_config or ScoringConfig(), detail, False))
        return MatchingDraft(requirement_matches=matches, requirement_clauses=jd.requirement_clauses,
            requirement_tree=jd.requirement_tree, audit=audit, taxonomy_version=self.concepts.version,
            jd_extractor_version=jd.extractor_version, cv_extractor_version=cv.extractor_version,
            language_conversion_version=self.language.version if self.language else None, reference_date=reference_date)

    def _at_least_n(self, expression, identifier, atoms, mentions, ctx, audit):
        """Count distinct approved technical concepts; source children define a closed list.

        accepted_concept_ids extends that list only when the JD says etc/ellipsis.
        Candidate aliases and EQUIVALENT_TO concepts share one count identity.
        """
        if any(child.type!='ATOM' for child in expression.children):
            from .field_count import match_fields
            return match_fields(expression,identifier,atoms,mentions,ctx,self.concepts,audit)
        named = {mentions[atoms[child.atom_id].mention_ids[0]].concept_id
            for child in expression.children if child.type == 'ATOM' and child.atom_id in atoms
            and len(atoms[child.atom_id].mention_ids) == 1}
        named.discard(None)
        open_concepts = set(expression.accepted_concept_ids)

        def identity(concept_id):
            seen, pending = {concept_id}, [concept_id]
            while pending:
                for neighbor in self.concepts.graph.equivalent.get(pending.pop(), ()):
                    if neighbor not in seen:
                        seen.add(neighbor)
                        pending.append(neighbor)
            return min(seen)

        accepted = {identity(cid) for cid in named | open_concepts}
        selected = {}
        for candidate in ctx.cv.mentions:
            if candidate.entity_type != 'TECHNICAL_SKILL':
                continue
            concept = self.concepts.approved(candidate)
            if not concept or identity(concept['concept_id']) not in accepted:
                continue
            status = skill_status(candidate, Link(candidate, 'EXACT', True), equivalent=True,
                used_is_local=ctx.local_use(candidate))
            if status == 'MISSING':
                continue
            key = identity(concept['concept_id'])
            priority = (STATUS_ORDER[status], ASSERTION_ORDER[candidate.assertion.value],
                candidate.evidence.start, candidate.id)
            if key not in selected or priority < selected[key][0]:
                selected[key] = (priority, candidate, status)
        rows = [(key, row[1], row[2]) for key, row in sorted(selected.items())]
        audit.count_candidates = [dict(mention_id=candidate.id, concept_id=key, status=status)
            for key, candidate, status in rows]
        audit.assertions = {candidate.id: candidate.assertion.value for _, candidate, _ in rows}
        audit.authorities = {candidate.id: 'EXACT' for _, candidate, _ in rows}
        confirmed = sum(status == 'SATISFIED' for _, _, status in rows)
        if confirmed >= expression.min_count:
            status = 'SATISFIED'
        elif any(value == 'UNKNOWN' for _, _, value in rows):
            status = 'UNKNOWN'
        elif rows:
            status = 'PARTIAL'
        else:
            status = 'MISSING'
        candidates = [candidate for _, candidate, _ in rows]
        ids, sources = ctx.references(candidates)
        return RequirementMatch(requirement_id=identifier, status=status,
            candidate_mention_ids=[candidate.id for candidate in candidates], candidate_fact_ids=ids,
            evidence=sources)

    def _atom(self, atom, mentions, ctx, jd, reference_date, config, audit, equivalent, industry_scopes=()):
        if atom.unsupported_scope is not None:
            audit.warnings.append('UNSUPPORTED_SCORING_SCOPE')
            return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        if atom.category == 'experience' and atom.experience_constraint is not None:
            return experience_match(atom, jd, ctx.cv, self.temporal, config, reference_date, audit, industry_scopes)
        from app.services.qualification_choice import unquantified_alternative
        if unquantified_alternative(atom):
            from datetime import date
            facts=[]
            for fact in ctx.cv.employments:
                if fact.employment_type=='INTERNSHIP':continue
                if fact.start_date and fact.start_date.year and date(fact.start_date.year,fact.start_date.month or 1,fact.start_date.day or 1)>reference_date:continue
                role=ctx.mentions.get(fact.role_mention_id)
                if role and role.assertion in ('NEGATED','LEARNING','ASPIRATIONAL'):continue
                if role or any(ctx.mentions[i].assertion=='USED' for i in fact.skill_mention_ids):facts.append(fact)
            audit.warnings.append('POSITIVE_PROFESSIONAL_EXPERIENCE_V1')
            audit.required_concept_label='Kinh nghiệm làm việc phù hợp'
            return RequirementMatch(requirement_id=atom.id,status='SATISFIED' if facts else 'MISSING',
                candidate_fact_ids=sorted(f.id for f in facts),evidence=evidence_union([e for f in facts for e in f.evidence]))
        required = [mentions[i] for i in atom.mention_ids]
        if atom.category == 'language':
            return self._language(atom, required, ctx, audit)
        if len(required) != 1:
            audit.warnings.append('ATOM_ENTITY_ASSOCIATION_UNSPECIFIED')
            return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        target = required[0]
        if atom.skill_duration is not None:
            from .skill_duration import attach_skill_duration
            attach_skill_duration(atom,target,ctx,self.concepts,self.temporal,jd,config,reference_date,audit)
            from .role_skill_duration import match_role_duration, match_mobile_floor
            role_match=match_role_duration(atom,target,ctx,self.concepts,self.temporal,jd,config,reference_date,audit)
            if role_match is not None:return role_match
        from app.services.source_names import atom_proof as literal_proof,reserved_names,identity,POLICY as LITERAL_POLICY
        literal=literal_proof(jd,atom)
        if literal is not None:
            audit.warnings.append(LITERAL_POLICY)
            if not hasattr(self,'_literal_reserved'):self._literal_reserved=reserved_names(self.concepts.concepts)
            if literal.key in self._literal_reserved:
                audit.warnings.append('SOURCE_LITERAL_TAXONOMY_CONFLICT')
                return RequirementMatch(requirement_id=atom.id,status='UNKNOWN')
            records=[]
            for candidate in ctx.cv.mentions:
                if candidate.entity_type!='TECHNICAL_SKILL' or candidate.concept_id is not None or identity(candidate.surface)!=literal.key:continue
                link=Link(candidate,'EXACT',True,relation_type='SOURCE_LITERAL',relation_direction='EXACT_TYPED_NAME',relation_path=(target.id,literal.namespace,literal.key))
                records.append((link,skill_status(candidate,link,used_is_local=ctx.local_use(candidate))))
            if not records:
                audit.required_concept_label=target.surface
                return RequirementMatch(requirement_id=atom.id,status='MISSING')
            return self._finish(atom,target,records,ctx,audit)
        from app.services.source_criteria import atom_proof,candidate_proves,POLICY as SOURCE_POLICY
        source_proof=atom_proof(jd,atom)
        if source_proof is not None:
            audit.warnings.append(SOURCE_POLICY)
            records=[]
            for candidate in ctx.cv.mentions:
                if candidate.entity_type not in ('CAPABILITY','SOFT_SKILL','TECHNICAL_SKILL'):continue
                if source_proof.modality == 'EXPERIENCE' and (candidate.assertion != 'USED' or not ctx.local_use(candidate)):
                    continue
                if not candidate_proves(source_proof,candidate):continue
                link=Link(candidate,'EXACT',True,relation_type='SOURCE_PREDICATE',
                          relation_direction='ACTION_AND_OBJECT',relation_path=(target.id,source_proof.key))
                status=skill_status(candidate,link,soft=atom.category=='soft_skill',used_is_local=ctx.local_use(candidate))
                records.append((link,status))
            if not records:
                audit.required_concept_label=target.surface
                return RequirementMatch(requirement_id=atom.id,status='MISSING')
            return self._finish(atom,target,records,ctx,audit)
        if atom.selected_concept_id:
            from app.services.jobs.custom_review import confirmed
            if not confirmed(jd, atom):
                audit.warnings.append('SELECTION_REVIEW_INVALID')
                return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        if atom.skill_duration is not None:
            mobile_match = match_mobile_floor(atom, target, ctx, self.concepts, audit)
            if mobile_match is not None:
                return mobile_match
        if atom.resolution_status == 'RECRUITER_CONFIRMED_CUSTOM':
            from app.services.jobs.custom_review import confirmed
            from .custom import custom_links
            if not confirmed(jd, atom):
                audit.warnings.append('CUSTOM_REVIEW_INVALID')
                return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
            links = custom_links(self.concepts, target, ctx, atom.category, audit.warnings)
            records = [(link, skill_status(link.mention, link, equivalent=equivalent,
                soft=atom.category == 'soft_skill', used_is_local=ctx.local_use(link.mention))) for link in links]
            if not records:
                audit.required_concept_label = target.surface
                return RequirementMatch(requirement_id=atom.id,
                    status='UNKNOWN' if 'SEMANTIC_UNAVAILABLE' in audit.warnings else 'MISSING')
            return self._finish(atom, target, records, ctx, audit)
        if atom.category == 'experience':
            field = {'ROLE': 'role_mention_id', 'INDUSTRY': 'industry_mention_id'}.get(target.entity_type)
            if field:
                ids = {getattr(fact, field) for fact in ctx.cv.employments if getattr(fact, field)}
                if target.concept_id is None and 'ROLE_TITLE_LITERAL' in target.detection_reasons:
                    # ROLE_TITLE_LITERAL_V1: held title with the same words, or narrower.
                    from app.services.role_titles import match as title_match, POLICY as TITLE_POLICY
                    audit.warnings.append(TITLE_POLICY)
                    records = []
                    for mid in sorted(ids):
                        candidate = ctx.mentions[mid]
                        same = title_match(candidate, target, self.concepts.approved(candidate))
                        if same and candidate.assertion not in ('NEGATED', 'ASPIRATIONAL', 'LEARNING'):
                            records.append((Link(candidate, 'EXACT', True, relation_type='SOURCE_TITLE_LITERAL',
                                relation_direction=same, relation_path=(target.id, candidate.id)), 'SATISFIED'))
                    if not records:
                        audit.required_concept_label = target.surface
                        return RequirementMatch(requirement_id=atom.id, status='MISSING')
                    return self._finish(atom, target, records, ctx, audit)
                links = self.concepts.candidates(target, [ctx.mentions[mid] for mid in ids])
                records = [(link, 'SATISFIED' if link.method in ('EXACT', 'ALIAS') else 'PARTIAL') for link in links]
                required_concept = self.concepts.approved(target) if target.entity_type == 'ROLE' else None
                if required_concept and 'GENERIC_MANAGEMENT_ROLE' not in target.detection_reasons:
                    from app.services.role_titles import match as title_match, POLICY as TITLE_POLICY
                    linked = {link.mention.id for link in links}
                    for mid in sorted(ids - linked):
                        candidate = ctx.mentions[mid]
                        if candidate.concept_id is not None or candidate.assertion in ('NEGATED', 'ASPIRATIONAL', 'LEARNING'):
                            continue
                        same = title_match(candidate, target, None, required_concept)
                        if same:
                            records.append((Link(candidate, 'EXACT', True, relation_type='SOURCE_TITLE_LITERAL',
                                relation_direction=same, relation_path=(target.id, candidate.id)), 'SATISFIED'))
                            if TITLE_POLICY not in audit.warnings:
                                audit.warnings.append(TITLE_POLICY)
                return self._finish(atom, target, records, ctx, audit)
        if atom.qualifier == 'GENERIC_CAPABILITY' or target.entity_type == 'CAPABILITY':
            if self.concepts.approved(target) is None:
                audit.warnings.append('UNRESOLVED_GENERIC_CAPABILITY')
                return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        if atom.category in ('technical', 'soft_skill') or target.entity_type == 'CAPABILITY':
            expected = {'TECHNICAL_SKILL', 'CAPABILITY'} if atom.category == 'technical' else {'SOFT_SKILL'}
            if target.entity_type not in expected:
                raise ValueError('Requirement category/entity type mismatch')
            generic_links = (self.concepts.generic_group_candidates(target, ctx.cv.mentions,context=ctx)
                             if atom.qualifier == 'GENERIC_CAPABILITY' and atom.category == 'technical' else None)
            links = self.concepts.candidates(target, ctx.cv.mentions, audit.warnings, ctx.semantic_contexts) if generic_links is None else generic_links
            records = [(link, skill_status(link.mention, link,
                equivalent=equivalent or atom.qualifier == 'EQUIVALENT_ALLOWED', soft=atom.category == 'soft_skill',
                used_is_local=ctx.local_use(link.mention))) for link in links]
            if generic_links is not None:
                records = [(link, 'SATISFIED' if link.relation_type == 'GROUP_MEMBERSHIP'
                            and link.mention.assertion in ('USED', 'STATED') and status == 'PARTIAL' else status)
                           for link, status in records]
                if any(link.relation_type == 'GROUP_MEMBERSHIP' for link, _ in records):
                    audit.warnings.append('EXPLICIT_TECHNOLOGY_GROUP_MEMBERSHIP')
                if any(link.relation_direction=='SOURCE_TOOL_PURPOSE' for link,_ in records):
                    audit.warnings.append('SOURCE_TOOL_PURPOSE_PROVEN_V1')
            from .source_examples import example_links, POLICY as EXAMPLE_POLICY
            source_links=example_links(atom,target,mentions,ctx,jd,self.concepts)
            if source_links:
                records.extend((link,'SATISFIED') for link in source_links)
                audit.warnings.append(EXAMPLE_POLICY)
            if atom.qualifier == 'RELATED_ALLOWED':
                records = [(link, status if link.method in ('EXACT', 'ALIAS') or status == 'MISSING' else 'UNKNOWN') for link, status in records]
                if any(link.method not in ('EXACT', 'ALIAS') for link, _ in records):
                    audit.warnings.append('RELATED_ALLOWED_STATUS_UNSPECIFIED')
            return self._finish(atom, target, records, ctx, audit)
        if atom.category == 'education':
            return self._education(atom, target, ctx, audit, reference_date)
        if atom.category == 'certification':
            candidates = [ctx.mentions[f.certification_mention_id] for f in ctx.cv.certifications]
            links = self.concepts.candidates(target, candidates)
            records = []
            for link in links:
                states = {f.status.value for f in ctx.cv.certifications if f.certification_mention_id == link.mention.id}
                if len(states) != 1 or link.mention.assertion.value not in states:
                    status = 'UNKNOWN'
                    audit.warnings.append('CERTIFICATION_ASSERTION_CONFLICT')
                elif states == {'PREPARING'}:
                    status = 'PARTIAL'
                elif states == {'OBTAINED'} and link.method in ('EXACT', 'ALIAS'):
                    status = 'SATISFIED'
                else:
                    status = 'UNKNOWN'
                    audit.warnings.append('RELATED_OR_UNKNOWN_CERTIFICATION_STATUS_UNSPECIFIED')
                records.append((link, status))
            return self._finish(atom, target, records, ctx, audit)
        audit.warnings.append('UNSUPPORTED_REQUIREMENT_CATEGORY')
        return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')

    def _finish(self, atom, target, records, ctx, audit):
        required_concept = self.concepts.approved(target)
        audit.required_concept_label = required_concept['canonical'] if required_concept else target.surface
        if not records:
            # An unrelated, unrecognized CV term must not turn every absent
            # approved skill into UNKNOWN and remove it from the denominator.
            unresolved = required_concept is None
            if unresolved:
                audit.warnings.append('UNRESOLVED_CONCEPT_EVIDENCE')
            return RequirementMatch(requirement_id=atom.id,
                status='UNKNOWN' if unresolved or 'SEMANTIC_UNAVAILABLE' in audit.warnings else 'MISSING')
        records = sorted(records, key=lambda row: (STATUS_ORDER[row[1]], METHOD_ORDER[row[0].method],
            ASSERTION_ORDER[row[0].mention.assertion.value], -(row[0].similarity or 0), row[0].mention.evidence.document_id,
            row[0].mention.evidence.start, row[0].mention.id))
        primary, status = records[0]
        candidates = [link.mention for link, _ in records]
        audit.primary_candidate_mention_id = primary.mention.id
        audit.primary_equivalent = primary.equivalent
        audit.taxonomy_relation_type = primary.relation_type
        audit.taxonomy_relation_direction = primary.relation_direction
        audit.taxonomy_relation_path = list(primary.relation_path)
        audit.semantic_similarity = primary.similarity
        audit.semantic_model = primary.semantic_model
        audit.semantic_threshold = primary.semantic_threshold
        audit.semantic_revision = primary.semantic_revision
        audit.assertions = {m.id: m.assertion.value for m in candidates}
        audit.authorities = {link.mention.id: link.method for link, _ in records}
        required_concept = self.concepts.approved(target)
        candidate_concept = self.concepts.approved(primary.mention)
        audit.required_concept_label = required_concept['canonical'] if required_concept else target.surface
        audit.candidate_concept_label = candidate_concept['canonical'] if candidate_concept else primary.mention.surface
        if primary.relation_type == 'GROUP_MEMBERSHIP' and candidate_concept:
            audit.matched_group_label = candidate_concept.get('group')
        if primary.method == 'GROUP' and required_concept and candidate_concept:
            group = required_concept.get('group')
            if group and group == candidate_concept.get('group'):
                audit.matched_group_label = group
        if atom.skill_duration is not None and status != 'MISSING':
            from decimal import Decimal
            from app.services.duration_assumptions import POLICY,floor_months,minimum_status
            from app.services.software_classes import verified_class_audit
            software_class=verified_class_audit(audit)
            temporal = audit.temporal
            missing_clock=(temporal is None or (not temporal.complete and any(
                f.disposition=='UNRESOLVED' and f.interval.raw_months is None and f.interval.raw_days is None
                for f in temporal.employments)))
            eligible=((primary.method in ('EXACT','ALIAS') or software_class) and primary.mention.assertion in ('USED','STATED')
                and (primary.mention.assertion!='USED' or ctx.local_use(primary.mention))
                and primary.mention.evidence.section!='PROJECTS')
            assumed=floor_months(atom.skill_duration,temporal.known_months if temporal else None) if eligible and missing_clock else None
            if assumed is not None:
                audit.warnings.append(POLICY)
                status=minimum_status(assumed,atom.skill_duration)
            elif (primary.method not in ('EXACT','ALIAS') and not software_class) or temporal is None or (not temporal.complete and not any(f.disposition=='INCLUDED' for f in temporal.employments)):
                status = 'UNKNOWN'
                if 'DURATION_NOT_VERIFIED' not in audit.warnings:audit.warnings.append('DURATION_NOT_VERIFIED')
            elif temporal.known_months is not None:
                duration=atom.skill_duration
                required=Decimal(str(duration.value))*(12 if duration.unit in ('year','years') else 1)
                satisfied=temporal.known_months>required if duration.comparator=='GT' else temporal.known_months>=required
                if duration.comparator in ('LT','LTE','BETWEEN'):
                    cap=Decimal(str(duration.upper_value))*(12 if duration.unit in ('year','years') else 1) if duration.comparator=='BETWEEN' else required
                    over=temporal.known_months>=cap if duration.comparator=='LT' else temporal.known_months>cap
                    incomplete=not temporal.complete or any(f.disposition=='INCLUDED' and f.interval.bound_kind=='LOWER_BOUND' for f in temporal.employments)
                    satisfied=not over and (duration.comparator!='BETWEEN' or temporal.known_months>=required)
                    if incomplete and not over:status='UNKNOWN'
                if not satisfied and status!='UNKNOWN':status='PARTIAL'
        ids, evidence = ctx.references(candidates)
        return RequirementMatch(requirement_id=atom.id, status=status,
            candidate_mention_ids=list(dict.fromkeys(m.id for m in candidates)), candidate_fact_ids=ids,
            normalization_method=None if primary.method == 'ORDINAL' else primary.method, evidence=evidence)

    def _education(self, atom, target, ctx, audit, reference_date=None):
        field = 'degree_mention_id' if target.entity_type == 'DEGREE' else 'major_mention_id' if target.entity_type == 'MAJOR' else None
        if field is None:
            raise ValueError('Education requirement must reference DEGREE or MAJOR')
        owners = {getattr(f, field): f for f in ctx.cv.educations if getattr(f, field)}
        if target.entity_type == 'MAJOR':
            # Degree subject and specialization may both name majors in one
            # education. Retain these source-backed subjects even when a single
            # scalar major reference cannot represent both.
            owners = {m.id: f for f in ctx.cv.educations for m in ctx.cv.mentions
                if m.entity_type == 'MAJOR' and any(e.start <= m.evidence.start and m.evidence.end <= e.end for e in f.evidence)}
            links = self.concepts.candidates(target, [ctx.mentions[i] for i in owners])
            records = []
            for link in links:
                state = education_completion(owners[link.mention.id], reference_date, audit)
                final_year = state != 'OBTAINED' and final_year_student(owners[link.mention.id], reference_date, audit)
                completed = (state == 'OBTAINED' or final_year) and link.mention.assertion not in (
                    ('NEGATED', 'ASPIRATIONAL') if final_year else ('STUDYING', 'NEGATED', 'ASPIRATIONAL'))
                permitted = (link.method in ('EXACT', 'ALIAS') or link.equivalent
                             or link.relation_direction == 'NARROWER'
                             or atom.qualifier == 'RELATED_ALLOWED')
                if not completed and permitted and not final_year and study_year_unknown(owners[link.mention.id], state):
                    # Correct major, studying, year undeterminable → configured partial credit.
                    if STUDYING_UNKNOWN_YEAR_POLICY not in audit.warnings:
                        audit.warnings.append(STUDYING_UNKNOWN_YEAR_POLICY)
                    records.append((link, 'PARTIAL'))
                    continue
                records.append((link, 'UNKNOWN' if not completed else 'SATISFIED' if permitted else 'PARTIAL'))
            if not records and any(self.concepts.approved(ctx.mentions[i]) is None for i in owners):
                audit.required_concept_label = target.canonical_name or target.surface
                audit.warnings.append('UNRESOLVED_EDUCATION_SUBJECT')
                return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        else:
            required = self.concepts.approved(target)
            records = []
            for identifier, fact in owners.items():
                candidate = ctx.mentions[identifier]
                concept = self.concepts.approved(candidate)
                link = self.concepts.direct(candidate, target) or Link(candidate, 'ORDINAL')
                state = education_completion(fact, reference_date, audit)
                final_year = state != 'OBTAINED' and final_year_student(fact, reference_date, audit)
                blocked = ('NEGATED', 'ASPIRATIONAL') if final_year else ('STUDYING', 'NEGATED', 'ASPIRATIONAL')
                studying_unknown = (not final_year and state != 'OBTAINED' and fact.major_mention_id is not None
                    and self.concepts.approved(ctx.mentions[fact.major_mention_id]) is not None
                    and study_year_unknown(fact, state))
                if (studying_unknown and required and concept and concept['canonical'] in DEGREE_ORDER
                        and required['canonical'] in DEGREE_ORDER
                        and DEGREE_ORDER.index(concept['canonical']) >= DEGREE_ORDER.index(required['canonical'])):
                    # Degree level met, a resolved major is identified, studying, year
                    # undeterminable → configured partial credit.
                    if STUDYING_UNKNOWN_YEAR_POLICY not in audit.warnings:
                        audit.warnings.append(STUDYING_UNKNOWN_YEAR_POLICY)
                    status = 'PARTIAL'
                elif not required or not concept or not (state == 'OBTAINED' or final_year) or candidate.assertion in blocked:
                    status = 'UNKNOWN'
                elif concept['canonical'] not in DEGREE_ORDER or required['canonical'] not in DEGREE_ORDER:
                    status = 'UNKNOWN'
                    audit.warnings.append('EDUCATION_ORDINAL_POLICY_UNAVAILABLE')
                else:
                    status = 'SATISFIED' if DEGREE_ORDER.index(concept['canonical']) >= DEGREE_ORDER.index(required['canonical']) else 'MISSING'
                records.append((link, status))
        if any(status == 'UNKNOWN' for _, status in records):
            audit.warnings.append('EDUCATION_COMPLETION_OR_ORDINAL_UNRESOLVED')
        return self._finish(atom, target, records, ctx, audit)

    def _language(self, atom, required, ctx, audit):
        tests = [m for m in required if m.entity_type == 'CERTIFICATION']
        languages = [m for m in required if m.entity_type == 'LANGUAGE']
        if not tests and atom.numeric_constraint is None and len(languages) == 1:
            target = languages[0]
            records = []
            for candidate in ctx.cv.mentions:
                if candidate.entity_type != 'LANGUAGE':
                    continue
                link = self.concepts.direct(candidate, target)
                if link is None:
                    continue
                if candidate.assertion in ('USED', 'STATED', 'OBTAINED'):
                    status = 'SATISFIED'
                elif candidate.assertion == 'NEGATED':
                    status = 'MISSING'
                else:
                    status = 'UNKNOWN'
                records.append((link, status))
            audit.language_comparisons.append({'method': 'LANGUAGE_PRESENCE', 'required_language': target.surface})
            return self._finish(atom, target, records, ctx, audit)
        if len(tests) != 1 or atom.numeric_constraint is None or len(languages) > 1:
            audit.warnings.append('LANGUAGE_PROFICIENCY_POLICY_UNSPECIFIED')
            return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        target, records = tests[0], []
        required_test = self.concepts.approved(target)
        if required_test is None:
            audit.warnings.append('UNRESOLVED_LANGUAGE_TEST')
            return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        linked = set()
        sources = []
        for fact in ctx.cv.languages:
            if not fact.certificate_mention_id:
                continue
            linked.add(fact.certificate_mention_id)
            sources.append((fact.certificate_mention_id, fact.score, fact.assertion.value, fact.language_mention_id))
        for fact in ctx.cv.certifications:
            if fact.certification_mention_id not in linked:
                sources.append((fact.certification_mention_id, fact.score, fact.status.value, None))
        for identifier, score, assertion, language_id in sources:
            candidate = ctx.mentions[identifier]
            concept = self.concepts.approved(candidate)
            direct = self.concepts.direct(candidate, target)
            link = direct or Link(candidate, 'UNRESOLVED')
            if assertion in ('PREPARING', 'LEARNING', 'ASPIRATIONAL', 'NEGATED') or score is None or concept is None:
                status = 'UNKNOWN'
            elif languages and (language_id is None or not self.concepts.direct(ctx.mentions[language_id], languages[0])):
                status = 'UNKNOWN'
            elif direct:
                status = 'SATISFIED' if numeric_satisfies(score, atom.numeric_constraint) else 'MISSING'
                audit.language_comparisons.append(dict(source_test=concept['canonical'], source_score=score,
                    required_test=required_test['canonical'], required_score=atom.numeric_constraint.value,
                    comparator=atom.numeric_constraint.comparator.value, method='SAME_TEST', candidate_mention_id=identifier))
            elif self.language:
                status, detail = self.language.compare(concept['canonical'], score, required_test['canonical'], atom.numeric_constraint)
                detail['candidate_mention_id'] = identifier
                audit.language_comparisons.append(detail)
                # Conversion is a separate authority, not a taxonomy equivalence.
            else:
                status = 'UNKNOWN'
                audit.warnings.append('TRUSTED_LANGUAGE_CONVERSION_UNAVAILABLE')
            records.append((link, status))
        if not records and ctx.cv.languages:
            audit.warnings.append('NUMERIC_LANGUAGE_EVIDENCE_MISSING')
            return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
        return self._finish(atom, target, records, ctx, audit)
