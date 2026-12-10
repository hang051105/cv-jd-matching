"""Offline thesis tools. No production writes, invented labels, or test tuning."""
import argparse
import hashlib
import json
import math
import platform
import statistics
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / 'artifacts/evaluation-data-20261010/day1-2'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)


def now():
    return datetime.now(timezone.utc).isoformat()


def index(rows, field):
    result = {row[field]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError('Duplicate identity: ' + field)
    return result


def dataset(path):
    data = read(path)
    jobs, cvs = index(data['jobs'], 'id'), index(data['cvs'], 'id')
    pairs = index(data['pairs'], 'pair_id')
    seen = set()
    for pair in pairs.values():
        key = (pair['jd_id'], pair['cv_id'])
        if key in seen or key[0] not in jobs or key[1] not in cvs:
            raise ValueError('Duplicate or invalid pair')
        seen.add(key)
        if pair['split'] not in ('calibration', 'test'):
            raise ValueError('Unsupported split')
    for jd in jobs:
        if len({p['split'] for p in pairs.values() if p['jd_id'] == jd}) != 1:
            raise ValueError('A JD crosses splits')
    return data, jobs, cvs, pairs


def labels(path, data, pairs):
    value = read(path)
    if value['dataset_version'] != data['version'] or not value.get('annotator_id', '').strip():
        raise ValueError('Dataset version or annotator missing')
    rows = index(value['annotations'], 'pair_id')
    if set(rows) != set(pairs):
        raise ValueError('Labels must cover exactly all dataset pairs')
    for key, row in rows.items():
        if any(row.get(f) != pairs[key][f] for f in ('jd_id', 'cv_id', 'split')):
            raise ValueError('Label identity mismatch: ' + key)
        if type(row.get('label')) is not int or row['label'] not in (0, 1, 2):
            raise ValueError('Missing/invalid human label: ' + key)
        # Ranking UI exports 'labelled'; extraction UI uses 'complete'.
        if row.get('review_status') not in ('labelled', 'complete'):
            raise ValueError('Pending human review: ' + key)
        if row.get('confidence') not in ('low', 'medium', 'high'):
            raise ValueError('Missing/invalid human confidence: ' + key)
        for field in ('technical_evidence', 'experience_evidence', 'education_evidence', 'reason'):
            if not str(row.get(field, '')).strip():
                raise ValueError('Missing evidence/reason: ' + key + '/' + field)
    return rows


def locked(args):
    data, jobs, cvs, pairs = dataset(args.dataset)
    lock = read(args.lock)
    if lock['dataset_sha256'] != digest(args.dataset) or lock['labels_sha256'] != digest(args.labels):
        raise ValueError('Dataset/labels changed after lock; preserve old results and create a new protocol version')
    rows = labels(args.labels, data, pairs)
    return data, jobs, cvs, pairs, rows


def ndcg(relevances, all_relevances, k):
    def dcg(values):
        return sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(values[:k]))
    ideal = dcg(sorted(all_relevances, reverse=True))
    return dcg(relevances) / ideal if ideal else None


def query_metrics(ordered, gold):
    rel = [gold[p['pair_id']]['label'] for p in ordered]
    all_rel = [gold[key]['label'] for key in gold]
    return {'ndcg_at_5': ndcg(rel, all_rel, 5), 'ndcg_at_10': ndcg(rel, all_rel, 10),
            'precision_at_5': sum(r == 2 for r in rel[:5]) / min(5, len(rel)),
            'relevant_label2': sum(r == 2 for r in all_rel)}


def summarize(rows):
    result = {'queries': len(rows)}
    for metric in ('ndcg_at_5', 'ndcg_at_10', 'precision_at_5'):
        values = [row[metric] for row in rows if row[metric] is not None]
        result[metric] = {'mean': statistics.mean(values) if values else None,
                          'sample_sd': statistics.stdev(values) if len(values) > 1 else None,
                          'defined_queries': len(values)}
    return result


def evaluate(args):
    data, _, _, pairs, gold = locked(args)
    prediction = read(args.predictions)
    if prediction.get('dataset_version') != data['version']:
        raise ValueError('Prediction dataset version mismatch')
    if prediction.get('dataset_sha256') and prediction['dataset_sha256'] != digest(args.dataset):
        raise ValueError('Prediction dataset hash mismatch')
    expected = {key: p for key, p in pairs.items() if p['split'] == args.split}
    # Other splits may be present; unknown IDs, duplicates and metadata conflicts are always errors.
    all_rows = index(prediction['predictions'], 'pair_id')
    for key, row in all_rows.items():
        if key not in pairs or any(row.get(f) != pairs[key][f] for f in ('jd_id', 'cv_id', 'split')):
            raise ValueError('Prediction identity mismatch: ' + key)
        score = row.get('score')
        if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score)):
            raise ValueError('Nonfinite/invalid score: ' + key)
        if row.get('status') == 'success' and score is None:
            raise ValueError('Successful prediction has no score: ' + key)
    missing = set(expected) - set(all_rows)
    if missing:
        raise ValueError('Missing prediction rows (record explicit errors instead): ' + ','.join(sorted(missing)))
    groups = defaultdict(list)
    for key, pair in expected.items():
        groups[pair['jd_id']].append(all_rows[key])
    complete, penalized, errors = [], [], []
    successes = 0
    for jd, members in sorted(groups.items()):
        valid = [p for p in members if p.get('status') == 'success' and p.get('score') is not None]
        successes += len(valid)
        bad = [p for p in members if p not in valid]
        errors.extend({'pair_id': p['pair_id'], 'status': p.get('status'), 'error': p.get('error')} for p in bad)
        ordered = sorted(valid, key=lambda p: (-p['score'], p['cv_id'])) + sorted(bad, key=lambda p: p['cv_id'])
        local_gold = {p['pair_id']: gold[p['pair_id']] for p in members}
        row = {'jd_id': jd, 'candidate_count': len(members), 'successful': len(valid),
               **query_metrics(ordered, local_gold)}
        penalized.append(row)
        if not bad:
            complete.append(row)
    write(args.output, {'created_at': now(), 'split': args.split,
        'dataset_sha256': digest(args.dataset), 'labels_sha256': digest(args.labels),
        'predictions_sha256': digest(args.predictions), 'method': prediction.get('method', 'external_system'),
        'successful_pairs': successes, 'total_pairs': len(expected), 'success_rate': successes / len(expected),
        'complete_queries': summarize(complete), 'failed_candidates_last': summarize(penalized),
        'per_query_complete': complete, 'per_query_failed_last': penalized, 'errors': errors,
        'policy': 'Gain=2^label-1; label2 relevant for P@5; ties cv_id; IDCG=0 undefined; no imputed score for errors',
        'limitations': ['Small synthetic shared-CV pool; not population accuracy.',
                        'cv_id tie ordering is serialization, not a business ranking criterion.']})


def baseline(args):
    data, jobs, cvs, pairs, _ = locked(args)
    selected = [p for p in pairs.values() if p['split'] == args.split]
    if args.method == 'tfidf':
        from sklearn.feature_extraction.text import TfidfVectorizer
        import sklearn
        import unicodedata
        normalize = lambda text: ' '.join(unicodedata.normalize('NFKC', text).casefold().split())
        fit_pairs = [p for p in pairs.values() if p['split'] == 'calibration']
        fit_jd = sorted({p['jd_id'] for p in fit_pairs})
        fit_cv = sorted({p['cv_id'] for p in fit_pairs})
        # These CVs also occur in test: explicit shared-candidate/transductive limitation.
        fit_texts = [jobs[i]['text'] for i in fit_jd] + [cvs[i]['text'] for i in fit_cv]
        vectorizer = TfidfVectorizer(preprocessor=normalize, lowercase=False,
                                   analyzer='char_wb', ngram_range=(3, 5), sublinear_tf=True, norm='l2')
        vectorizer.fit(fit_texts)
        jids = sorted({p['jd_id'] for p in selected})
        cids = sorted({p['cv_id'] for p in selected})
        jv = vectorizer.transform([jobs[i]['text'] for i in jids])
        cv = vectorizer.transform([cvs[i]['text'] for i in cids])
        values = (jv @ cv.T).toarray()
        meta = {'library': sklearn.__version__, 'analyzer': 'char_wb', 'ngrams': [3, 5],
                'fit_jd_ids': fit_jd, 'fit_cv_ids': fit_cv,
                'scope': 'Source text; IDF fitted on calibration documents; CVs shared across splits'}
    else:
        import numpy as np
        from sentence_transformers import SentenceTransformer
        from huggingface_hub import snapshot_download
        model_id = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
        local = snapshot_download(model_id, cache_dir=args.cache, local_files_only=True)
        model = SentenceTransformer(local, device='cpu', local_files_only=True, trust_remote_code=False)
        def embed(text):
            tokens = model.tokenizer.encode(text, add_special_tokens=False)
            width = model.max_seq_length - model.tokenizer.num_special_tokens_to_add(pair=False)
            chunks = [model.tokenizer.decode(tokens[i:i + width], skip_special_tokens=True)
                      for i in range(0, len(tokens), width)]
            if not chunks:
                raise ValueError('Empty document')
            vectors = model.encode(chunks, normalize_embeddings=True, show_progress_bar=False)
            mean = np.average(vectors, axis=0, weights=[len(tokens[i:i + width]) for i in range(0, len(tokens), width)])
            norm = np.linalg.norm(mean)
            if not norm:
                raise ValueError('Zero document embedding')
            return mean / norm
        jids = sorted({p['jd_id'] for p in selected})
        cids = sorted({p['cv_id'] for p in selected})
        values = np.asarray([embed(jobs[i]['text']) for i in jids]) @ np.asarray([embed(cvs[i]['text']) for i in cids]).T
        meta = {'model': model_id, 'revision': Path(local).name, 'max_seq_length': model.max_seq_length,
                'aggregation': 'Token-length weighted mean of nonoverlapping normalized chunk vectors; renormalize',
                'scope': 'Source text, offline CPU; no fine-tuning'}
    rows = [{**p, 'score': float(values[jids.index(p['jd_id']), cids.index(p['cv_id'])]),
             'status': 'success', 'error': None, 'latency_ms': None} for p in selected]
    write(args.output, {'created_at': now(), 'dataset_version': data['version'], 'method': args.method,
                       'dataset_sha256': digest(args.dataset), 'labels_sha256': digest(args.labels),
                       'metadata': meta, 'predictions': rows})


def snapshot(args):
    data, jobs, cvs, pairs = dataset(args.dataset)
    files = []
    for folder in ('app', 'frontend/src', 'data_pipeline', 'scripts'):
        files.extend(p for p in (ROOT / folder).rglob('*') if p.suffix in ('.py', '.ts', '.tsx', '.css') and '__pycache__' not in p.parts)
    files.extend(ROOT / p for p in ('requirements.txt', 'requirements-data.txt', 'frontend/package.json', 'compose.yml', 'Dockerfile'))
    hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(files)}
    hashes['dataset'] = digest(args.dataset)
    for name in ('3.3.0', '3.9.0'):
        p = ROOT / f'data/taxonomy_runtime/taxonomy_v{name}.json'
        hashes[p.relative_to(ROOT).as_posix()] = digest(p)
    for name in ('RUBRIC.md', 'PROTOCOL.md', 'dataset-manifest.json'):
        path = PACK / name
        hashes[path.relative_to(ROOT).as_posix()] = digest(path)
    from app.domain.scoring import ScoringConfig
    from app.services.jd_extractor.structure import EXTRACTOR_VERSION as jd
    from app.services.cv_extractor.structure import EXTRACTOR_VERSION as cv
    from app.services.matching.models import MATCHER_VERSION
    from app.services.scoring.models import SCORER_VERSION
    git = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True)
    try:
        docker = subprocess.run(['docker', 'version', '--format', '{{.Server.Version}}'],
                                capture_output=True, text=True, timeout=10)
        docker_version = docker.stdout.strip() if docker.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        docker_version = None
    write(args.output, {'created_at': now(), 'status': 'SOURCE_SNAPSHOT_NOT_FINAL_RUNTIME_FREEZE',
        'git_commit': git.stdout.strip() if git.returncode == 0 else None,
        'git_note': 'No git repository; content hashes provide source identity' if git.returncode else None,
        'runtime': {'status': 'UNVERIFIED', 'docker_server_version': docker_version,
                    'required_checks': ['Mongo PUBLISHED default taxonomy', 'active job scoring config',
                                        'running container source identity', 'pinned reference date']},
        'versions': {'jd': jd, 'cv': cv, 'matcher': MATCHER_VERSION, 'scorer': SCORER_VERSION},
        'defaults_not_active_runtime_config': ScoringConfig().model_dump(mode='json'),
        'environment': {'python': platform.python_version(), 'platform': platform.platform()},
        'dataset': {'version': data['version'], 'as_of': data['as_of'], 'jobs': len(jobs), 'cvs': len(cvs), 'pairs': len(pairs)},
        'hashes': hashes, 'source_fingerprint': hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['snapshot', 'lock-labels', 'baseline', 'evaluate'])
    parser.add_argument('--dataset', default=str(PACK / 'dataset.json'))
    parser.add_argument('--labels')
    parser.add_argument('--lock')
    parser.add_argument('--predictions')
    parser.add_argument('--split', choices=['calibration', 'test'], default='calibration')
    parser.add_argument('--method', choices=['tfidf', 'minilm'], default='tfidf')
    parser.add_argument('--cache', default=str(ROOT / '.semantic-cache'))
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if args.command == 'snapshot':
        snapshot(args)
    elif args.command == 'lock-labels':
        if not args.labels:
            parser.error('--labels is required')
        data, _, _, pairs = dataset(args.dataset)
        reviewed = labels(args.labels, data, pairs)
        write(args.output, {'created_at': now(), 'dataset_sha256': digest(args.dataset),
                           'labels_sha256': digest(args.labels), 'pairs': len(reviewed),
                           'note': 'Structural validation only; does not certify annotator independence or label correctness'})
    else:
        if not args.labels or not args.lock:
            parser.error('--labels and --lock are required; pending labels cannot generate benchmark predictions')
        if args.command == 'evaluate' and not args.predictions:
            parser.error('--predictions is required')
        (baseline if args.command == 'baseline' else evaluate)(args)
    print('Saved: ' + args.output)


if __name__ == '__main__':
    main()
