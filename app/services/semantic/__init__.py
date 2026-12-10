"""Numeric semantic fallback owned by V2; no eager model imports."""
from .sentence_transformer_provider import SentenceTransformerProvider
from functools import lru_cache


@lru_cache(maxsize=1)
def runtime_provider(*, model_name, min_similarity, cache_dir, offline, match_min_similarity=.65,
                     isolated=False, timeout_seconds=120, max_rss_mb=1536):
    """One provider for the process's trusted runtime configuration."""
    if isolated:
        from .isolated import IsolatedSemanticProvider
        return IsolatedSemanticProvider(model_name=model_name,min_similarity=min_similarity,
            match_min_similarity=match_min_similarity,cache_dir=cache_dir or None,offline=offline,
            timeout_seconds=timeout_seconds,max_rss_mb=max_rss_mb)
    return SentenceTransformerProvider(model_name=model_name,min_similarity=min_similarity,
        match_min_similarity=match_min_similarity,cache_dir=cache_dir or None,offline=offline)

__all__ = ['SentenceTransformerProvider']
