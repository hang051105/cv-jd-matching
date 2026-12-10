from decimal import Decimal

from app.domain.matching import RequirementMatch, ExperienceBreakdown
from app.domain.requirement import NumericComparator
from .context import evidence_union
from .policy import numeric_satisfies


def _undated_role_evidence(cv,target,temporal,config,result):
    """A compatible asserted role, never an unrelated job or project title."""
    if result.complete and any(f.disposition=='INCLUDED' for f in result.employments):return None
    by_id={m.id:m for m in cv.mentions};owned={f.role_mention_id for f in cv.employments}
    unresolved={f.employment_id for f in result.employments if f.disposition=='UNRESOLVED'
                and f.interval.raw_months is None and f.interval.raw_days is None}
    def compatible(m):
        if m is None or m.assertion in ('NEGATED','ASPIRATIONAL','LEARNING'):return False
        if target is None:return True
        relevance=temporal.roles.resolve(m,target,config.role_weights)
        return relevance.factor==Decimal(str(config.role_weights.exact)) and relevance.authority in ('EXACT_ALIAS','TAXONOMY')
    for fact in cv.employments:
        if fact.employment_type=='INTERNSHIP' or fact.id not in unresolved:continue
        m=by_id.get(fact.role_mention_id)
        if target is None and m is None:
            m=next((by_id[mid] for mid in fact.skill_mention_ids if mid in by_id
                    and by_id[mid].assertion=='USED'),None)
        if compatible(m):return m
    for m in cv.mentions:
        if (m.entity_type=='ROLE' and m.id not in owned and m.evidence.section not in ('PROJECTS','CAREER_OBJECTIVE')
                and m.assertion in ('STATED','USED') and compatible(m)):
            return m
    return None


def experience_match(atom, jd, cv, temporal, config, reference_date, audit, industry_groups=()):
    constraint = atom.experience_constraint
    if constraint is None:
        audit.warnings.append('MISSING_EXPERIENCE_CONSTRAINT')
        return RequirementMatch(requirement_id=atom.id, status='UNKNOWN')
    scope_args = {'industry_mention_groups': industry_groups} if industry_groups else {}
    related_allowed = getattr(atom.qualifier, 'value', atom.qualifier) in ('RELATED_ALLOWED', 'EQUIVALENT_ALLOWED')
    scope_args['related_allowed'] = related_allowed
    result = temporal.calculate(cv, constraint, jd_mentions=jd.mentions,
        jd_taxonomy_version=jd.taxonomy_version, scoring_config=config, reference_date=reference_date, **scope_args)
    if industry_groups or constraint.industry_mention_id:
        audit.industry_temporal = result.model_copy(deep=True)
        result = temporal.calculate(cv, constraint, jd_mentions=jd.mentions,
            jd_taxonomy_version=jd.taxonomy_version, scoring_config=config, reference_date=reference_date,
            apply_industry_scope=False, related_allowed=related_allowed)
    if result.taxonomy_version != jd.taxonomy_version or result.requirement != constraint or result.reference_date != reference_date:
        raise ValueError('Temporal result does not belong to this matching context')
    audit.temporal = result.model_copy(deep=True)
    audit.warnings.extend(result.warnings)
    target = next((m for m in jd.mentions if m.id == constraint.role_mention_id), None)
    owned_roles = {f.role_mention_id for f in cv.employments}
    generic_management=bool(target and 'GENERIC_MANAGEMENT_ROLE' in target.detection_reasons)
    def management_claim(mention):
        if (not target or 'GENERIC_MANAGEMENT_ROLE' not in target.detection_reasons
                or mention.entity_type!='ROLE' or mention.id in owned_roles
                or mention.assertion in ('NEGATED','ASPIRATIONAL','LEARNING')):return False
        if mention.evidence.section=='PROJECTS' and 'CV_UNVERIFIED_MANAGEMENT_CLAIM' not in mention.detection_reasons:
            return False
        relevance=temporal.roles.resolve(mention,target,config.role_weights)
        return relevance.reason in ('REVIEWED_GENERIC_MANAGEMENT_SCOPE','SAME_APPROVED_CONCEPT')
    claim_only = bool(target and target.concept_id and result.known_months == 0
        and not any(f.disposition == 'INCLUDED' for f in result.employments)
        and ((not generic_management and any(m.entity_type == 'ROLE' and m.concept_id == target.concept_id
            and m.normalization_method in ('EXACT','ALIAS') and m.assertion in ('STATED','USED')
            and m.id not in owned_roles for m in cv.mentions)) or any(management_claim(m) for m in cv.mentions)))
    if claim_only:
        audit.warnings.append('ROLE_DURATION_CLAIM_UNVERIFIED')
    duration = constraint.duration
    unit = (duration.unit or '').casefold()
    from app.services.role_credit import credited_months
    minimum = duration.comparator in ('GT', 'GTE')
    if unit in ('year', 'years'):
        threshold = duration.model_copy(update={'value': float(Decimal(str(duration.value)) * 12),
            'upper_value': float(Decimal(str(duration.upper_value)) * 12) if duration.upper_value is not None else None})
        amount = credited_months(result, threshold.value) if minimum else result.known_months
        lower = amount
    elif unit in ('month', 'months'):
        threshold = duration
        amount = credited_months(result, threshold.value) if minimum else result.known_months
        lower = amount
    elif unit in ('day', 'days'):
        amount, lower, threshold = result.relevant_days, result.known_days, duration
    else:
        amount, lower, threshold = None, None, duration
        audit.warnings.append('UNSUPPORTED_EXPERIENCE_UNIT')
    bounded = duration.comparator in ('LT', 'LTE', 'BETWEEN')
    lower_bound = not result.complete or any(f.disposition == 'INCLUDED' and f.interval.bound_kind == 'LOWER_BOUND' for f in result.employments)
    cap = threshold.upper_value if duration.comparator == 'BETWEEN' else threshold.value
    violated = bounded and amount is not None and (amount >= Decimal(str(cap)) if duration.comparator == 'LT' else amount > Decimal(str(cap)))
    from app.services.duration_assumptions import POLICY,floor_months,minimum_status
    eligible=None if constraint.industry_mention_id else _undated_role_evidence(cv,target,temporal,config,result)
    assumed=floor_months(duration,result.known_months) if eligible else None
    if assumed is not None:
        audit.warnings.append(POLICY)
        audit.primary_candidate_mention_id=eligible.id
        audit.assertions[eligible.id]=eligible.assertion.value
        audit.authorities[eligible.id]=eligible.normalization_method.value
        status=minimum_status(assumed,duration)
    elif claim_only:
        status = 'UNKNOWN'
    elif violated:
        status = 'MISSING'
        audit.warnings.append('EXPERIENCE_UPPER_BOUND_EXCEEDED')
    elif bounded and lower_bound:
        status = 'UNKNOWN'
        audit.warnings.append('EXPERIENCE_UPPER_BOUND_NOT_VERIFIED')
    elif amount is None:
        # A known lower bound can prove an unbounded minimum, not EQ/LT/LTE.
        if lower is not None and threshold.comparator in ('GT', 'GTE') and numeric_satisfies(lower, threshold):
            status = 'SATISFIED'
        else:
            status = 'UNKNOWN'
    elif numeric_satisfies(amount, threshold):
        status = 'SATISFIED'
    elif threshold.comparator in ('GT', 'GTE', 'BETWEEN') and amount > Decimal(0):
        status = 'PARTIAL'
    else:
        status = 'MISSING' if result.complete else 'UNKNOWN'
    if audit.industry_temporal is not None and status == 'SATISFIED':
        scoped = audit.industry_temporal.known_months
        if scoped is None or not numeric_satisfies(scoped, threshold):
            status = 'PARTIAL'
    facts = [f for f in result.employments if f.disposition != 'EXCLUDED']
    ids = sorted(f.employment_id for f in facts)
    source_facts = {f.id: f for f in cv.employments}
    source_mentions = {m.id: m for m in cv.mentions}
    evidence = evidence_union([e for f in facts for e in f.evidence
        if any(raw and raw in e.text for raw in (
            f.start_date.raw if f.start_date else None, f.end_date.raw if f.end_date else None,
            source_facts[f.employment_id].position_raw, source_facts[f.employment_id].company))
        or any(mid and e.start <= source_mentions[mid].evidence.start and source_mentions[mid].evidence.end <= e.end
               for mid in (f.role_mention_id, f.industry_mention_id))])
    return RequirementMatch(requirement_id=atom.id, status=status, candidate_fact_ids=ids,
        candidate_mention_ids=sorted({mid for f in facts for mid in (f.role_mention_id, f.industry_mention_id) if mid}
            | ({eligible.id} if assumed is not None else set())),
        evidence=evidence_union([*evidence,*([eligible.evidence] if assumed is not None else [])]), experience_breakdown=ExperienceBreakdown(employment_ids=ids,
            relevant_years=float(result.relevant_years) if result.relevant_years is not None else None,
            evidence=evidence, warnings=list(result.warnings)))
