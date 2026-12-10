"""Skill duration from directly linked employment spans, never unrelated career years."""
from decimal import Decimal
from app.domain.requirement import ExperienceConstraint


def attach_skill_duration(atom, target, ctx, concepts, temporal, jd, config, reference_date, audit):
    if atom.skill_duration is None:return
    approved=concepts.approved(target)
    if approved is None:
        audit.warnings.append('DURATION_NOT_VERIFIED');return
    from app.services.software_classes import TOOL_CLASSES
    software_class=approved['canonical'] in TOOL_CLASSES and atom.qualifier=='GENERIC_CAPABILITY'
    candidates=[m for m in ctx.cv.mentions if m.concept_id==approved['concept_id']]
    links=concepts.generic_group_candidates(target,ctx.cv.mentions,context=ctx) if software_class else concepts.candidates(target,candidates)
    direct={link.mention.id for link in links if (link.method in ('EXACT','ALIAS') or
            software_class and link.relation_type=='GROUP_MEMBERSHIP') and link.mention.assertion=='USED'}
    owners={owner for mid in direct for owner in ctx.owners[mid]}
    employments=[f for f in ctx.cv.employments if f.id in owners]
    if not employments:
        audit.warnings.append('DURATION_NOT_VERIFIED')
        return
    # Keep all mentions for fact references; calculate only the owning employments.
    scoped=ctx.cv.model_copy(update={'employments':employments})
    requirement=ExperienceConstraint(duration=atom.skill_duration)
    audit.temporal=temporal.calculate(scoped,requirement,jd_mentions=jd.mentions,
        jd_taxonomy_version=jd.taxonomy_version,scoring_config=config,reference_date=reference_date)
    audit.warnings.append('UPPER_BOUND_FROM_EMPLOYMENT_SPAN')


def apply_skill_duration(result, atom, audit, config):
    if atom.skill_duration is None or result.score is None or result.score==0:return result
    from app.services.software_classes import verified_class_audit
    software_class=verified_class_audit(audit)
    from .role_skill_duration import verified_audit as verified_role_duration, policy_for as role_duration_policy
    role_duration=verified_role_duration(audit)
    if result.inputs.get('authority') not in ('EXACT','ALIAS') and not software_class and not role_duration:
        result.diagnostics.append('SKILL_DURATION_REQUIRES_EXACT_ALIAS')
        result.score=None
        return result
    if audit.temporal is not None:
        if audit.temporal.requirement!=ExperienceConstraint(duration=atom.skill_duration):
            raise ValueError('Skill temporal requirement differs from scoring requirement')
        if audit.temporal.role_weights!=config.role_weights:
            result.score=None;result.diagnostics.append('ROLE_WEIGHTS_CHANGED_REQUIRES_LIFECYCLE_POLICY');return result
    from app.services.duration_assumptions import apply_floor
    if apply_floor(result,atom.skill_duration,audit,config,base_score=result.score):return result
    temporal=audit.temporal
    if temporal is None or temporal.known_months is None or (not temporal.complete and not any(f.disposition=='INCLUDED' for f in temporal.employments)):
        result.score=None
        result.diagnostics.append('DURATION_NOT_VERIFIED')
        return result
    constraint=atom.skill_duration
    if temporal.requirement != ExperienceConstraint(duration=constraint):
        raise ValueError('Skill temporal requirement differs from scoring requirement')
    if temporal.role_weights != config.role_weights:
        result.score=None;result.diagnostics.append('ROLE_WEIGHTS_CHANGED_REQUIRES_LIFECYCLE_POLICY');return result
    required=Decimal(str(constraint.value))*(12 if constraint.unit in ('year','years') else 1)
    if required<0 or constraint.unit not in ('year','years','month','months') or constraint.comparator not in ('GTE','GT','BETWEEN','LT','LTE'):
        result.score=None;result.diagnostics.append('SKILL_DURATION_CONSTRAINT_UNSUPPORTED');return result
    months=temporal.known_months
    factor=min(Decimal(1),months/required) if required>0 else Decimal(1)
    if constraint.comparator in ('LT','LTE','BETWEEN'):
        cap=Decimal(str(constraint.upper_value))*(12 if constraint.unit in ('year','years') else 1) if constraint.comparator=='BETWEEN' else required
        over=months>=cap if constraint.comparator=='LT' else months>cap
        result.inputs.update(skill_duration_bound_policy='DIRECT_EMPLOYMENT_HARD_CAP_V1',maximum_skill_duration_months=str(cap))
        incomplete=not temporal.complete or any(f.disposition=='INCLUDED' and f.interval.bound_kind=='LOWER_BOUND' for f in temporal.employments)
        if over:
            factor=Decimal(0)
            result.diagnostics.append('SKILL_DURATION_UPPER_BOUND_EXCEEDED')
        elif incomplete:
            result.score=None
            result.diagnostics.append('SKILL_DURATION_UPPER_BOUND_NOT_VERIFIED')
            return result
        elif constraint.comparator in ('LT','LTE'):
            factor=Decimal(1)
    if constraint.comparator=='GT' and months==required:factor=Decimal(str(config.special_rules.strict_gt_boundary_score))
    result.score*=factor
    result.inputs.update(skill_duration_months=str(months),required_skill_duration_months=str(required),
        duration_factor=str(factor),duration_policy=role_duration_policy(audit.required_concept_label) if role_duration else 'VERIFIED_SOFTWARE_CLASS_EMPLOYMENT_UNION_V1' if software_class else 'DIRECT_EMPLOYMENT_UNION_V1',duration_complete=temporal.complete,
        duration_employment_ids=[f.employment_id for f in temporal.employments],
        duration_segments=[s.model_dump(mode='json') for s in temporal.segments])
    result.diagnostics.append('UPPER_BOUND_FROM_EMPLOYMENT_SPAN')
    return result
