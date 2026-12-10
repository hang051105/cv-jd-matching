"""Summarize explicit matching decisions using the approved v1-style policy."""
from .models import SummaryCandidate, SupportItem


def build_strengths_gaps(explanations, scores):
    by_path = {item.path: item for item in explanations}
    candidates = []
    strengths, gaps, seen = [], [], set()
    def collect(unit, inherited_requiredness=None, alternative_met=False):
        item = by_path[unit.path]
        requiredness = unit.requiredness or inherited_requiredness
        candidates.append(SummaryCandidate(requirement_id=unit.requirement_id, path=unit.path,
            score=unit.score, requiredness=requiredness, evidence_ids=list(item.evidence_ids),
            reason_metadata={'match': item.metadata, 'diagnostics': list(item.diagnostics),
                'scoring_diagnostics': list(unit.diagnostics), 'scoring_inputs': dict(unit.inputs),
                'template_key': item.template_key}))
        label = item.metadata.get('required_concept')
        status = item.metadata.get('matching_status')
        if not unit.children and requiredness in ('REQUIRED', 'PREFERRED') and label and label not in seen:
            text, destination = None, None
            if status == 'SATISFIED' and item.evidence_ids and unit.score is not None:
                text, destination = item.text or f'Có minh chứng đáp ứng {label}.', strengths
            elif requiredness == 'REQUIRED' and not alternative_met and status in ('MISSING', 'PARTIAL'):
                text, destination = item.text or f'Cần kiểm tra thêm mức đáp ứng {label}.', gaps
            if destination is not None:
                seen.add(label)
                destination.append(SupportItem(requirement_id=unit.requirement_id, path=unit.path,
                    text=text, template_key=item.template_key or 'MATCH_SUMMARY',
                    evidence_ids=list(item.evidence_ids), requirement_score=unit.score))
        alternative_met |= item.metadata.get('expression_type') in ('ANY_OF', 'OPEN_ANY_OF') and status == 'SATISFIED'
        for child in unit.children:
            collect(child, requiredness, alternative_met)
    for unit in scores.requirement_scores:
        collect(unit)
    return strengths, gaps, candidates, []
