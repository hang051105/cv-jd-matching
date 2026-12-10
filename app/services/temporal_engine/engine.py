"""Pure experience calculation for a supplied JD constraint. No comparator evaluation."""
from datetime import date
from decimal import Decimal
from collections.abc import Mapping, Sequence
from types import MappingProxyType

from app.domain.candidate import CVExtractionResult, EmploymentType
from app.domain.entity import EntityMention
from app.domain.requirement import ExperienceConstraint
from app.domain.scoring import ScoringConfig
from app.services.taxonomy_service import TaxonomyService
from .dates import normalize_interval
from .models import EmploymentTemporal, TemporalResult
from .overlap import union_segments
from .role_relevance import RoleResolver, SemanticRoleProvider

# Explicit employment types; unspecified types use the dated-position rule below.
EMPLOYMENT_CONTRIBUTIONS = MappingProxyType({
    EmploymentType.FULL_TIME: Decimal(1), EmploymentType.PART_TIME: Decimal(1),
    EmploymentType.FREELANCE: Decimal(1), EmploymentType.CONTRACT: Decimal(1),
    EmploymentType.INTERNSHIP: Decimal(0),
})


def role_credit_tiers(facts):
    """ROLE_CREDIT_TIERS_V1 measurement: months held at each relevance tier or better.

    Measurement only; the requirement threshold is applied by the caller via
    credited_months(). Overlapping jobs are counted once per tier.
    """
    included = [f for f in facts if f.disposition == 'INCLUDED' and f.role_relevance.factor]
    rows = []
    for weight in sorted({f.role_relevance.factor for f in included}, reverse=True):
        tier = [f.model_copy(update={'effective_contribution': f.employment_contribution})
                for f in included if f.role_relevance.factor >= weight]
        held = sum((s.weighted_months for s in union_segments(tier)), Decimal(0))
        rows.append(dict(weight=str(weight), months=str(held)))
    return dict(policy='ROLE_CREDIT_TIERS_V1', tiers=rows)


class TemporalEngine:
    def __init__(self, taxonomy: TaxonomyService, *, semantic: SemanticRoleProvider | None = None):
        self.roles = RoleResolver(taxonomy, semantic)

    def calculate(self, cv: CVExtractionResult, requirement: ExperienceConstraint, *,
                  jd_mentions: Sequence[EntityMention], jd_taxonomy_version: str,
                  scoring_config: ScoringConfig, reference_date: date,
                  industry_eligibility: Mapping[str, bool | None] | None = None,
                  industry_mention_groups: Sequence[Sequence[str]] = (),
                  apply_industry_scope: bool = True, related_allowed: bool = False) -> TemporalResult:
        """Industry overrides are per-employment decisions supplied by a future matcher.

        Without one, identical, reviewed equivalent or narrower industry concepts
        qualify. Broader and merely related industries remain unresolved.
        """
        if type(reference_date) is not date:
            raise ValueError('reference_date must be an explicit date')
        if cv.taxonomy_version != self.roles.version or jd_taxonomy_version != self.roles.version:
            raise ValueError('CV, JD and temporal taxonomy versions must agree')
        cv = CVExtractionResult.model_validate(cv.model_dump())
        requirement = ExperienceConstraint.model_validate(requirement.model_dump())
        config = ScoringConfig.model_validate(scoring_config.model_dump())
        candidates = self._index(cv.mentions)
        required = self._index(jd_mentions)
        role = self._reference(required, requirement.role_mention_id, 'ROLE')
        industry = self._reference(required, requirement.industry_mention_id, 'INDUSTRY')
        groups = [[self._reference(required, mid, 'INDUSTRY') for mid in group] for group in industry_mention_groups]
        if any(not group or any(m is None for m in group) for group in groups):
            raise ValueError('Empty or missing industry scope reference')
        if industry is not None:
            groups.append([industry])
        if not apply_industry_scope:
            groups = []
        identifiers = [f.id for f in cv.employments]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError('Duplicate employment ID')
        overrides = dict(industry_eligibility or {})
        if set(overrides) - set(identifiers) or any(v is not None and type(v) is not bool for v in overrides.values()):
            raise ValueError('Industry eligibility must reference actual employments and contain bool/None')
        facts, warnings = [], set()
        for fact in sorted(cv.employments, key=lambda f: f.id):
            candidate_role = self._reference(candidates, fact.role_mention_id, 'ROLE')
            candidate_industry = self._reference(candidates, fact.industry_mention_id, 'INDUSTRY')
            for mention in (candidate_role, candidate_industry):
                if mention and not any(e.document_id == mention.evidence.document_id and e.start <= mention.evidence.start and mention.evidence.end <= e.end for e in fact.evidence):
                    raise ValueError('Role/industry reference crosses employment evidence boundary')
            interval = normalize_interval(fact.start_date, fact.end_date, reference_date=reference_date)
            warnings.update(interval.warnings)
            contribution = EMPLOYMENT_CONTRIBUTIONS.get(fact.employment_type)
            if (fact.employment_type == EmploymentType.UNKNOWN and fact.position_raw
                    and (interval.raw_months is not None or interval.raw_days is not None)):
                contribution = Decimal(1)
                warnings.add('EMPLOYMENT_TYPE_UNSPECIFIED_COUNTED_DATED_POSITION')
            relevance = self.roles.resolve(candidate_role, role, config.role_weights, related_allowed)
            if relevance.reason == 'NO_PUBLISHED_ROLE_RELATION':
                warnings.add('SEMANTIC_ROLE_PROVIDER_NOT_CONFIGURED')
            if fact.id in overrides:
                eligible = overrides[fact.id]
            elif not groups:
                eligible = True
            else:
                c = self.roles.approved(candidate_industry, 'INDUSTRY')
                def matches(target):
                    r = self.roles.approved(target, 'INDUSTRY')
                    relation = self.roles.graph.resolve(c['concept_id'], r['concept_id']) if c and r else None
                    return bool(c and r and (c['concept_id'] == r['concept_id'] or
                        relation and (relation['equivalent'] or relation['direction'] == 'NARROWER')))
                eligible = True if all(any(matches(target) for target in group) for group in groups) else None
            effective = None
            if contribution == 0:
                effective, reason = Decimal(0), 'INTERNSHIP_NO_PROFESSIONAL_CONTRIBUTION'
            elif relevance.factor == 0:
                effective, reason = Decimal(0), relevance.reason
            elif eligible is False:
                effective, reason = Decimal(0), 'INDUSTRY_EXCLUDED_BY_CALLER'
            elif contribution is None:
                reason = 'UNKNOWN_EMPLOYMENT_CONTRIBUTION'
            elif relevance.factor is None:
                reason = relevance.reason
            elif eligible is None:
                reason = 'INDUSTRY_RELATION_UNRESOLVED'
            else:
                effective, reason = contribution * relevance.factor, 'QUALIFYING_EMPLOYMENT'
            known = interval.raw_months is not None or interval.raw_days is not None
            disposition = 'EXCLUDED' if effective == 0 else 'INCLUDED' if effective is not None and known else 'UNRESOLVED'
            if disposition == 'UNRESOLVED':
                if effective is not None and not known:
                    reason = 'UNRESOLVED_DURATION'
                warnings.add(reason)
            facts.append(EmploymentTemporal(employment_id=fact.id, role_mention_id=fact.role_mention_id,
                industry_mention_id=fact.industry_mention_id, start_date=fact.start_date, end_date=fact.end_date,
                interval=interval, employment_contribution=contribution, role_relevance=relevance,
                industry_eligible=eligible, effective_contribution=effective, disposition=disposition, reason=reason,
                weighted_months=interval.raw_months * effective if interval.raw_months is not None and effective is not None else None,
                weighted_days=Decimal(interval.raw_days) * effective if interval.raw_days is not None and effective is not None else None,
                evidence=fact.evidence))
        complete = not any(f.disposition == 'UNRESOLVED' for f in facts)
        segments = union_segments(facts)
        months = sum((s.weighted_months for s in segments), Decimal(0))
        tiers = role_credit_tiers(facts) if role is not None else None
        day_precision = all(f.start_date and f.start_date.precision == 'DAY'
                            for f in facts if f.disposition == 'INCLUDED')
        days = sum((s.weighted_days for s in segments), Decimal(0)) if day_precision and segments else None
        return TemporalResult(reference_date=reference_date, taxonomy_version=self.roles.version,
            industry_scope_applied=apply_industry_scope,
            industry_mention_groups=[[m.id for m in group] for group in groups],
            requirement=requirement, role_weights=config.role_weights, employments=facts, segments=segments,
            complete=complete, known_months=months, known_days=days,
            relevant_months=months if complete else None, relevant_days=days if complete else None,
            role_credit_tiers=tiers,
            warnings=sorted(warnings))

    @staticmethod
    def _index(mentions):
        result = {m.id: m for m in mentions}
        if len(result) != len(mentions):
            raise ValueError('Duplicate mention ID')
        return result

    @staticmethod
    def _reference(mentions, identifier, kind):
        if identifier is None:
            return None
        mention = mentions.get(identifier)
        if mention is None or mention.entity_type != kind:
            raise ValueError('Missing or wrong-type temporal mention reference')
        return mention
