"""Download MiniLM once and verify a fresh offline CPU provider; no CV data."""
import argparse
import json
import sys
from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache-dir', required=True)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    provider = SentenceTransformerProvider(cache_dir=args.cache_dir, offline=args.offline)
    pairs = [('giao tiếp', 'communication'), ('làm việc nhóm', 'teamwork'),
             ('tự động hóa quy trình', 'workflow automation'), ('Python', 'communication')]
    rows = [dict(left=left, right=right, similarity=provider.compare(left, right)) for left, right in pairs]
    if any(row['similarity'] is None for row in rows):
        print(json.dumps({'status': 'unavailable', 'results': rows}, ensure_ascii=False))
        raise SystemExit(1)
    offline = SentenceTransformerProvider(cache_dir=args.cache_dir, offline=True)
    check = offline.compare(*pairs[0])
    print(json.dumps({'status': 'ok' if check is not None else 'offline_failed',
        'model': provider.model_name, 'device': 'cpu', 'offline_verified': check is not None,
        'results': rows}, ensure_ascii=False))
    if check is None:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
