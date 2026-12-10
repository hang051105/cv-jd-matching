"""Exactly four business keys; missing criteria are skipped, never zeroed."""


def category_value(scores, category):
    matches = [item for item in scores.category_scores if item.category == category]
    if not matches:
        return None
    item = matches[0]
    if not item.active:
        if item.score is not None:
            raise ValueError('Inactive ranking category has a numeric score')
        return None
    if item.score is None:
        raise ValueError('Active ranking category has unresolved score')
    return item.score


def conditional_categories(units):
    categories = set()
    for unit in units:
        if unit.inputs.get('winner_category_scoring'):
            categories.update(child.category for child in unit.children)
        categories.update(conditional_categories(unit.children))
    return categories


def ranking_key(entry):
    score = entry.scores
    if score.final_score is None:
        raise ValueError('Cannot rank an unresolved final score')
    if score.required_score is None and any(unit.requiredness == 'REQUIRED' and
            (unit.importance_weight is None or unit.importance_weight > 0) for unit in score.requirement_scores):
        raise ValueError('REQUIRED summary is unresolved, not absent')
    conditional = conditional_categories(score.requirement_scores)
    return (score.final_score, score.required_score,
        *(None if category in conditional else category_value(score, category)
          for category in ('technical', 'experience')))
