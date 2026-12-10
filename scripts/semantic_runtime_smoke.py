"""Explicit real-model smoke. Not imported by startup or unit tests."""
import json
from app.core.api_config import APISettings
from app.services.semantic import runtime_provider
from app.services.scoring.semantic import semantic_similarity_to_factor


def main():
    settings = APISettings()
    if not settings.semantic_enabled:
        print(json.dumps({'status': 'disabled'}))
        return
    provider = runtime_provider(model_name=settings.semantic_model_name,
        min_similarity=settings.semantic_min_similarity, cache_dir=settings.semantic_cache_dir,
        offline=settings.semantic_offline)
    pairs = [('logic hệ thống', 'phân tích logic và luồng xử lý của hệ thống'),
             ('automation', 'tự động hóa quy trình'), ('Python', 'giao tiếp')]
    rows = []
    for requirement, evidence in pairs:
        similarity = provider.compare(requirement, evidence)
        factor = None if similarity is None else str(semantic_similarity_to_factor(
            similarity, provider.min_similarity, .60, .85))
        rows.append({'requirement': requirement, 'evidence': evidence,
            'similarity': similarity, 'factor': factor})
    print(json.dumps({'model': provider.model_name, 'threshold': provider.min_similarity,
        'status': 'ok' if all(row['similarity'] is not None for row in rows) else 'unavailable',
        'results': rows}, ensure_ascii=False))


if __name__ == '__main__':
    main()
