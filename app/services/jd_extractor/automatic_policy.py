"""Automatic source projection preserves every active requirement and its logic."""
from app.domain.common import ReviewItem
from app.domain.requirement import JDExtractionResult, RequirementExpression
from .structure import stable_id

AUTOMATIC_POLICY_VERSION='automatic-jd-2.0.0'
BENCHMARK_SCOPE_POLICY_VERSION = 'benchmark-score-supported-targets-1.0.0'
BENCHMARK_REVIEW_POLICY_VERSION = 'benchmark-exclude-unresolved-1.0.0'


def automatic_interpretation(value: JDExtractionResult) -> JDExtractionResult:
    value=JDExtractionResult.model_validate(value.model_dump())
    decisions=[];original_count=len(value.requirement_clauses)
    def inspect(node,cid):
        if node.type=='AMBIGUOUS':decisions.append(dict(action='RETAIN_UNRESOLVED_LOGIC',clause_id=cid,source_text=node.source_text))
        for child in node.children:inspect(child,cid)
    kept=[]
    for clause in value.requirement_clauses:
        if clause.requiredness not in ('REQUIRED','PREFERRED'):
            decisions.append(dict(action='EXCLUDE_NON_REQUIREMENT',clause_id=clause.id,requiredness=clause.requiredness.value))
            continue
        inspect(clause.expression,clause.id);kept.append(clause)
    value.requirement_clauses=kept
    expressions=[c.expression for c in kept]
    value.requirement_tree=expressions[0] if len(expressions)==1 else RequirementExpression(type='ALL_OF',children=expressions) if expressions else None
    value.review_items.append(ReviewItem(id=stable_id('review',value.document_id,AUTOMATIC_POLICY_VERSION),
        source_id=value.document_id,mandatory=False,resolved=True,
        message='AUTOMATIC_SCORING_PROJECTION: '+AUTOMATIC_POLICY_VERSION,
        details={'policy_version':AUTOMATIC_POLICY_VERSION,'review_status':'AUTOMATIC',
                 'original_clauses':original_count,'retained_clauses':len(kept),'decisions':decisions,
                 'active_requirements_removed':0,'assumed_relations':0}))
    return JDExtractionResult.model_validate(value.model_dump())


def benchmark_scoring_projection(value: JDExtractionResult, *, exclude_unresolved=False):
    """Project only the benchmark's supported targets, preserving source logic."""
    from app.services.jobs.custom_review import atom_ids
    from app.services.jobs.review_validation import unscorable_target

    atoms = {atom.id: atom for atom in value.requirement_atoms}
    mentions = {mention.id: mention for mention in value.mentions}
    decisions = []

    def prune(node):
        if node.type == 'ATOM':
            atom = atoms[node.atom_id]
            reason = ('UNSUPPORTED_SCORING_SCOPE' if exclude_unresolved and atom.unsupported_scope
                      else unscorable_target(value, atom, [mentions[mid] for mid in atom.mention_ids]))
            return (None, {atom.id: reason}) if reason else (node, {})
        if node.type == 'AMBIGUOUS':
            if exclude_unresolved:
                return None, {identifier: 'AMBIGUOUS_REQUIREMENT' for identifier in atom_ids(node)} or {None: 'AMBIGUOUS_REQUIREMENT'}
            return node, {}
        parts = [prune(child) for child in node.children]
        reasons = {key: reason for _, found in parts for key, reason in found.items()}
        if not reasons:
            return node, {}
        # Dropping an alternative or a counted option would change the rule.
        if node.type != 'ALL_OF':
            return None, reasons
        remaining = [child for child, _ in parts if child is not None]
        if not remaining:
            return None, reasons
        return (remaining[0] if len(remaining) == 1 else
                node.model_copy(update={'children': remaining})), reasons

    clauses = []
    active = [c for c in value.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')]
    for clause in active:
        projected, reasons = prune(clause.expression)
        if projected is not None:
            clauses.append(clause.model_copy(update={'expression': projected}))
        if reasons:
            kept = set(atom_ids(projected)) if projected is not None else set()
            decisions.append(dict(clause_id=clause.id, requiredness=clause.requiredness.value,
                excluded_atom_ids=sorted(set(atom_ids(clause.expression)) - kept),
                blocker_by_atom={key: reason for key, reason in reasons.items() if key is not None},
                **({'excluded_reasons': sorted(set(reasons.values()))} if exclude_unresolved else {}),
                evidence=[ev.model_dump(mode='json') for ev in clause.evidence]))
    roots = [clause.expression for clause in clauses]
    tree = roots[0] if len(roots) == 1 else RequirementExpression(type='ALL_OF', children=roots) if roots else None
    # The runtime adapter (engine_pipeline.jd_snapshot) reads 'X–Y years' as at
    # least X (user decision E1, 13/11/2026); the benchmark must score the same JD view.
    from app.services.processing.engine_pipeline import DURATION_RANGE_POLICY, range_as_minimum
    atoms_view = [range_as_minimum(atom) for atom in value.requirement_atoms]
    return value.model_copy(update={'requirement_clauses': clauses, 'requirement_tree': tree,
                                    'requirement_atoms': atoms_view}), dict(
        duration_range_policy=DURATION_RANGE_POLICY,
        policy_version=BENCHMARK_REVIEW_POLICY_VERSION if exclude_unresolved else BENCHMARK_SCOPE_POLICY_VERSION,
        original_active_clauses=len(active),
        retained_active_clauses=len(clauses), original_active_atoms=len(set().union(*(atom_ids(c.expression) for c in active))),
        retained_active_atoms=len(set().union(*(atom_ids(c.expression) for c in clauses))), exclusions=decisions)
