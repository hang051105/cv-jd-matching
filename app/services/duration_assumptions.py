"""Disclosed human-selected duration floors; never write synthetic work dates."""
from decimal import Decimal

POLICY='CV_POSITIVE_EVIDENCE_DURATION_FLOOR_3_MONTHS_V1'
FLOOR_MONTHS=Decimal(3)


def required_months(constraint):
    unit=(constraint.unit or '').casefold()
    if unit not in ('year','years','month','months') or constraint.comparator not in ('GTE','GT'):return None
    value=Decimal(str(constraint.value))*(12 if unit in ('year','years') else 1)
    return value if value>0 else None


def floor_months(constraint,known=None):
    if required_months(constraint) is None:return None
    known=Decimal(str(known)) if known is not None else Decimal(0)
    # Complete measured data wins. Callers must first establish an actual
    # missing-duration claim; a floor is global to the scope, never additive.
    return FLOOR_MONTHS if 0<=known<FLOOR_MONTHS else None


def assumed_months(audit,constraint):
    if POLICY not in audit.warnings:return None
    if audit.atom is None:return None
    primary=audit.primary_candidate_mention_id
    if primary is None:return None
    if audit.assertions.get(primary) in ('NEGATED','LEARNING','ASPIRATIONAL'):return None
    if audit.atom.skill_duration is not None:
        from app.services.matching.role_skill_duration import verified_mobile_floor
        if verified_mobile_floor(audit):
            return floor_months(constraint)
        from app.services.software_classes import verified_class_audit
        if (audit.authorities.get(primary) not in ('EXACT','ALIAS') and not verified_class_audit(audit)) or audit.assertions.get(primary) not in ('USED','STATED'):return None
        if audit.temporal is not None and audit.temporal.complete:return None
        if audit.temporal is not None and not any(f.disposition=='UNRESOLVED'
                and f.interval.raw_months is None and f.interval.raw_days is None for f in audit.temporal.employments):return None
    elif audit.atom.experience_constraint is not None:
        if audit.temporal is None:return None
        if any(f.role_mention_id==primary and f.disposition=='EXCLUDED' for f in audit.temporal.employments):return None
        if any(f.role_mention_id==primary and (f.interval.raw_months is not None or f.interval.raw_days is not None)
               for f in audit.temporal.employments):return None
        if audit.temporal.complete and any(f.disposition=='INCLUDED' for f in audit.temporal.employments):return None
    known=audit.temporal.known_months if audit.temporal else None
    return floor_months(constraint,known)


def minimum_status(months,constraint):
    required=required_months(constraint)
    if required is None:return 'UNKNOWN'
    satisfied=months>required if constraint.comparator=='GT' else months>=required
    return 'SATISFIED' if satisfied else 'PARTIAL'


def apply_floor(result,constraint,audit,config,*,base_score):
    months=assumed_months(audit,constraint);required=required_months(constraint)
    if months is None or required is None:return False
    factor=min(Decimal(1),months/required)
    if constraint.comparator=='GT' and months==required:factor=Decimal(str(config.special_rules.strict_gt_boundary_score))
    known=audit.temporal.known_months if audit.temporal else None
    result.score=base_score*factor
    result.inputs.update(duration_policy=POLICY,assumed_duration_months=str(months),
        measured_duration_months=str(known) if known is not None else None,
        effective_duration_months=str(months),required_duration_months=str(required),
        duration_factor=str(factor),duration_origin='POLICY_ASSUMPTION_NOT_VERIFIED_DATES',duration_complete=False)
    if POLICY not in result.diagnostics:result.diagnostics.append(POLICY)
    return True
