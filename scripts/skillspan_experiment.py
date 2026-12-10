"""Frozen SkillSpan sentence extraction; class-agnostic Skill/Knowledge union.

Gold labels never enter extraction. This is not the original typed NER task.
"""
import argparse
import asyncio
from collections import Counter
import json
import time
from pathlib import Path
from scripts.rjdb_experiment import ROOT, fingerprint, file_hash, write_new, append

SOURCE = ROOT / 'artifacts/dataset-research-20261015/skillspan'
PREFIX = 'Requirements\n'
TYPES = {'TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY'}


def reconstruct(tokens):
    offsets, position = [], 0
    for token in tokens:
        if not isinstance(token, str) or not token:
            raise ValueError('Invalid token')
        offsets.append((position, position + len(token)))
        position += len(token) + 1
    return ' '.join(tokens), offsets


def bio_spans(tags, offsets):
    if len(tags) != len(offsets):
        raise ValueError('BIO/token length mismatch')
    result, start = set(), None
    for i, tag in enumerate([*tags, 'O']):
        if tag not in ('B', 'I', 'O'):
            raise ValueError('Unexpected BIO label')
        if tag == 'I' and start is None:
            start = i  # Explicit IOB-compatible handling; raw source is unchanged.
        if tag in ('B', 'O') and start is not None:
            result.add((offsets[start][0], offsets[i-1][1]))
            start = None
        if tag == 'B':
            start = i
    return result


def gold_spans(row, offsets):
    return bio_spans(row['tags_skill'], offsets) | bio_spans(row['tags_knowledge'], offsets)


def counts(predicted, gold):
    predicted, gold = set(map(tuple, predicted)), set(map(tuple, gold))
    return {'tp': len(predicted & gold), 'fp': len(predicted - gold), 'fn': len(gold - predicted)}


def metrics(values):
    tp, fp, fn = (values[k] for k in ('tp', 'fp', 'fn'))
    return {**dict(values), 'precision': tp/(tp+fp) if tp+fp else 0.,
            'recall': tp/(tp+fn) if tp+fn else 0.,
            'f1': 2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0.}


def load(split):
    return [json.loads(s) for s in (SOURCE / (split + '.json')).read_text(encoding='utf-8').splitlines() if s.strip()]


def prepare(args):
    from app.services.taxonomy_normalization import NORMALIZATION_VERSION
    from app.services.jd_extractor.structure import EXTRACTOR_VERSION
    from app.services.taxonomy_acronyms import ACRONYM_POLICY_VERSION
    files = {split: file_hash(SOURCE / (split+'.json')) for split in ('train','dev','test')}
    orphan_rows = {}
    for split in ('dev','test'):
        orphan_rows[split] = []
        for index, row in enumerate(load(split)):
            _, offsets = reconstruct(row['tokens'])
            gold_spans(row, offsets)
            if any(t == 'I' and (i == 0 or tags[i-1] == 'O')
                   for tags in (row['tags_skill'],row['tags_knowledge']) for i,t in enumerate(tags)):
                orphan_rows[split].append(index)
    write_new(args.run / 'manifest.json', {'protocol':'SKILLSPAN_UNTYPED_UNION_V1',
        'revision':'2ccf3de5b5af7a5409b8dd814fb1315dd6e0ae1b', 'source_hashes':files,
        'code_fingerprint':fingerprint()[0], 'runner_sha256':file_hash(__file__),
        'taxonomy_sha256':file_hash(args.taxonomy), 'taxonomy':str(args.taxonomy),
        'versions':{'jd':EXTRACTOR_VERSION,'normalization':NORMALIZATION_VERSION,'acronyms':ACRONYM_POLICY_VERSION},
        'text_reconstruction':'join tokens with single ASCII spaces; gold offsets from token mapping',
        'prefix':PREFIX, 'prediction_entity_types':sorted(TYPES), 'gold':'deduplicated union of Skill and Knowledge spans',
        'orphan_I_policy':'An I after O or at sentence start begins a span; raw tags unchanged',
        'orphan_I_rows':orphan_rows,
        'primary_metric':'micro exact character span P/R/F1; type ignored',
        'secondary_metric':'micro token coverage P/R/F1; any character overlap marks token',
        'conditions':['lexical', 'semantic'], 'tuning':'none; no train/dev labels used to change extractor',
        'limitations':['Sentence input with explicit Requirements context; not PDF or full-document extraction.',
            'Not directly comparable to original typed SkillSpan NER scores.',
            'Overlapping/nested gold spans retained; identical spans across types counted once.',
            'Source tokenized text differs from original document typography.']})
    print('SKILLSPAN_PREPARED', flush=True)


def verify(args):
    m = json.loads((args.run/'manifest.json').read_text(encoding='utf-8'))
    if m['code_fingerprint'] != fingerprint()[0] or m['runner_sha256'] != file_hash(__file__) or m['taxonomy_sha256'] != file_hash(args.taxonomy):
        raise ValueError('Frozen code/taxonomy changed; use new run')
    for split, expected in m['source_hashes'].items():
        if file_hash(SOURCE/(split+'.json')) != expected:
            raise ValueError('Dataset changed')
    return m


def run(args):
    manifest = verify(args)
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.jd_extractor import JDExtractor
    from app.domain.document import ParsedDocument
    taxonomy = asyncio.run(taxonomy_from(args.taxonomy))
    provider = None
    if args.method == 'semantic':
        import torch
        torch.set_num_threads(1)
        from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
        from app.services.semantic.sections import JD_PROTOTYPES
        provider = SentenceTransformerProvider(cache_dir=str(ROOT/'.semantic-cache'), offline=True)
        labels = [v for c in sorted(taxonomy.by_id.values(), key=lambda c:c['concept_id'])
                  if c['entity_type'] in TYPES for v in dict.fromkeys([c['canonical'], *c.get('aliases',[])])]
        provider.rank_many(['warmup'], labels, cache_key=(taxonomy.version,'skill-normalization-v2'))
        provider.rank_many(['warmup'], [v for group in JD_PROTOTYPES.values() for v in group], cache_key=('sections-v1','JD'))
        if provider.unavailable:
            raise RuntimeError('Semantic provider unavailable')
    extractor = JDExtractor(taxonomy, semantic=provider)
    for split in ('dev','test'):
        target = args.run / (args.method+'-'+split+'.jsonl')
        previous = [json.loads(s) for s in target.read_text(encoding='utf-8').splitlines()] if target.exists() else []
        completed = {r['row'] for r in previous}
        if len(completed) != len(previous):
            raise ValueError('Duplicate checkpoint row')
        rows = load(split)
        if not completed <= set(range(len(rows))):
            raise ValueError('Checkpoint outside split')
        print(f'SKILLSPAN_READY {args.method} {split} resume={len(completed)}/{len(rows)}', flush=True)
        for index, row in enumerate(rows):
            if index in completed:
                continue
            text, offsets = reconstruct(row['tokens'])
            started = time.perf_counter()
            record = {'row':index,'source_idx':row['idx'],'source':row['source'],'split':split,
                      'text':text, 'offsets':offsets, 'method':args.method}
            try:
                result = extractor.extract(ParsedDocument(canonical_text=PREFIX+text, parsing_method='TEXT'), document_id=f'{split}-{index}')
                predictions, mentions = set(), []
                for mention in result.mentions:
                    if mention.entity_type not in TYPES:
                        continue
                    a,b = mention.evidence.start-len(PREFIX), mention.evidence.end-len(PREFIX)
                    if not 0 <= a < b <= len(text) or text[a:b] != mention.surface:
                        raise ValueError('Prediction span invalid')
                    predictions.add((a,b))
                    mentions.append({'start':a,'end':b,'surface':mention.surface,'type':mention.entity_type.value,
                                     'concept_id':mention.concept_id,'normalization_method':mention.normalization_method.value})
                record.update(status='success', predicted=sorted(predictions), mentions=mentions)
            except Exception as exc:
                record.update(status='error', predicted=[], mentions=[], error=type(exc).__name__, detail=str(exc)[:300])
            # Gold is attached only after extraction has returned, never passed into it.
            record['gold'] = sorted(gold_spans(row, offsets))
            record['seconds'] = time.perf_counter()-started
            append(target, record)
            if provider and provider.unavailable:
                raise RuntimeError('Semantic provider failed; preserve checkpoint')
            if (index+1)%200 == 0 or index+1 == len(rows):
                print(f'SKILLSPAN {args.method} {split} {index+1}/{len(rows)}', flush=True)
        metadata = args.run / (args.method+'-'+split+'-metadata.json')
        if not metadata.exists():
            write_new(metadata, {'model_revision':provider.model_revision if provider else None,
                'semantic_unavailable':provider.unavailable if provider else None, 'threads':1 if provider else None})


def report(args):
    manifest = verify(args)
    results = {}
    examples = []
    for split in ('dev','test'):
        results[split] = {}
        for method in ('lexical','semantic'):
            path = args.run/(method+'-'+split+'.jsonl')
            rows = [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()]
            if len(rows) != len(load(split)) or {r['row'] for r in rows} != set(range(len(load(split)))):
                raise ValueError('Missing/duplicate rows')
            exact, token, sources = Counter(tp=0,fp=0,fn=0), Counter(tp=0,fp=0,fn=0), {}
            strict_rows = Counter(tp=0,fp=0,fn=0)
            for row in rows:
                values = counts(row['predicted'],row['gold'])
                exact.update(values)
                if row['row'] not in manifest['orphan_I_rows'][split]:
                    strict_rows.update(values)
                sources.setdefault(row['source'],Counter(tp=0,fp=0,fn=0)).update(values)
                tokens = lambda spans: {i for i,(a,b) in enumerate(row['offsets']) if any(a<y and x<b for x,y in spans)}
                pred, gold = tokens(row['predicted']), tokens(row['gold'])
                token.update(tp=len(pred&gold),fp=len(pred-gold),fn=len(gold-pred))
                if split=='test' and method=='semantic' and len(examples)<30 and (values['fp'] or values['fn']):
                    examples.append(row)
            results[split][method] = {'sentences':len(rows),'errors':sum(r['status']=='error' for r in rows),
                'exact_span':metrics(exact),'token_coverage':metrics(token),'sources':{k:metrics(v) for k,v in sources.items()},
                'exact_excluding_orphan_I_rows':metrics(strict_rows),
                'total_sentence_seconds':sum(r['seconds'] for r in rows)}
    write_new(args.run/'metrics.json',results)
    write_new(args.run/'error-examples.json',examples)
    print(json.dumps(results,indent=2),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare','run','report'])
    parser.add_argument('--run',type=Path,default=ROOT/'artifacts/skillspan-experiment-20261015')
    parser.add_argument('--taxonomy',type=Path,default=ROOT/'data/taxonomy_runtime/taxonomy_v3.9.0.json')
    parser.add_argument('--method',choices=['lexical','semantic'],default='semantic')
    args = parser.parse_args()
    args.run.mkdir(parents=True,exist_ok=True)
    {'prepare':prepare,'run':run,'report':report}[args.command](args)


if __name__=='__main__':
    main()
