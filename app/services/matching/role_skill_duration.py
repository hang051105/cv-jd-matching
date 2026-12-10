"""Approved developer-role evidence for a development skill's duration.

The user approved the three dated role families for Software Development on
07/11/2026, and on 23/11/2026 extended the policy to Frontend Development
(Frontend/Fullstack Developer), Backend Development (Backend/Fullstack
Developer) and Mobile Application Development (Mobile Developer). This is a
runtime evidence policy, not a taxonomy alias or technology substitution.
"""
from app.domain.requirement import ExperienceConstraint
from app.domain.matching import RequirementMatch
from .context import evidence_union

POLICY='VERIFIED_DEVELOPER_SOFTWARE_DURATION_V1'
FAMILY_POLICY='VERIFIED_DEVELOPER_ROLE_DURATION_V1'
ROLES={'Fullstack Developer','Frontend Developer','Backend Developer'}
ROLE_FAMILIES={
    'Software Development': frozenset(ROLES),
    'Frontend Development': frozenset({'Frontend Developer','Fullstack Developer'}),
    'Backend Development': frozenset({'Backend Developer','Fullstack Developer'}),
    'Mobile Application Development': frozenset({'Mobile Developer'}),
}


def policy_for(label):
    return POLICY if label=='Software Development' else FAMILY_POLICY if label in ROLE_FAMILIES else None
MOBILE_FLOOR = 'MOBILE_ROLE_DURATION_FLOOR_V1'


def verified_mobile_floor(audit):
    return (MOBILE_FLOOR in audit.warnings
            and audit.required_concept_label == 'Mobile Application Development'
            and audit.candidate_concept_label == 'Mobile Developer'
            and audit.taxonomy_relation_type == 'ROLE_SKILL_SCOPE'
            and audit.taxonomy_relation_direction == MOBILE_FLOOR
            and audit.authorities.get(audit.primary_candidate_mention_id) == 'GROUP'
            and audit.temporal is None)


def match_mobile_floor(atom, target, ctx, concepts, audit):
    from app.services.duration_assumptions import POLICY as FLOOR_POLICY, floor_months, minimum_status

    concept = concepts.approved(target)
    if (not atom.skill_duration or not concept or concept['canonical'] != 'Mobile Application Development'
            or audit.temporal is not None or floor_months(atom.skill_duration) is None
            or any(m.concept_id == concept['concept_id'] for m in ctx.cv.mentions)):
        return None
    for fact in ctx.cv.employments:
        role = ctx.mentions.get(fact.role_mention_id)
        role_concept = concepts.approved(role) if role else None
        if (fact.employment_type == 'INTERNSHIP' or not role_concept
                or role_concept['canonical'] != 'Mobile Developer'
                or role.normalization_method not in ('EXACT', 'ALIAS')
                or role.assertion in ('NEGATED', 'LEARNING', 'ASPIRATIONAL')
                or role.evidence.section != 'WORK_EXPERIENCE'):
            continue
        audit.primary_candidate_mention_id = role.id
        audit.assertions = {role.id: role.assertion.value}
        audit.authorities = {role.id: 'GROUP'}
        audit.required_concept_label = concept['canonical']
        audit.candidate_concept_label = role_concept['canonical']
        audit.taxonomy_relation_type = 'ROLE_SKILL_SCOPE'
        audit.taxonomy_relation_direction = MOBILE_FLOOR
        audit.taxonomy_relation_path = [concept['concept_id'], role_concept['concept_id']]
        audit.warnings = [w for w in audit.warnings if w != 'DURATION_NOT_VERIFIED']
        audit.warnings.extend([MOBILE_FLOOR, FLOOR_POLICY])
        _, evidence = ctx.references([role])
        return RequirementMatch(requirement_id=atom.id,
            status=minimum_status(floor_months(atom.skill_duration), atom.skill_duration),
            candidate_mention_ids=[role.id], candidate_fact_ids=[fact.id], evidence=evidence)
    return None


def verified_audit(audit):
    return bool(audit.atom and audit.atom.skill_duration and audit.atom.category=='technical'
        and policy_for(audit.required_concept_label) is not None and policy_for(audit.required_concept_label) in audit.warnings
        and audit.taxonomy_relation_type=='ROLE_SKILL_SCOPE'
        and audit.taxonomy_relation_direction==policy_for(audit.required_concept_label) and len(audit.taxonomy_relation_path)>=2
        and audit.candidate_concept_label in ROLE_FAMILIES[audit.required_concept_label] and audit.temporal is not None
        and audit.temporal.requirement==ExperienceConstraint(duration=audit.atom.skill_duration)
        and audit.temporal.known_months is not None and audit.temporal.known_months>0
        and audit.assertions.get(audit.primary_candidate_mention_id) in ('USED','STATED','UNKNOWN')
        and any(f.role_mention_id==audit.primary_candidate_mention_id and f.disposition=='INCLUDED'
                for f in audit.temporal.employments)
        and audit.authorities.get(audit.primary_candidate_mention_id)=='GROUP')


def match_role_duration(atom,target,ctx,concepts,temporal,jd,config,reference_date,audit):
    approved=concepts.approved(target)
    if (not atom.skill_duration or atom.skill_duration.comparator not in ('GTE','GT')
            or atom.qualifier!='NORMAL' or not approved or approved['canonical'] not in ROLE_FAMILIES):
        return None
    if any(m.concept_id==approved['concept_id'] and m.assertion=='NEGATED' for m in ctx.cv.mentions):
        return None
    roles={}
    facts=[]
    for fact in ctx.cv.employments:
        role=ctx.mentions.get(fact.role_mention_id)
        concept=concepts.approved(role) if role else None
        if (fact.employment_type=='INTERNSHIP' or not fact.start_date or not fact.end_date
                or not concept or concept['entity_type']!='ROLE' or concept['canonical'] not in ROLE_FAMILIES[approved['canonical']]
                or role.normalization_method not in ('EXACT','ALIAS')
                or role.assertion in ('NEGATED','LEARNING','ASPIRATIONAL')
                or role.evidence.section!='WORK_EXPERIENCE'
                or not any(e.document_id==role.evidence.document_id and e.start<=role.evidence.start
                           and role.evidence.end<=e.end for e in fact.evidence)):continue
        roles[role.id]=role;facts.append(fact)
    if not facts:return None
    # Include already proven direct skill owners too, taking a temporal union.
    direct={f.employment_id for f in audit.temporal.employments if f.disposition=='INCLUDED'} if audit.temporal else set()
    identifiers={f.id for f in facts}|direct
    scoped=ctx.cv.model_copy(update={'employments':[f for f in ctx.cv.employments if f.id in identifiers]})
    clock=temporal.calculate(scoped,ExperienceConstraint(duration=atom.skill_duration),jd_mentions=jd.mentions,
        jd_taxonomy_version=jd.taxonomy_version,scoring_config=config,reference_date=reference_date)
    included={f.employment_id for f in clock.employments if f.disposition=='INCLUDED'}
    role_facts=[f for f in facts if f.id in included]
    if not role_facts or clock.known_months is None or clock.known_months<=0:return None
    role_ids=sorted({f.role_mention_id for f in role_facts})
    primary=roles[role_ids[0]]
    audit.temporal=clock
    audit.primary_candidate_mention_id=primary.id
    audit.assertions.update({mid:roles[mid].assertion.value for mid in role_ids})
    audit.authorities.update({mid:'GROUP' for mid in role_ids})
    audit.required_concept_label=approved['canonical']
    audit.candidate_concept_label=concepts.approved(primary)['canonical']
    audit.taxonomy_relation_type='ROLE_SKILL_SCOPE'
    audit.taxonomy_relation_direction=policy_for(approved['canonical'])
    audit.taxonomy_relation_path=[approved['concept_id'],*sorted({roles[mid].concept_id for mid in role_ids})]
    audit.warnings=[w for w in audit.warnings if w!='DURATION_NOT_VERIFIED']+[policy_for(approved['canonical'])]
    from app.services.duration_assumptions import minimum_status
    return RequirementMatch(requirement_id=atom.id,status=minimum_status(clock.known_months,atom.skill_duration),
        candidate_mention_ids=role_ids,candidate_fact_ids=sorted(included),
        evidence=evidence_union([*(roles[mid].evidence for mid in role_ids),
            *(e for f in clock.employments if f.employment_id in included for e in f.evidence)]))
