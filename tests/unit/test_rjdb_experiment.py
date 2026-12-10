"""Artificial fixtures: validate experiment statistics, not recruitment quality."""
import pytest

from scripts.rjdb_experiment import encode_documents, measure, normalize, write_new


def row(p, n, status='success'):
    return {'positive': {'status': status, 'score': p}, 'negative': {'status': status, 'score': n}}


def test_pairwise_counts_and_ties():
    stats = measure([row(2, 1), row(1, 2), row(1, 1)])
    assert (stats['wins'], stats['losses'], stats['ties']) == (1, 1, 1)
    assert stats['pairwise_accuracy_tie_half'] == .5
    assert stats['complete_query_rate'] == 1


def test_failures_are_not_zero_scores():
    stats = measure([row(2, 1), row(None, None, 'incomplete')])
    assert stats['pairwise_accuracy_tie_half'] == 1
    assert stats['conservative_all_queries_failure_zero'] == .5
    assert stats['complete_query_rate'] == .5
    assert stats['successful_documents'] == 2


def test_no_valid_queries_is_undefined():
    assert measure([row(None, None, 'error')])['pairwise_accuracy_tie_half'] is None


def test_preprocessing_is_stable():
    assert normalize('  PYTHON\n  SQL ') == 'python sql'


def test_no_overwrite(tmp_path):
    path = tmp_path / 'result.json'
    write_new(path, {'old': 1})
    with pytest.raises(FileExistsError):
        write_new(path, {'new': 1})


def test_embedding_keeps_tail_chunks():
    import numpy as np
    class Tokenizer:
        def encode(self, text, **kwargs):
            return list(range(len(text.split())))
        def num_special_tokens_to_add(self, **kwargs):
            return 2
        def decode(self, tokens, **kwargs):
            return ' '.join(map(str, tokens))
    class Model:
        max_seq_length = 4
        tokenizer = Tokenizer()
        def encode(self, chunks, **kwargs):
            self.chunks = chunks
            return np.asarray([[1, 0] if chunk != '4' else [0, 1] for chunk in chunks])
    model = Model()
    vectors = encode_documents(['a b c d e'], model)
    assert len(model.chunks) == 3
    assert vectors[0, 1] > 0
    assert np.linalg.norm(vectors[0]) == pytest.approx(1)
