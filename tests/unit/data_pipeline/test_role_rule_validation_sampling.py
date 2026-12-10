from data_pipeline.role_validation_sampling import ValidationSelector


def row(index, status='POSSIBLE', count=1, source='tinix', rule='seed', proposed=None):
    return {'title_normalized': f'title {index}', 'total_count': count,
            'source_counts': {s: count if s == source else 0 for s in ('vietjobs', 'it_job_posting', 'tinix')},
            'current_candidate_status': status, 'current_candidate_groups': ['BACKEND'],
            'current_candidate_signals': [{'rule_id': rule}], 'proposed_groups': ['BACKEND'],
            'proposed_rule_ids': proposed or [], 'issue_categories': []}


def select(rows, tail=10):
    selector = ValidationSelector({'high_frequency_min': 5, 'tail_max': tail, 'examples_per_rule': 2}, ['v2'])
    for item in rows:
        selector.add(item)
    return selector.finish()


def test_mandatory_inclusions_are_never_capped():
    inputs = [row(i, 'AMBIGUOUS') for i in range(52)] + [row(i + 100, count=5) for i in range(200)]
    selected, stats = select(inputs, tail=1)
    assert len(selected) == 252
    assert stats['ambiguous_titles'] == 52
    assert stats['high_frequency_titles'] == 200


def test_tail_is_deterministic_bounded_and_stratified():
    inputs = [row(i, source=('vietjobs', 'it_job_posting', 'tinix')[i % 3], rule=f'seed{i % 20}') for i in range(1000)]
    selected, stats = select(inputs)
    assert (selected, stats) == select(list(reversed(inputs)))
    assert 0 < len(selected) <= 10
    assert stats['tail_strata_available'] == 60
    assert stats['uncovered_tail_strata']
    assert all(any(reason.startswith('TAIL:') for reason in item['selection_stratum']) for item in selected)


def test_all_source_presence_strata_when_budget_sufficient():
    selected, stats = select([row(i, source=s) for i, s in enumerate(('vietjobs', 'it_job_posting', 'tinix'))])
    assert len(selected) == 3
    assert stats['tail_strata_covered'] == 3
    assert all(stats['source_coverage'].values())


def test_rule_examples_can_include_previous_none_without_auto_labels():
    inputs = [row(i, 'NONE', proposed=['v2']) for i in range(100)]
    selected, stats = select(inputs)
    assert len(selected) == 2
    assert stats['rule_id_sample_counts']['v2'] == 2
    assert all('human_decision' not in item for item in selected)


def test_overlap_deduplicates_mandatory_and_rule_examples():
    selected, stats = select([row(1, 'AMBIGUOUS', count=5, proposed=['v2'])])
    assert len(selected) == 1
    assert set(selected[0]['selection_stratum']) == {'HIGH_FREQUENCY', 'ALL_AMBIGUOUS', 'RULE_EXAMPLE:v2'}
    assert stats['mandatory_unique_titles'] == 1
