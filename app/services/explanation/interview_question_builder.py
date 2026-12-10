from .models import SupportItem
from .templates import QUESTIONS


def build_question(explanation, matched, audit, concept):
    if not concept or not explanation.evidence_ids or audit.atom is None:
        return None
    primary = audit.primary_candidate_mention_id
    assertion = audit.assertions.get(primary)
    if assertion == 'NEGATED':
        return None
    key = None
    if audit.atom.category in ('technical', 'soft_skill'):
        if assertion == 'STATED' and 'USED' not in audit.assertions.values():
            key = 'STATED_NOT_USED'
        elif assertion == 'LEARNING':
            key = 'LEARNING'
    if key is None and audit.atom.category == 'experience' and audit.temporal is not None:
        if any(f.employment_id in matched.candidate_fact_ids and f.disposition == 'INCLUDED'
               and f.role_relevance.authority in ('TAXONOMY', 'SEMANTIC') for f in audit.temporal.employments):
            key = 'PARTIAL_ROLE'
    if key is None and matched.status == 'UNKNOWN':
        key = 'UNCERTAIN_EVIDENCE'
    if key is None:
        return None
    return SupportItem(requirement_id=explanation.requirement_id, path=explanation.path,
        text=QUESTIONS[key].format(concept=concept), template_key=key, evidence_ids=list(explanation.evidence_ids))
