"""Rerun the fixed external sample with auditable automatic JD interpretation."""
import argparse
from collections import Counter
from pathlib import Path
from scripts import rapid_thesis_evaluation as core
from scripts.evaluation_integrity import require
from scripts import evaluation_integrity as integrity

BASE = core.OUT
OUT = core.ROOT / 'artifacts/basic-automatic-ranking-evaluation-20261022'
REUSE = []  # Fresh basic protocol never imports historical matching caches.


def prepare():
    if (OUT / 'manifest.json').exists():
        raise FileExistsError('Preserve frozen run; use a new folder after code changes')
    core.OUT = OUT
    core.prepare()
    m=core.read(OUT/'manifest.json')
    from app.services.jd_extractor.automatic_policy import AUTOMATIC_POLICY_VERSION
    m['automatic_policy']=AUTOMATIC_POLICY_VERSION
    integrity.seal_manifest(m)
    core.save(OUT/'manifest.json',m)



def report():
    manifest = core.freeze()
    rows = core.records('full')
    require(len(rows) == 160, 'Incomplete evaluation')
    results = {}
    for dataset in ('multiview', 'rjdb'):
        subset = [r for r in rows if r['dataset'] == dataset]
        require({r['id'] for r in subset} == set(manifest['selection'][dataset]), 'Sample changed')
        valid = [r for r in subset if core.eligible(r)]
        ids = {r['id'] for r in valid}
        baseline_maps={method:{r['id']:r for r in core.records(method) if r['dataset']==dataset} for method in ('tfidf','minilm')}
        for method,values in baseline_maps.items():
            require(set(values)=={r['id'] for r in subset},'Incomplete baseline query set: '+method)
        integrity.comparable_pools({'full':{r['id']:r for r in subset},**baseline_maps},ids)
        results[dataset] = {
            'selected_queries': len(subset), 'rankable_queries': len(valid),
            'scope_statuses': dict(Counter(r['scope'] for r in subset)),
            'candidate_statuses': dict(Counter(c['status'] for r in subset for c in r['candidates'])),
            'remaining_diagnostics': dict(Counter(d for r in subset for c in r['candidates']
                if c['status'] != 'success' for d in c.get('diagnostics', []))),
            'policy_decisions': dict(Counter(d['action'] for r in subset
                for d in r.get('automatic_policy', {}).get('decisions', []))),
            'original_active_clauses': sum(r.get('automatic_policy', {}).get('original_active_clauses', 0) for r in subset),
            'retained_clauses': sum(r.get('automatic_policy', {}).get('retained_clauses', 0) for r in subset),
            'all_equal_final_score_queries': sum(len({c['score'] for c in r['candidates']}) == 1 for r in valid),
            'all_equal_ranking_keys_queries': sum(len({tuple(c['keys']) for c in r['candidates']}) == 1 for r in valid),
            'reused_matching_candidates': sum(c.get('reused_identical_jd_matching',False) for r in subset for c in r['candidates']),
            'unrankable_queries': [{'id':r['id'],'scope':r['scope'],
                'original_active_clauses':r.get('automatic_policy',{}).get('original_active_clauses')}
                for r in subset if not core.eligible(r)],
            'headline_query_ids': sorted(ids),
            'system': core.summarize([core.ranking_metrics(r['candidates']) for r in valid]),
            'same_subset_baselines': {method: core.summarize([
                core.ranking_metrics(r['candidates']) for r in core.records(method)
                if r['dataset'] == dataset and r['id'] in ids]) for method in ('tfidf', 'minilm')},
        }
        if dataset == 'rjdb':
            outcomes = Counter()
            for row in valid:
                positive = next(c for c in row['candidates'] if c['label'] == 1)
                negative = next(c for c in row['candidates'] if c['label'] == 0)
                a, b = core.keys(positive), core.keys(negative)
                outcomes['win' if a>b else 'loss' if a<b else 'tie'] += 1
            results[dataset]['pairwise_outcomes'] = dict(outcomes)
    core.save(OUT / 'results.json', results)
    print(__import__('json').dumps(results, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('command', choices=['prepare', 'baseline', 'engine', 'report'])
    p.add_argument('--method', choices=['tfidf','minilm'])
    p.add_argument('--worker', type=int, default=0)
    p.add_argument('--workers', type=int, default=1)
    a = p.parse_args()
    core.OUT = OUT
    if a.command == 'prepare':
        prepare()
    elif a.command == 'baseline':
        core.baseline(a.method)
    elif a.command == 'engine':
        core.engine('full', a.worker, a.workers, automatic=True)
    else:
        report()
