import numpy as np
from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider


def test_cached_model_is_loaded_by_snapshot_path_not_repository_name(monkeypatch, tmp_path):
    import sys
    from pathlib import Path
    from types import SimpleNamespace
    calls=[]
    snapshot = str(tmp_path / 'pinned-revision')
    from huggingface_hub.errors import LocalEntryNotFoundError
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(set_num_threads=lambda n:None))
    monkeypatch.setitem(sys.modules,'huggingface_hub',SimpleNamespace(snapshot_download=lambda repo,**kw:
        calls.append((repo,kw)) or snapshot))
    monkeypatch.setattr(Path, 'is_file', lambda path: True)
    model=SimpleNamespace(_first_module=lambda:SimpleNamespace(auto_model=SimpleNamespace(config=SimpleNamespace(_commit_hash=None))))
    def load(path,**kw):
        assert path == snapshot
        assert kw['local_files_only'] is True
        return model
    monkeypatch.setitem(sys.modules,'sentence_transformers',SimpleNamespace(SentenceTransformer=load))
    provider=SentenceTransformerProvider(cache_dir='/cache',offline=True)
    assert provider._load_model() is model
    assert provider.model_revision=='pinned-revision'
    assert calls[0][1]['local_files_only'] is True


def test_incomplete_snapshot_downloads_missing_model_files(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock
    from huggingface_hub.errors import LocalEntryNotFoundError

    download = Mock(return_value=str(tmp_path))
    model = Mock()
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(set_num_threads=lambda count: None))
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(snapshot_download=download))
    monkeypatch.setitem(sys.modules, 'sentence_transformers', SimpleNamespace(SentenceTransformer=model))

    SentenceTransformerProvider(cache_dir=str(tmp_path))._load_model()

    assert download.call_count == 2
    assert download.call_args_list[0].kwargs['local_files_only'] is True
    assert 'tokenizer.json' in download.call_args.kwargs['allow_patterns']
    assert model.call_args.args == (str(tmp_path),)
    assert model.call_args.kwargs['local_files_only'] is True


def test_taxonomy_embeddings_are_batched_cached_and_queries_not_retained(monkeypatch):
    calls = []
    class Model:
        def encode(self, texts, **kwargs):
            calls.append(list(texts))
            return np.array([[1.,0.] if t in ('communication','giao tiếp') else [0.,1.] for t in texts])
    provider = SentenceTransformerProvider(offline=True)
    monkeypatch.setattr(provider, '_load_model', lambda: Model())
    labels = ['communication','Python']
    assert provider.rank_texts('giao tiếp', labels, cache_key='v1') == [1.,0.]
    assert provider.rank_texts('giao tiếp', labels, cache_key='v1') == [1.,0.]
    assert calls.count(labels) == 1
    assert not provider._embeddings
    provider.rank_texts('giao tiếp', labels, cache_key='v2')
    assert calls.count(labels) == 2


def test_index_failure_is_optional_and_retry_is_bounded(monkeypatch):
    provider = SentenceTransformerProvider(offline=True)
    calls = []
    def fail():
        calls.append(True)
        raise OSError('fixture')
    monkeypatch.setattr(provider, '_load_model', fail)
    assert provider.rank_texts('x', ['y'], cache_key='v') is None
    assert provider.rank_texts('x', ['y'], cache_key='v') is None
    assert calls == [True]
