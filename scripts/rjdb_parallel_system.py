"""Partition only execution, reusing the frozen offline engine unchanged.

Each worker writes a separate checkpoint. Merge verifies disjoint identities.
No label/content changes, no database, no concurrent writers to one file.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path

from scripts import rjdb_experiment as experiment


def partition(rows, completed, workers):
    groups = [[] for _ in range(workers)]
    for row in rows:
        if row['query_id'] not in completed:
            groups[row['source_row'] % workers].append(row['query_id'])
    return groups


def worker(payload):
    run, taxonomy, cache, split, ids, threads = payload
    allowed = set(ids)
    original = experiment.load_split
    def selected(requested, limit=0):
        return [row for row in original(requested, limit) if row['query_id'] in allowed]
    experiment.load_split = selected
    args = argparse.Namespace(run=Path(run), taxonomy=Path(taxonomy), cache=Path(cache),
                              split=split, limit=0, threads=threads)
    experiment.system(args)
    return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=experiment.DEFAULT_RUN)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--threads-per-worker', type=int, default=1)
    parser.add_argument('--split', choices=['dev', 'test'], default='test')
    args = parser.parse_args()
    if args.workers < 1 or args.threads_per_worker < 1:
        raise ValueError('Positive worker/thread counts required')
    manifest_path = args.run / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    taxonomy = experiment.ROOT / manifest['taxonomy']
    cache = experiment.ROOT / '.semantic-cache'
    experiment.verify(argparse.Namespace(run=args.run, taxonomy=taxonomy))
    target = args.run / ('system-' + args.split + '.jsonl')
    existing = [json.loads(line) for line in target.read_text(encoding='utf-8').splitlines()] if target.exists() else []
    completed = {row['query_id'] for row in existing}
    if len(completed) != len(existing):
        raise ValueError('Duplicate existing checkpoint')
    source = experiment.load_split(args.split)
    expected = {row['query_id'] for row in source}
    if not completed <= expected:
        raise ValueError('Existing checkpoint outside split')
    execution_path = args.run / 'parallel-execution.json'
    if execution_path.exists():
        execution = json.loads(execution_path.read_text(encoding='utf-8'))
        if execution['wrapper_sha256'] != experiment.file_hash(__file__) or execution['workers'] != args.workers:
            raise ValueError('Parallel plan differs; preserve old run')
        groups = execution['partitions']
    else:
        groups = partition(source, completed, args.workers)
        execution = {'wrapper_sha256': experiment.file_hash(__file__), 'base_manifest_sha256': experiment.file_hash(manifest_path),
                     'workers': args.workers, 'threads_per_worker': args.threads_per_worker,
                     'initial_complete_queries': len(completed), 'partitions': groups,
                     'note': 'Execution scheduling only; algorithm/data/config unchanged; timing not comparable to controlled sequential run'}
        experiment.write_new(execution_path, execution)
    payloads = []
    for i, group in enumerate(groups):
        if not group:
            continue
        folder = args.run / ('worker-' + str(i))
        folder.mkdir(exist_ok=True)
        copy = folder / 'manifest.json'
        if not copy.exists():
            copy.write_bytes(manifest_path.read_bytes())
        elif copy.read_bytes() != manifest_path.read_bytes():
            raise ValueError('Worker manifest differs')
        payloads.append((str(folder), str(taxonomy), str(cache), args.split, group, args.threads_per_worker))
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
        for finished in concurrent.futures.as_completed([pool.submit(worker, p) for p in payloads]):
            print('WORKER_FINISHED ' + finished.result(), flush=True)
    merged = {row['query_id']: row for row in existing}
    for payload in payloads:
        rows = [json.loads(line) for line in (Path(payload[0]) / ('system-' + args.split + '.jsonl')).read_text(encoding='utf-8').splitlines()]
        if {row['query_id'] for row in rows} != set(payload[4]):
            raise ValueError('Incomplete worker checkpoint')
        for row in rows:
            if row['query_id'] in merged:
                if merged[row['query_id']] != row:
                    raise ValueError('Conflicting duplicate result')
                continue
            merged[row['query_id']] = row
    if set(merged) != expected:
        raise ValueError('Merged results do not cover full split')
    for key in sorted(set(merged) - completed):
        experiment.append(target, merged[key])
    print('MERGED_COMPLETE ' + str(len(merged)), flush=True)


if __name__ == '__main__':
    main()
