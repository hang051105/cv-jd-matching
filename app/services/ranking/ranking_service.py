"""Pure competition ranking. No score calculation, PII, database or clock."""
from .models import RankingEntry, RankedEntry
from .tie_breaker import conditional_categories, ranking_key


def _requirement_scope(unit):
    dynamic = bool(unit.inputs.get('winner_category_scoring'))
    return (unit.requirement_id, unit.path, None if dynamic else unit.category,
            None if dynamic else unit.education_component, dynamic,
            unit.requiredness, unit.importance, unit.importance_weight,
            unit.inputs.get('expression_type'), unit.inputs.get('excluded_from_total'),
            tuple(_requirement_scope(child) for child in unit.children))


class RankingService:
    def rank(self, entries: list[RankingEntry]) -> list[RankedEntry]:
        entries = [RankingEntry.model_validate(entry.model_dump()) for entry in entries]
        if not entries:
            return []
        for field in ('matching_result_id', 'application_id', 'submission_id', 'candidate_id'):
            if len({getattr(entry, field) for entry in entries}) != len(entries):
                raise ValueError('Duplicate current ranking identity: ' + field)
        first = entries[0]
        for entry in entries:
            if entry.job_version_id != first.job_version_id:
                raise ValueError('Mixed JobVersion ranking inputs')
            for field in ('active_scoring_config_version', 'scorer_version', 'scoring_config',
                          'importance_overrides', 'taxonomy_version', 'matcher_version', 'jd_extractor_version',
                          'cv_extractor_version', 'runtime_resolution_policy', 'language_conversion_version'):
                if getattr(entry.scores, field) != getattr(first.scores, field):
                    raise ValueError('Mixed scoring state: ' + field)
            categories = entry.scores.category_scores
            if len({item.category for item in categories}) != len(categories):
                raise ValueError('Duplicate category score')
            active_scope = {item.category: item.effective_weight for item in categories if item.active}
            expected_scope = {item.category: item.effective_weight for item in first.scores.category_scores if item.active}
            conditional = conditional_categories(first.scores.requirement_scores)
            if (set(active_scope) - conditional != set(expected_scope) - conditional
                    or not conditional and active_scope != expected_scope):
                raise ValueError('Mixed active scoring categories or effective weights')
            if tuple(_requirement_scope(unit) for unit in entry.scores.requirement_scores) != tuple(
                    _requirement_scope(unit) for unit in first.scores.requirement_scores):
                raise ValueError('Mixed requirement scope or effective importance weights')
        keyed = [(entry, ranking_key(entry)) for entry in entries]
        active = [any(key[i] is not None for _, key in keyed) for i in range(4)]
        for i, applicable in enumerate(active):
            if applicable and any(key[i] is None for _, key in keyed):
                raise ValueError('Mixed null/numeric ranking criterion')
        # Stable identity controls serialization inside a tie only. It cannot
        # change rank and is not a fifth business criterion. Python's stable
        # sort preserves this order for equal four-key tuples.
        keyed.sort(key=lambda pair: pair[0].submission_id)
        keyed.sort(key=lambda pair: tuple(value for value, enabled in zip(pair[1], active) if enabled), reverse=True)
        result, previous, rank = [], None, 0
        for position, (entry, key) in enumerate(keyed, 1):
            if key != previous:
                rank = position
            previous = key
            result.append(RankedEntry(matching_result_id=entry.matching_result_id,
                application_id=entry.application_id, submission_id=entry.submission_id,
                candidate_id=entry.candidate_id, job_version_id=entry.job_version_id,
                active_scoring_config_version=entry.scores.active_scoring_config_version,
                rank=rank, final_score=entry.scores.final_score))
        return result
