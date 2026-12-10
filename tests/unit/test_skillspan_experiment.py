import pytest
from scripts.skillspan_experiment import reconstruct,bio_spans,gold_spans,counts,metrics


def test_mapping_and_adjacent_bio_spans():
    text, offsets = reconstruct(['Build','web','apps',',','SQL'])
    assert text == 'Build web apps , SQL'
    assert bio_spans(['O','B','I','O','B'],offsets) == {(6,14),(17,20)}


def test_union_keeps_nested_but_deduplicates_identical_spans():
    _, offsets = reconstruct(['web','apps'])
    assert gold_spans({'tags_skill':['B','I'],'tags_knowledge':['B','I']},offsets) == {(0,8)}
    assert gold_spans({'tags_skill':['B','I'],'tags_knowledge':['O','B']},offsets) == {(0,8),(4,8)}


def test_exact_metric_rejects_partial_boundary():
    values = counts([(0,3)],[(0,8)])
    assert values == {'tp':0,'fp':1,'fn':1}
    assert metrics(values)['f1']==0


def test_negative_sentence_false_positive_is_counted():
    assert counts([(0,3)],[]) == {'tp':0,'fp':1,'fn':0}


def test_orphan_i_starts_span_without_changing_source_tags():
    tags = ['O','I','I']
    assert bio_spans(tags,[(0,1),(2,3),(4,5)]) == {(2,5)}
    assert tags == ['O','I','I']
