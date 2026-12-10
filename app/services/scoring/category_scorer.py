"""Importance aggregation and active-component/category reweighting."""
from decimal import Decimal

from app.domain.common import Category
from .models import CategoryScoreDraft
from .requirement_scorer import decimal


def assign_choice_winner(unit, config, *, use_winner_category):
    index, winner = max(((i, c) for i, c in enumerate(unit.children)
                         if c.score is not None and c.category is not None),
        key=lambda pair: (pair[1].score,
                          decimal(getattr(config.category_weights, pair[1].category.value)), -pair[0]))
    if use_winner_category:
        unit.category = winner.category
        unit.education_component = winner.education_component
    unit.inputs.update(winning_child=winner.requirement_id, winning_child_path=winner.path,
        winning_child_index=index, winning_category=winner.category.value, winning_child_score=str(winner.score))


def weighted_requirements(units):
    if any(unit.importance_weight is None for unit in units):
        return None, ['IMPORTANCE_UNDEFINED']
    denominator = sum((unit.importance_weight for unit in units), Decimal(0))
    if denominator == 0:
        return None, ['ZERO_IMPORTANCE_DENOMINATOR']
    if any(unit.score is None and unit.importance_weight > 0 for unit in units):
        return None, ['UNRESOLVED_REQUIREMENT_SCORE']
    return sum((unit.score * unit.importance_weight for unit in units if unit.importance_weight > 0), Decimal(0)) / denominator, []


def aggregate_categories(units, config):
    def components(unit):
        if unit.inputs.get('excluded_from_total'):
            return
        if unit.inputs.get('score_by_child_category') or (
                unit.category == 'education' and unit.children and unit.inputs.get('expression_type') == 'ALL_OF'):
            for child in unit.children:
                yield from components(child.model_copy(update={'importance_weight': unit.importance_weight}))
        else:
            yield unit
    units = [child for unit in units for child in components(unit)]
    results = []
    for category in Category:
        members = [unit for unit in units if unit.category == category]
        result = CategoryScoreDraft(category=category, active=bool(members))
        if not members:
            result.effective_weight = Decimal(0)
        elif category != Category.EDUCATION:
            result.score, result.diagnostics = weighted_requirements(members)
        elif any(unit.education_component not in ('degree', 'major') for unit in members):
            result.diagnostics.append('EDUCATION_MIXED_EXPRESSION_POLICY_UNDEFINED')
        else:
            active = {component: [u for u in members if u.education_component == component]
                for component in ('degree', 'major')}
            active = {key: value for key, value in active.items() if value}
            denominator = sum((decimal(getattr(config.education_weights, key)) for key in active), Decimal(0))
            for key, values in active.items():
                score, diagnostics = weighted_requirements(values)
                result.component_scores[key] = score
                result.diagnostics.extend(f'{key}:{code}' for code in diagnostics)
            if denominator == 0:
                result.diagnostics.append('ZERO_EDUCATION_WEIGHT_DENOMINATOR')
            elif all(value is not None or getattr(config.education_weights, key) == 0 for key, value in result.component_scores.items()):
                result.score = sum((value * decimal(getattr(config.education_weights, key))
                    for key, value in result.component_scores.items() if getattr(config.education_weights, key) > 0), Decimal(0)) / denominator
        results.append(result)
    denominator = sum((decimal(getattr(config.category_weights, r.category.value)) for r in results if r.active), Decimal(0))
    for result in results:
        if result.active:
            if denominator:
                result.effective_weight = decimal(getattr(config.category_weights, result.category.value)) / denominator
            else:
                result.diagnostics.append('ZERO_ACTIVE_CATEGORY_WEIGHT_DENOMINATOR')
    return results


def expression_score(kind, children, config):
    if not children or any(child.score is None for child in children):
        return None
    if kind in ('ANY_OF', 'OPEN_ANY_OF'):
        return max(child.score for child in children)
    if kind != 'ALL_OF':
        return None
    if all(child.category == 'education' for child in children):
        members = [child.model_copy(update={'importance_weight': Decimal(1)}) for child in children]
        return next(c.score for c in aggregate_categories(members, config) if c.category == 'education')
    return sum((child.score for child in children), Decimal(0)) / len(children)


def final_score_from_categories(categories, config):
    """Finalize an already-aggregated category snapshot.

    This is shared by the pure scorer and the runtime lower-bound resolver so
    the production workflow never maintains a second copy of the final-score
    formula.
    """
    active = [category for category in categories if category.active]
    if not active:
        return None, ['NO_ACTIVE_SCORING_CATEGORY']
    if any(category.effective_weight is None or
            category.effective_weight > 0 and category.score is None for category in active):
        return None, ['UNRESOLVED_FINAL_SCORE_INPUT']
    denominator = sum((decimal(getattr(config.category_weights, category.category.value))
        for category in active), Decimal(0))
    if denominator == 0:
        return None, ['UNRESOLVED_FINAL_SCORE_INPUT']
    # Delay the shared division so repeating weights do not turn an all-full
    # result into 99.999... or 100.000... .
    value = 100 * sum((category.score * decimal(getattr(config.category_weights, category.category.value))
        for category in active if category.effective_weight > 0), Decimal(0)) / denominator
    return value, []
