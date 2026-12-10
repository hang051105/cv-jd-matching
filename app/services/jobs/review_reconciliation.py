"""Reconcile derived review items against actual, current source coverage.

Only handled review classes are touched; confirmation cannot resolve an unknown
argument, role scope or quantity. Auto-reconciled items are reopened when proof
disappears. No caller-supplied resolved flag substitutes for source coverage.
"""
import copy
from app.services.jd_extractor.admission import proposal_explanation
from app.services.jd_extractor.source_frames import build_source_frame, refine_source_frame

POLICY = 'CURRENT_SOURCE_COVERAGE_V1'


def reconcile(value):
    from .custom_review import atom_ids, confirmed
    mentions = {m.id: m for m in value.mentions}
    clauses = {c.id: c for c in value.requirement_clauses}
    for item in value.review_items:
        managed = item.details.get('reconciliation_policy') == POLICY
        if item.resolved and not managed:
            continue
        proven = False
        handled = False
        if item.message.startswith('UNRESOLVED_CONCEPT:') and item.source_id in mentions:
            handled = True
            mention = mentions[item.source_id]
            owners = [a for a in value.requirement_atoms if mention.id in a.mention_ids]
            proven = bool(mention.concept_id or owners and all(confirmed(value, a) for a in owners))
        elif item.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:') and item.source_id in clauses:
            handled = True
            clause = clauses[item.source_id]
            ids = set(atom_ids(clause.expression))
            atoms = [a for a in value.requirement_atoms if a.id in ids]
            local = []
            for atom in atoms:
                for mid in atom.mention_ids:
                    mention = mentions[mid]
                    # A valid explicit confirmation explains only its own
                    # literal source span; never the rest of the sentence.
                    if mention.concept_id or confirmed(value, atom):
                        clone = copy.deepcopy(mention)
                        if not clone.concept_id:
                            clone.concept_id = 'source-confirmed-literal'
                        local.append(clone)
            proposals = item.details.get('proposals', [])
            if clause.evidence and proposals:
                ev = clause.evidence[0]
                frame = refine_source_frame(build_source_frame(ev.text, ev.start, ev.section), ev.text, local)
                covered = []
                for proposal in proposals:
                    start, end = proposal.get('start'), proposal.get('end')
                    surface = proposal.get('surface')
                    if not isinstance(start, int) or not isinstance(end, int) or not isinstance(surface, str):
                        covered.append(False)
                        continue
                    if not (ev.start <= start < end <= ev.end) or ev.text[start-ev.start:end-ev.start] != surface:
                        covered.append(False)
                        continue
                    covered.append(proposal_explanation(proposal, local, frame)[2])
                proven = bool(covered) and all(covered)
        if handled:
            item.resolved = proven
            if proven:
                item.details['reconciliation_policy'] = POLICY
            elif managed:
                item.details.pop('reconciliation_policy', None)
    return value
