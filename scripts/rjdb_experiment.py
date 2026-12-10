"""Reproducible offline RJDB experiment. Reads source labels; never writes Mongo.

Commands: prepare, baseline, system, report. Outputs are append-only/checkpointed.
The system condition is automatic text extraction without human JD review,
not a simulation of publication, OCR, HTTP, persistence or production ranking.
"""
import argparse
from scripts import evaluation_integrity as integrity
from scripts.evaluation_integrity import require
import asyncio
import csv
import hashlib
import json
import math
import platform
import statistics
import time
import unicodedata
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/evaluation-data-20261010/sources/rjdb/data'
DEFAULT_RUN = ROOT / 'artifacts/basic-rjdb-evaluation-20261022'
FIELDS = ('Job-Description', 'Resume-matched', 'Resume-unmatched')


def sha(value):
    return hashlib.sha256(value).hexdigest()


def file_hash(path):
    return sha(Path(path).read_bytes())


def normalize(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def load_split(split, limit=0):
    rows = []
    for i, line in enumerate((SOURCE / (split + '.jsonl')).read_text(encoding='utf-8').splitlines()):
        if not line.strip():
            continue
        raw = json.loads(line)
        if any(not isinstance(raw.get(key), str) or not raw[key].strip() for key in FIELDS):
            raise ValueError('Invalid RJDB text at source row ' + str(i))
        job = raw[FIELDS[0]]
        # Only raw document strings reach score functions; source labels stay in this adapter.
        rows.append({'query_id': f'{split}-{i:04d}', 'source_row': i,
                     'jd': job, 'positive': raw[FIELDS[1]], 'negative': raw[FIELDS[2]]})
    if limit:
        rows = sorted(rows, key=lambda row: sha(row['jd'].encode()))[:limit]
    return rows


def fingerprint():
    return integrity.source_fingerprint(ROOT)

def prepare(args):
    dev, test = load_split('dev'), load_split('test')
    overlaps = {}
    for field in ('jd', 'positive', 'negative'):
        a, b = ({normalize(row[field]) for row in rows} for rows in (dev, test))
        overlaps[field] = len(a & b)
    all_dev_cv = {normalize(row[k]) for row in dev for k in ('positive', 'negative')}
    all_test_cv = {normalize(row[k]) for row in test for k in ('positive', 'negative')}
    overlaps['cv_any_label'] = len(all_dev_cv & all_test_cv)
    source_fingerprint, hashes = fingerprint()
    from app.domain.scoring import ScoringConfig
    from app.services.jd_extractor.structure import EXTRACTOR_VERSION as jd
    from app.services.cv_extractor.structure import EXTRACTOR_VERSION as cv
    from app.services.matching.models import MATCHER_VERSION
    from app.services.scoring.models import SCORER_VERSION
    from app.services.temporal_engine.models import TemporalResult
    temporal_version = TemporalResult.model_fields['engine_version'].default
    manifest = {'prepared_at': datetime.now(timezone.utc).isoformat(), 'protocol_version': 'RJDB_OFFLINE_TEXT_V1',
        'source_revision': '5a8e7069f7dfc1f26ded969340ab4a1648fb0c7f',
        'source_labels': 'GPT-4 generated matched/unmatched; not human gold',
        'split_counts': {'dev': len(dev), 'test': len(test)}, 'normalized_overlap': overlaps,
        'dev_smoke_ids': [row['query_id'] for row in load_split('dev', 20)],
        'test_ids': [row['query_id'] for row in test],
        'reference_date': '2026-10-15', 'taxonomy': str(args.taxonomy.relative_to(ROOT)),
        'taxonomy_sha256': file_hash(args.taxonomy),
        'language_artifact_sha256': file_hash(ROOT / 'data/reference/language_conversion_v1.json'),
        'source_hashes': {split: file_hash(SOURCE / (split + '.jsonl')) for split in ('dev', 'test')},
        'source_fingerprint': source_fingerprint, 'code_hashes': hashes,
        'versions': {'jd': jd, 'cv': cv, 'matcher': MATCHER_VERSION, 'scorer': SCORER_VERSION, 'temporal': temporal_version},
        'scoring_config': ScoringConfig().model_dump(mode='json'),
        'environment': {'python': platform.python_version(), 'platform': platform.platform(), 'threads': args.threads},
        'conditions': ['tfidf_char_3_5', 'minilm_chunked', 'system_auto_semantic'],
        'policy': {'tfidf_fit': 'all dev documents; no test fit', 'ties_absolute_tolerance': 1e-9,
                   'test_tuning': 'none; defaults frozen before dev smoke',
                   'system': 'raw text; automatic JD extraction; no invented recruiter confirmation; no DB',
                   'failures': 'never imputed as candidate score zero'},
        'limitations': ['Offline validated taxonomy artifact, not verified Mongo published default.',
                        'No PDF/OCR, human JD review, auth, API, persistence or deployment benchmark.',
                        'RJDB occupational scope is broader than IT taxonomy.']}
    from huggingface_hub import snapshot_download
    local = snapshot_download('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',cache_dir=str(args.cache),local_files_only=True)
    manifest['embedding_revision'] = Path(local).name
    manifest['embedding_local_path'] = str(local)
    manifest['model_hashes'] = integrity.model_hashes(local)
    integrity.seal_manifest(manifest)
    write_new(args.run / 'manifest.json', manifest)
    print('Prepared manifest: dev=%s test=%s overlap=%s' % (len(dev), len(test), overlaps), flush=True)


def verify(args):
    manifest = json.loads((args.run / 'manifest.json').read_text(encoding='utf-8'))
    integrity.verify_manifest(manifest)
    require(integrity.model_hashes(manifest['embedding_local_path'])==manifest['model_hashes'],'Embedding model bytes changed')
    if manifest['language_artifact_sha256'] != file_hash(ROOT / 'data/reference/language_conversion_v1.json'):
        raise ValueError('Language conversion differs from frozen manifest')
    for split, expected in manifest['source_hashes'].items():
        if file_hash(SOURCE / (split + '.jsonl')) != expected:
            raise ValueError('Source dataset changed')
    if manifest['source_fingerprint'] != fingerprint()[0] or manifest['taxonomy_sha256'] != file_hash(args.taxonomy):
        raise ValueError('Code/taxonomy differs from frozen manifest; create a new run')
    return manifest


def append(path, row):
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
        stream.flush()


def encode_documents(texts, model):
    import numpy as np
    chunks, owners, weights = [], [], []
    width = model.max_seq_length - model.tokenizer.num_special_tokens_to_add(pair=False)
    for owner, text in enumerate(texts):
        tokens = model.tokenizer.encode(text, add_special_tokens=False)
        if not tokens:
            raise ValueError('Empty document')
        for start in range(0, len(tokens), width):
            part = tokens[start:start + width]
            chunks.append(model.tokenizer.decode(part, skip_special_tokens=True))
            owners.append(owner)
            weights.append(len(part))
    vectors = model.encode(chunks, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
    totals = np.zeros((len(texts), vectors.shape[1]), dtype=np.float64)
    np.add.at(totals, owners, vectors * np.asarray(weights)[:, None])
    norms = np.linalg.norm(totals, axis=1, keepdims=True)
    if not np.all(norms > 0):
        raise ValueError('Zero document vector')
    return totals / norms


def baseline(args):
    manifest = verify(args)
    rows = load_split(args.split, args.limit)
    target = args.run / (args.method + '-' + args.split + '.jsonl')
    if target.exists():
        raise FileExistsError('Baseline output exists; preserve it')
    import numpy as np
    begun = time.perf_counter()
    texts = [row[k] for row in rows for k in ('jd', 'positive', 'negative')]
    if args.method == 'tfidf':
        from sklearn.feature_extraction.text import TfidfVectorizer
        import sklearn
        dev = load_split('dev')
        fit = list(dict.fromkeys(normalize(row[k]) for row in dev for k in ('jd', 'positive', 'negative')))
        vectorizer = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), sublinear_tf=True,
                                   lowercase=False, preprocessor=normalize, norm='l2')
        vectorizer.fit(fit)
        vectors = vectorizer.transform(texts)
        positive = np.asarray(vectors[0::3].multiply(vectors[1::3]).sum(axis=1)).ravel()
        negative = np.asarray(vectors[0::3].multiply(vectors[2::3]).sum(axis=1)).ravel()
        meta = {'sklearn': sklearn.__version__, 'fit_documents_unique': len(fit),
                'vocabulary': len(vectorizer.vocabulary_), 'fit_split': 'dev', 'char_ngrams': [3, 5]}
    else:
        import torch
        from huggingface_hub import snapshot_download
        from sentence_transformers import SentenceTransformer
        torch.set_num_threads(args.threads)
        local = snapshot_download('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
                                  cache_dir=str(args.cache), local_files_only=True)
        require(Path(local).name==manifest['embedding_revision'],'Embedding revision changed')
        model = SentenceTransformer(local, device='cpu', local_files_only=True, trust_remote_code=False)
        vectors = encode_documents(texts, model)
        positive = (vectors[0::3] * vectors[1::3]).sum(axis=1)
        negative = (vectors[0::3] * vectors[2::3]).sum(axis=1)
        meta = {'model_revision': Path(local).name, 'max_seq_length': model.max_seq_length,
                'aggregation': 'token-weighted mean of normalized chunk vectors, renormalized', 'offline': True}
    elapsed = time.perf_counter() - begun
    for row, p, n in zip(rows, positive, negative):
        append(target, {'query_id': row['query_id'], 'method': args.method, 'split': args.split,
                        'positive': {'status': 'success', 'score': float(p)},
                        'negative': {'status': 'success', 'score': float(n)}})
    write_new(args.run / (args.method + '-' + args.split + '-metadata.json'),
              {'queries': len(rows), 'total_seconds_including_preparation': elapsed, **meta})
    print('%s %s: %s queries, %.2fs' % (args.method, args.split, len(rows), elapsed), flush=True)


def system(args):
    manifest = verify(args)
    import torch
    torch.set_num_threads(args.threads)
    from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
    from app.services.semantic.sections import JD_PROTOTYPES, CV_PROTOTYPES
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.document_parser import DocumentParserService
    from app.domain.document import ParsedDocument
    from app.domain.scoring import ScoringConfig
    from app.services.jd_extractor import JDExtractor
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.services.processing.engine_pipeline import resolve_runtime_scores, scoring_diagnostics
    from app.services.jobs.review_validation import validate_positive_scoring_scope
    begun = time.perf_counter()
    taxonomy = asyncio.run(taxonomy_from(args.taxonomy))
    provider = SentenceTransformerProvider(cache_dir=str(args.cache), offline=True)
    skill_labels = [label for c in sorted(taxonomy.by_id.values(), key=lambda c: c['concept_id'])
                    if c['entity_type'] in ('TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY')
                    for label in dict.fromkeys([c['canonical'], *c.get('aliases', [])])]
    provider.rank_many(['warmup'], skill_labels, cache_key=(taxonomy.version, 'skill-normalization-v2'))
    for kind, prototypes in [('JD', JD_PROTOTYPES), ('CV', CV_PROTOTYPES)]:
        provider.rank_many(['warmup'], [p for group in prototypes.values() for p in group], cache_key=('sections-v1', kind))
    require(provider.model_revision==manifest['embedding_revision'],'Embedding revision changed')
    if provider.unavailable:
        raise RuntimeError('Semantic model unavailable; do not silently run a different condition')
    language = json.loads((ROOT / 'data/reference/language_conversion_v1.json').read_text(encoding='utf-8'))
    jd_extractor, cv_extractor = JDExtractor(taxonomy, semantic=provider), CVExtractor(taxonomy, semantic=provider)
    matcher, scorer, parser = MatchingEngine(taxonomy, semantic=provider, language_table=language), ScoringEngine(), DocumentParserService()
    config = ScoringConfig.model_validate(manifest['scoring_config'])
    target = args.run / ('system-' + args.split + '.jsonl')
    completed = set()
    if target.exists():
        for line in target.read_text(encoding='utf-8').splitlines():
            value = json.loads(line)
            if value['query_id'] in completed:
                raise ValueError('Duplicate checkpoint ID')
            completed.add(value['query_id'])
    rows = load_split(args.split, args.limit)
    wanted = {row['query_id'] for row in rows}
    if not completed <= wanted:
        raise ValueError('Checkpoint includes IDs outside selected split/sample')
    print('SYSTEM_READY revision=%s prepare=%.2fs resume=%s/%s' %
          (provider.model_revision, time.perf_counter() - begun, len(completed), len(rows)), flush=True)
    for index, row in enumerate(rows, 1):
        if row['query_id'] in completed:
            continue
        query_start = time.perf_counter()
        record = {'query_id': row['query_id'], 'split': args.split, 'method': 'system_auto_semantic',
                  'model_revision': provider.model_revision, 'jd_human_review': 'NOT_PERFORMED'}
        try:
            stage = time.perf_counter()
            document = parser.parse_text(row['jd']).document
            jd = jd_extractor.extract(document, document_id='job-' + sha(row['jd'].encode())[:16])
            record['jd_extraction_seconds'] = time.perf_counter() - stage
            record['jd_counts'] = {'mentions': len(jd.mentions), 'atoms': len(jd.requirement_atoms), 'clauses': len(jd.requirement_clauses)}
            record['mandatory_review_items'] = [{'code': r.message.split(':')[0], 'resolved': r.resolved}
                                                for r in jd.review_items if r.mandatory]
            try:
                validate_positive_scoring_scope(jd, config)
                record['scoring_scope_validation'] = 'PASS'
            except Exception as exc:
                record['scoring_scope_validation'] = getattr(exc, 'code', type(exc).__name__)
            for source_key in ('positive', 'negative'):
                stage = time.perf_counter()
                try:
                    text = row[source_key]
                    cv = cv_extractor.extract(integrity.text_document(text),
                                              document_id='candidate-' + sha(text.encode())[:16])
                    matched = matcher.match(jd, cv, reference_date=date.fromisoformat(manifest['reference_date']), scoring_config=config)
                    scored = resolve_runtime_scores(scorer.score(matched, config, config_version='offline-defaults-v1', jd_metadata=jd))
                    issues = scoring_diagnostics(scored)
                    value = float(scored.final_score) if scored.final_score is not None else None
                    if value is not None and not math.isfinite(value):
                        raise ValueError('Nonfinite score')
                    record[source_key] = {'status': 'success' if value is not None else 'incomplete', 'score': value,
                        'diagnostics': issues, 'cv_mentions': len(cv.mentions), 'employments': len(cv.employments),
                        'seconds': time.perf_counter() - stage,
                        'category_scores': [{'category': c.category.value, 'score': str(c.score) if c.score is not None else None,
                                             'active': c.active} for c in scored.category_scores]}
                except Exception as exc:
                    record[source_key] = {'status': 'error', 'score': None, 'error': getattr(exc, 'code', type(exc).__name__),
                                          'seconds': time.perf_counter() - stage}
        except Exception as exc:
            for key in ('positive', 'negative'):
                record[key] = {'status': 'error', 'score': None, 'error': 'JD_' + getattr(exc, 'code', type(exc).__name__)}
        record['query_seconds'] = time.perf_counter() - query_start
        record['semantic_unavailable'] = provider.unavailable
        append(target, record)
        if index % 10 == 0 or index == len(rows):
            print('%s %s/%s elapsed=%.1fs last=%.2fs' % (args.split, index, len(rows), time.perf_counter() - begun, record['query_seconds']), flush=True)
        if provider.unavailable:
            raise RuntimeError('Semantic provider failed; checkpoint retained; inspect before resuming')
    print('SYSTEM_COMPLETE ' + args.split, flush=True)


def measure(records):
    valid = [row for row in records if all(row[k]['status'] == 'success' and row[k]['score'] is not None for k in ('positive', 'negative'))]
    wins = losses = ties = 0
    for row in valid:
        delta = row['positive']['score'] - row['negative']['score']
        wins += delta > 1e-9
        losses += delta < -1e-9
        ties += abs(delta) <= 1e-9
    values = [1.0] * wins + [.5] * ties + [0.0] * losses
    interval = None
    if values:
        import numpy as np
        rng = np.random.default_rng(20261015)
        boot = [float(np.mean(rng.choice(values, size=len(values), replace=True))) for _ in range(2000)]
        interval = np.quantile(boot, [.025, .975]).tolist()
    return {'queries': len(records), 'complete_queries': len(valid), 'wins': wins, 'ties': ties, 'losses': losses,
            'pairwise_accuracy_tie_half': (wins + .5 * ties) / len(valid) if valid else None,
            'bootstrap_95_ci_complete_queries': interval,
            'strict_win_rate_complete': wins / len(valid) if valid else None,
            'complete_query_rate': len(valid) / len(records) if records else None,
            'conservative_all_queries_failure_zero': (wins + .5 * ties) / len(records) if records else None,
            'successful_documents': sum(row[k]['status'] == 'success' for row in records for k in ('positive', 'negative')),
            'total_documents': 2 * len(records)}


def report(args):
    manifest = verify(args)
    conditions = {}
    for method in ('tfidf', 'minilm', 'system'):
        path = args.run / (method + '-' + args.split + '.jsonl')
        if not path.exists():
            continue
        rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        if len({r['query_id'] for r in rows}) != len(rows):
            raise ValueError('Duplicate query predictions')
        expected = {r['query_id'] for r in load_split(args.split, args.limit)}
        if {r['query_id'] for r in rows} != expected:
            raise ValueError('Incomplete/mixed prediction file: ' + method)
        conditions[method] = rows
    common_ids = set.intersection(*[{r['query_id'] for r in rows if all(r[k]['status'] == 'success' for k in ('positive', 'negative'))}
                                    for rows in conditions.values()]) if conditions else set()
    metrics = {'split': args.split, 'manifest_sha256': file_hash(args.run / 'manifest.json'),
               'metrics': {method: measure([r for r in rows if r['query_id'] in common_ids]) for method, rows in conditions.items()},
               'coverage_conditional_metrics': {method: measure(rows) for method, rows in conditions.items()},
               'headline_query_ids': sorted(common_ids),
               'common_complete_query_count': len(common_ids),
               'same_complete_subset': {method: measure([r for r in rows if r['query_id'] in common_ids]) for method, rows in conditions.items()},
               'warning': 'System is offline automatic unreviewed text engine. Not deployed application or human-validated recruitment accuracy.'}
    if 'system' in conditions:
        rows = conditions['system']
        codes = Counter(code for row in rows for k in ('positive', 'negative') for code in row[k].get('diagnostics', []))
        errors = Counter(row[k].get('error', row[k]['status']) for row in rows for k in ('positive', 'negative') if row[k]['status'] != 'success')
        scope = Counter(row.get('scoring_scope_validation', 'JD_ERROR') for row in rows)
        metrics['system_diagnostics'] = dict(codes.most_common())
        metrics['system_errors'] = dict(errors.most_common())
        metrics['scoring_scope_validation'] = dict(scope)
        eligible = [row for row in rows if row.get('scoring_scope_validation') == 'PASS']
        metrics['system_scope_valid_only'] = measure(eligible)
        timings = [r['query_seconds'] for r in rows]
        import numpy as np
        metrics['system_query_seconds'] = {'median': statistics.median(timings), 'p95': float(np.quantile(timings, .95)), 'total': sum(timings)}
    write_new(args.run / ('metrics-' + args.split + '.json'), metrics)
    target = args.run / ('scores-' + args.split + '.csv')
    with target.open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['query_id', 'method', 'matched_status', 'matched_score', 'unmatched_status', 'unmatched_score', 'scope_validation'])
        for method, rows in conditions.items():
            for row in rows:
                writer.writerow([row['query_id'], method, row['positive']['status'], row['positive']['score'],
                                 row['negative']['status'], row['negative']['score'], row.get('scoring_scope_validation', '')])
    print(json.dumps(metrics, ensure_ascii=False, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'baseline', 'system', 'report'])
    parser.add_argument('--run', type=Path, default=DEFAULT_RUN)
    parser.add_argument('--taxonomy', type=Path, default=ROOT / 'data/taxonomy_runtime/taxonomy_v3.9.0.json')
    parser.add_argument('--cache', type=Path, default=ROOT / '.semantic-cache')
    parser.add_argument('--split', choices=['dev', 'test'], default='dev')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--method', choices=['tfidf', 'minilm'], default='tfidf')
    parser.add_argument('--threads', type=int, default=4)
    args = parser.parse_args()
    args.run.mkdir(parents=True, exist_ok=True)
    {'prepare': prepare, 'baseline': baseline, 'system': system, 'report': report}[args.command](args)


if __name__ == '__main__':
    main()
