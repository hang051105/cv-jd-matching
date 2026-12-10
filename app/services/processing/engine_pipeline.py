"""Adapt existing Phase 5–10 DTOs. No duplicated business calculations."""
import asyncio
from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.core.exceptions import require
from app.domain.candidate import CVExtractionResult
from app.domain.requirement import JDExtractionResult
from app.domain.scoring import ScoringConfig, ScoreBreakdown, RequirementScore, CategoryScore
from app.services.matching.models import MatchingDraft
from app.services.scoring.category_scorer import aggregate_categories, assign_choice_winner, final_score_from_categories, weighted_requirements, expression_score
from app.services.scoring.models import RequirementScoreDraft, ScoringDraft
from app.services.explanation.models import ExplanationResult
from app.services.jobs.review_validation import validate_positive_scoring_scope

RUNTIME_RESOLUTION_POLICY = 'FIXED_JD_LOWER_BOUND_V2'
RUNTIME_FALLBACK_DIAGNOSTIC = 'PARTIAL_SCORING_COVERAGE'


DURATION_RANGE_POLICY = 'RANGE_LOWER_BOUND_ONLY_V1'


def _minimum(duration):
    if duration is None or getattr(duration.comparator, 'value', duration.comparator) != 'BETWEEN':
        return duration
    # model_validate (not model_copy) so the comparator stays a validated enum.
    return type(duration).model_validate({**duration.model_dump(), 'comparator': 'GTE', 'upper_value': None})


def range_as_minimum(atom):
    """User decision 13/11/2026: 'X–Y years' requires at least X; Y is not a cap.

    Applied once at the adapter boundary so matching, scoring and explanation
    agree. Explicit maxima (LT/LTE: 'dưới', 'không quá') are unchanged, and the
    published source atom keeps its BETWEEN bounds."""
    skill = _minimum(atom.skill_duration)
    experience = atom.experience_constraint
    if experience is not None and _minimum(experience.duration) is not experience.duration:
        experience = experience.model_copy(update={'duration': _minimum(experience.duration)})
    if skill is atom.skill_duration and experience is atom.experience_constraint:
        return atom
    return atom.model_copy(update={'skill_duration': skill, 'experience_constraint': experience})


def jd_snapshot(version):
    value = JDExtractionResult(document_id=str(version.source_document_id), taxonomy_version=version.taxonomy_version,
        extractor_version=version.extractor_version, mentions=version.mentions,
        requirement_atoms=version.requirement_atoms, requirement_clauses=version.requirement_clauses,
        requirement_tree=version.requirement_tree, review_items=version.review_items)
    # Canonicalize legacy conjunctions at the adapter boundary, consistently
    # for matching, scoring and explanation. Published source stays immutable.
    from app.services.jd_extractor.clause_partition import partition_clauses
    from app.services.jobs.custom_review import atom_ids
    from app.domain.requirement import RequirementExpression
    value.requirement_atoms=[range_as_minimum(a) for a in value.requirement_atoms]
    protected={a.id for a in value.requirement_atoms if a.resolution_status=='RECRUITER_CONFIRMED_CUSTOM'
               or a.resolution_status=='RESOLVED' and (a.selected_concept_id or a.review_fingerprint)}
    clauses=[]
    for clause in value.requirement_clauses:
        # A representation change cannot silently invalidate a review signature.
        clauses.extend([clause] if protected.intersection(atom_ids(clause.expression)) else
                       partition_clauses([clause],value.requirement_atoms,value.review_items))
    if [c.id for c in clauses]==[c.id for c in value.requirement_clauses]:
        return value
    value.requirement_clauses=clauses
    roots=[c.expression for c in clauses if c.requiredness in ('REQUIRED','PREFERRED')]
    value.requirement_tree=roots[0] if len(roots)==1 else RequirementExpression(type='ALL_OF',children=roots) if roots else None
    return value


def canonical_importance(projected, overrides):
    """Retain an explicit source-clause weight on each canonical category part."""
    if not overrides:return overrides
    from app.domain.common import Category
    from app.services.jd_extractor.structure import stable_id
    identifiers={c.id for c in projected.requirement_clauses}
    result={}
    for identifier,level in overrides.items():
        parts=[stable_id('clause',identifier,'category',category.value) for category in Category]
        targets=[identifier] if identifier in identifiers else [part for part in parts if part in identifiers]
        for target in targets or [identifier]:result[target]=level
    return result


def cv_snapshot(extraction):
    fields = {key: getattr(extraction, key) for key in CVExtractionResult.model_fields}
    fields['document_id'] = str(extraction.document_id)
    return CVExtractionResult.model_validate(fields)


def domain_config(config):
    return ScoringConfig.model_validate({key: getattr(config, key) for key in ScoringConfig.model_fields})


def _tree_diagnostics(unit: RequirementScoreDraft) -> set[str]:
    diagnostics = set(unit.diagnostics)
    for child in unit.children:
        diagnostics.update(_tree_diagnostics(child))
    return diagnostics


def resolve_runtime_scores(scores: ScoringDraft) -> ScoringDraft:
    """Keep the JD denominator; only proven evidence uncertainty resolves to zero."""
    resolved = ScoringDraft.model_validate(scores.model_dump())
    resolved.runtime_resolution_policy = RUNTIME_RESOLUTION_POLICY
    evidence_codes = {'EXPERIENCE_CONTEXT_UNRESOLVED', 'SKILL_EVIDENCE_UNRESOLVED',
        'CERTIFICATION_ASSERTION_CONFLICT', 'CERTIFICATION_SCORING_UNRESOLVED',
        'EDUCATION_SCORING_UNRESOLVED', 'LANGUAGE_SCORING_UNRESOLVED',
        'ROLE_DURATION_CLAIM_UNVERIFIED', 'SKILL_DURATION_UPPER_BOUND_NOT_VERIFIED',
        'EXPERIENCE_UPPER_BOUND_NOT_VERIFIED'}
    technical_warnings = {'SEMANTIC_UNAVAILABLE', 'CUSTOM_REVIEW_INVALID', 'SELECTION_REVIEW_INVALID',
        'UNRESOLVED_CONCEPT_EVIDENCE', 'LANGUAGE_PROFICIENCY_POLICY_UNSPECIFIED',
        'UNRESOLVED_LANGUAGE_TEST', 'EDUCATION_ORDINAL_POLICY_UNAVAILABLE',
        'UNRESOLVED_GENERIC_CAPABILITY', 'ATOM_ENTITY_ASSOCIATION_UNSPECIFIED',
        'SOURCE_LITERAL_TAXONOMY_CONFLICT', 'MIXED_DATE_PRECISION_UNDEFINED',
        'PRESENT_PARTIAL_YEAR_UNDEFINED'}
    incomplete = False

    def resolve(unit):
        nonlocal incomplete
        from app.services.qualification_choice import POLICY as qualification_policy
        if (unit.inputs.get('qualification_choice_policy')==qualification_policy
                and unit.category=='experience' and unit.score==1):
            # A proven maximum cannot be reduced by an unverified losing branch.
            return
        unit.inputs.pop('excluded_from_total', None)
        unit.inputs.pop('partial_scoring', None)
        for child in unit.children:
            resolve(child)
        kind = unit.inputs.get('expression_type')
        if 'EXPERIENCE_SCOPE_CHOICE_INVALID' in unit.diagnostics:
            unit.score = None
            for key in list(unit.inputs):
                if key.startswith('winning_'):
                    unit.inputs.pop(key)
        elif kind in ('ALL_OF', 'ANY_OF', 'OPEN_ANY_OF'):
            scoring_paths = unit.inputs.get('scoring_children')
            members = [child for child in unit.children if child.path in scoring_paths] if scoring_paths is not None else unit.children
            unit.score = expression_score(kind, members, resolved.scoring_config)
            if unit.score is not None:
                unit.diagnostics = [code for code in unit.diagnostics if code != 'UNRESOLVED_EXPRESSION_CHILD_SCORE']
                if unit.inputs.get('winner_category_scoring'):
                    assign_choice_winner(unit, resolved.scoring_config, use_winner_category=True)
                elif kind in ('ANY_OF', 'OPEN_ANY_OF') and unit.category is not None:
                    index, winner = max(enumerate(unit.children), key=lambda pair: (pair[1].score, -pair[0]))
                    unit.inputs.update(winning_child=winner.requirement_id, winning_child_path=winner.path,
                        winning_child_index=index, winning_category=unit.category.value,
                        winning_child_score=str(winner.score))
        elif unit.score is None and unit.diagnostics:
            reasons = set(unit.diagnostics)
            warnings = set(unit.inputs.get('matching_warnings', []))
            skill_duration_gap = reasons <= {'DURATION_NOT_VERIFIED', 'SKILL_DURATION_REQUIRES_EXACT_ALIAS'} and bool(
                warnings & {'DURATION_NOT_VERIFIED', 'UPPER_BOUND_FROM_EMPLOYMENT_SPAN'})
            candidate_gap = reasons <= evidence_codes or (
                reasons == {'KNOWN_EXPERIENCE_DURATION_UNAVAILABLE'}
                and unit.inputs.get('candidate_dates_missing') is True) or skill_duration_gap
            # A published criterion remains in the denominator when the CV
            # has no usable concept or duration evidence for that criterion.
            concept_gap = (
                reasons == {'SKILL_EVIDENCE_UNRESOLVED'}
                or skill_duration_gap
            ) and 'UNRESOLVED_CONCEPT_EVIDENCE' in warnings
            blockers = technical_warnings.intersection(warnings)
            if concept_gap:
                blockers.discard('UNRESOLVED_CONCEPT_EVIDENCE')
            if candidate_gap and not blockers:
                unit.score = Decimal(0)
                unit.inputs['evidence_lower_bound'] = True
        if (unit.score is None or unit.category is None and not unit.inputs.get('score_by_child_category') or
                unit.category == 'education' and unit.education_component not in ('degree', 'major')
                and kind != 'ALL_OF'):
            incomplete = True

    with localcontext() as context:
        context.prec = 34
        included = []
        for unit in resolved.requirement_scores:
            if unit.requiredness not in ('REQUIRED', 'PREFERRED'):
                unit.inputs['excluded_from_total'] = 'NON_REQUIREMENT'
                if unit.requiredness is None:
                    incomplete = True
                continue
            resolve(unit)
            if unit.importance_weight is None:
                incomplete = True
            included.append(unit)
        resolved.category_scores = aggregate_categories(included, resolved.scoring_config)
        value, problems = final_score_from_categories(resolved.category_scores, resolved.scoring_config)
        incomplete = incomplete or value is None
        resolved.final_score = None if incomplete else value
        for name in ('REQUIRED', 'PREFERRED'):
            members = [unit for unit in included if unit.requiredness == name]
            summary, _ = weighted_requirements(members) if members else (None, [])
            setattr(resolved, name.lower() + '_score', summary * 100 if summary is not None else None)
        # Aggregate diagnostics from the pure scorer may have been resolved by
        # an evidence lower bound; original causes remain on requirement units.
        derived = {'UNASSIGNED_SCORING_CATEGORY', 'NO_ACTIVE_SCORING_CATEGORY',
            'UNRESOLVED_FINAL_SCORE_INPUT', 'SCORING_INCOMPLETE', RUNTIME_FALLBACK_DIAGNOSTIC}
        resolved.diagnostics = [code for code in resolved.diagnostics if code not in derived
            and not code.startswith(('REQUIRED:', 'PREFERRED:'))]
        resolved.diagnostics.extend(problems)
        if incomplete:
            resolved.diagnostics.append('SCORING_INCOMPLETE')
        resolved.diagnostics = list(dict.fromkeys(resolved.diagnostics))
    return resolved

def scoring_diagnostics(scores: ScoringDraft) -> list[str]:
    values = list(scores.diagnostics)
    for unit in scores.requirement_scores:
        # Retained source explanations are not failures of the scoring scope.
        if unit.inputs.get('excluded_from_total') == 'NON_REQUIREMENT':
            continue
        values.extend(sorted(_tree_diagnostics(unit)))
    for category in scores.category_scores:
        values.extend(category.diagnostics)
    return list(dict.fromkeys(values))


def legacy_scores(scores):
    """Compatibility view only. Ranking retains/uses the exact resolved ScoringDraft."""
    scores = resolve_runtime_scores(scores)
    return ScoreBreakdown(final_score=float(scores.final_score) if scores.final_score is not None else None,
        required_score=float(scores.required_score) if scores.required_score is not None else None,
        preferred_score=float(scores.preferred_score) if scores.preferred_score is not None else None,
        requirement_scores=[RequirementScore(requirement_id=unit.requirement_id, score=float(unit.score))
            for unit in scores.requirement_scores if unit.score is not None and not unit.inputs.get('excluded_from_total')],
        category_scores=[CategoryScore(category=category.category, score=float(category.score), effective_weight=float(category.effective_weight))
            for category in scores.category_scores if category.active and category.score is not None and category.effective_weight is not None])


@dataclass(frozen=True)
class PipelineResult:
    matching: MatchingDraft
    scoring: ScoringDraft
    explanation: ExplanationResult


class EnginePipeline:
    def __init__(self, runtime):
        self.runtime = runtime

    async def match(self, version, cv, config, reference_date):
        # Legacy published JDs may predate scope validation. The matcher records
        # UNKNOWN and the scorer blocks their total; do not fail the CV upload.
        published = getattr(version, 'status', None) == 'PUBLISHED'
        validate_positive_scoring_scope(version, domain_config(config), config.importance_overrides,
            allow_invalid_experience_scope=published, published_runtime=published)
        require(cv.taxonomy_version == version.taxonomy_version, 'TAXONOMY_VERSION_CONFLICT',
            'Existing CV extraction cannot silently migrate to another taxonomy.')
        matcher = await self.runtime.matcher(version.taxonomy_version)
        return await asyncio.to_thread(matcher.match, jd_snapshot(version), cv,
            reference_date=reference_date, scoring_config=domain_config(config))

    async def score(self, matching, version, config, *, importance_overrides=None):
        projected=jd_snapshot(version)
        return await asyncio.to_thread(self.runtime.scorer.score, matching, domain_config(config),
            config_version=str(config.version), jd_metadata=projected,
            importance_overrides=canonical_importance(projected,importance_overrides))

    async def explain(self, matching, scoring, version, cv):
        return await asyncio.to_thread(self.runtime.explainer.explain, matching, scoring, jd=jd_snapshot(version), cv=cv)
