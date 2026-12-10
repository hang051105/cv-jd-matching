"""Explicit source/assets snapshot and legacy inventory; never restores working files."""
import gzip
import hashlib
import json
import shutil
import ast
import sys
import re
from importlib import metadata
from pathlib import Path
from .journal import atomic,load,sha,now
from . import SCHEMA
from scripts.evaluation_integrity import source_fingerprint,runtime_context

ROOT=Path(__file__).resolve().parents[2]
REVISION='e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
MODEL='paraphrase-multilingual-MiniLM-L12-v2'
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def packages():
    # Read headers once; repeated email-metadata parsing made guards needlessly
    # expensive for packages with long descriptions. Inventory content is identical.
    result={}
    for dist in metadata.distributions():
        text=dist.read_text('METADATA') or dist.read_text('PKG-INFO') or ''
        name=re.search(r'^Name:\s*([^\r\n]+)',text,re.M);version=re.search(r'^Version:\s*([^\r\n]+)',text,re.M)
        if name and version:result[name[1].strip().casefold()]=version[1].strip()
    return result
def versions(root):
    fields={'jd':('app/services/jd_extractor/structure.py','EXTRACTOR_VERSION'),'cv':('app/services/cv_extractor/structure.py','EXTRACTOR_VERSION'),'normalizer':('app/services/taxonomy_normalization.py','NORMALIZATION_VERSION'),'matcher':('app/services/matching/models.py','MATCHER_VERSION'),'scorer':('app/services/scoring/models.py','SCORER_VERSION')}
    result={}
    for key,(path,name) in fields.items():
        for node in ast.parse((root/path).read_text(encoding='utf8')).body:
            if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in node.targets):result[key]=ast.literal_eval(node.value)
    if len(result)!=len(fields):raise RuntimeError('Version metadata is incomplete')
    return result

def inventory(root=ROOT):
    root=Path(root);current,current_code=source_fingerprint(root);runs=[]
    for path in sorted((root/'artifacts').glob('**/manifest.json')):
        if 'snapshot' in path.parts or not (path.parent/'inputs.jsonl.gz').exists():continue
        try:
            m=load(path);results=path.parent/'results.jsonl';report=path.parent/'report.json';rows=[];malformed=0
            if results.exists():
                for line in results.open(encoding='utf8'):
                    if not line.strip():continue
                    try:rows.append(json.loads(line))
                    except ValueError:malformed+=1
            d=load(report) if report.exists() else {};fp=m.get('source_fingerprint');complete=bool(d.get('complete'))
            if m.get('schema')==SCHEMA:
                state=load(path.parent/'state.json') if (path.parent/'state.json').exists() else {}
                complete=state.get('state')=='COMPLETE'
                runs.append(dict(run=str(path.parent.relative_to(root)),schema=SCHEMA,source_fingerprint=fp,context_hash=m['context_hash'],expected_per_mode=m['records'],modes=m['modes'],state=state.get('state','FROZEN'),declared_complete=complete,result_storage='PER_ATTEMPT_ATOMIC_COMMITS',matches_current=fp==current));continue
            previous=m.get('code_hashes',{})
            application_delta=[p for p in sorted(set(previous)|set(current_code)) if p.startswith('app/') and previous.get(p)!=current_code.get(p)]
            runs.append(dict(run=str(path.parent.relative_to(root)),manifest_sha256=sha(path),source_fingerprint=fp,versions=m.get('versions'),input_sha256=m.get('prepared_input_sha256'),expected=m.get('records'),result_rows=len(rows),unique_ids=len({r.get('id') for r in rows}),malformed_lines=malformed,declared_complete=complete,matches_current=fp==current,changed_application_files=application_delta,report_source_fingerprint=d.get('source_fingerprint'),manifest_report_context_mismatch=bool(d.get('source_fingerprint') and d['source_fingerprint']!=fp),per_record_context_attestation='NOT_AVAILABLE_IN_LEGACY_ROWS',disposition='LEGACY_COMPLETE_DIFFERENT_CONTEXT' if complete and fp!=current else 'LEGACY_COMPLETE' if complete else 'LEGACY_PARTIAL_OR_PREPARED',resume='Do not append using current code; original context must be independently verified',within_run_mixing='NOT_ESTABLISHED_BY_FINGERPRINT_DIFFERENCE'))
        except (OSError,ValueError) as exc:runs.append(dict(run=str(path.parent),inventory_error=str(exc)))
    return dict(time=now(),current_source_fingerprint=current,runs=runs,note='Different revisions are not proof of within-run contamination; historical PASS is not gold.')

def freeze(run,source_run=None,*,root=ROOT,fixture_input=None,modes=('lexical','semantic'),lexical_workers=4,semantic_workers=2,deadlines=None,guard_seconds=30,taxonomy_path=None):
    if not modes or len(modes)!=len(set(modes)) or any(mode not in ('lexical','semantic') for mode in modes):raise ValueError('Invalid collection modes')
    if tuple(modes)==('semantic','lexical'):raise ValueError('Lexical must run before semantic')
    if min(lexical_workers,semantic_workers,guard_seconds)<=0:raise ValueError('Positive resource limits required')
    root=Path(root).resolve();initial_fp=source_fingerprint(root)[0];run=Path(run).resolve();run.mkdir(parents=True,exist_ok=False);snapshot=run/'snapshot';snapshot.mkdir()
    for name in ('app','scripts','data_pipeline'):
        shutil.copytree(root/name,snapshot/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.env','.env.*','.git'))
    for pattern in ('requirements*.txt','pyproject.toml','uv.lock','poetry.lock','Pipfile.lock','data/reference/*.json','data/config/*.json'):
        for path in root.glob(pattern):
            target=snapshot/path.relative_to(root);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    if fixture_input:
        rows=[]
        for n,item in enumerate(load(fixture_input)):
            text=item.get('text','fixture');identifier=item.get('id',f'fixture-{n}');h=hashlib.sha256(text.encode()).hexdigest()
            rows.append(dict(id=identifier,source='fixture',title=identifier,scope='NON_IT_CONTROL',adapter='FIXTURE',input_context='REQUIREMENTS',text=text,text_sha256=h,source_sha256=h,fixture=item))
        with gzip.open(run/'inputs.jsonl.gz','wt',encoding='utf8') as f:
            for row in rows:f.write(json.dumps(row)+'\n')
        historical=None;taxonomy_hash=None;model_files={}
    else:
        source_run=Path(source_run).resolve();historical=load(source_run/'manifest.json')
        if sha(source_run/'inputs.jsonl.gz')!=historical['prepared_input_sha256']:raise RuntimeError('Historical input hash mismatch')
        shutil.copyfile(source_run/'inputs.jsonl.gz',run/'inputs.jsonl.gz')
        rows=[json.loads(line) for line in gzip.open(run/'inputs.jsonl.gz','rt',encoding='utf8')]
        if len(rows)!=historical['records'] or sha(run/'inputs.jsonl.gz')!=historical['prepared_input_sha256']:raise RuntimeError('Historical cohort cardinality or copy mismatch')
        taxonomy=(Path(taxonomy_path).resolve() if taxonomy_path else root/'data/taxonomy_runtime/taxonomy_v4.2.0.json')
        taxonomy_relative=taxonomy.relative_to(root).as_posix()
        target=snapshot/taxonomy_relative
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(taxonomy,target);taxonomy_hash=sha(target);model_files={}
        if 'semantic' in modes:
            repo='models--sentence-transformers--'+MODEL;source=root/'.semantic-cache'/repo/'snapshots'/REVISION
            if not source.is_dir():raise RuntimeError('Pinned cached model unavailable; downloads forbidden')
            target=run/'model-cache'/repo/'snapshots'/REVISION;target.mkdir(parents=True)
            for path in source.rglob('*'):
                if path.is_file():
                    dest=target/path.relative_to(source);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,dest)
                    model_files[dest.relative_to(run).as_posix()]=sha(dest)
                    if sha(path)!=model_files[dest.relative_to(run).as_posix()]:raise RuntimeError('Model changed during snapshot copy')
                    dest.chmod(0o444)
            refs=run/'model-cache'/repo/'refs';refs.mkdir(parents=True);(refs/'main').write_text(REVISION)
            model_files[(refs/'main').relative_to(run).as_posix()]=sha(refs/'main');(refs/'main').chmod(0o444)
    ids=[r['id'] for r in rows]
    if len(ids)!=len(set(ids)) or any(hashlib.sha256(r['text'].encode()).hexdigest()!=r['text_sha256'] for r in rows):raise RuntimeError('Invalid frozen IDs or text hashes')
    if any(not isinstance(i,str) or not i or '/' in i or '\\' in i or '..' in i for i in ids):raise RuntimeError('Unsafe input ID')
    code_fp,code=source_fingerprint(snapshot);all_source={p.relative_to(snapshot).as_posix():sha(p) for p in snapshot.rglob('*') if p.is_file()}
    if initial_fp!=code_fp or initial_fp!=source_fingerprint(root)[0]:raise RuntimeError('Source changed during freeze')
    settings=dict(workers=dict(lexical=lexical_workers,semantic=semantic_workers),deadlines=deadlines or dict(lexical=60,semantic=120),startup=dict(lexical=30,semantic=120),cpu_threads=1,automatic=False,min_similarity=.35,match_min_similarity=.65,max_worker_attempts=2,retry_delay_seconds=1,reference_date=None,seed=0,guard_seconds=guard_seconds,memory_per_semantic_worker_mb=1536,semantic_memory_reserve_mb=1024)
    m=dict(schema=SCHEMA,created_at=now(),working_root=str(root),source_fingerprint=code_fp,code_hashes=code,snapshot_hashes=all_source,input_sha256=sha(run/'inputs.jsonl.gz'),ids_sha256=digest(ids),records=len(rows),modes=list(modes),settings=settings,taxonomy_sha256=taxonomy_hash,model_revision=REVISION if model_files else None,model_name=MODEL if model_files else None,model_hashes=model_files,model_stats={p:[(run/p).stat().st_size,(run/p).stat().st_mtime_ns] for p in model_files},runtime=runtime_context(),backend='fixture' if fixture_input else 'production',historical_input_manifest=historical,application_hashes={p:h for p,h in code.items() if p.startswith('app/')},note='Existing business changes retained, not reverted. No business mutation during collection.')
    m.update(versions={'fixture':True} if fixture_input else versions(snapshot),runtime_packages=packages(),python_executable=sys.executable,derived_cache_policy='EMPTY_AT_FREEZE_REBUILT_BY_FROZEN_PROVIDER_WITH_SIGNATURE_CHECKS')
    if not fixture_input:m['taxonomy_path']=taxonomy_relative
    m['context_hash']=digest(m);atomic(run/'manifest.json',m)
    for path in snapshot.rglob('*'):
        if path.is_file():path.chmod(0o444)
    atomic(run/'manifest-seal.json',dict(manifest_sha256=sha(run/'manifest.json')));return m

def verify(run,*,full_assets=True):
    run=Path(run);m=load(run/'manifest.json')
    if sha(run/'manifest.json')!=load(run/'manifest-seal.json')['manifest_sha256']:raise RuntimeError('Manifest checksum changed')
    if digest({k:v for k,v in m.items() if k!='context_hash'})!=m['context_hash']:raise RuntimeError('Context checksum mismatch')
    if runtime_context()!=m['runtime']:raise RuntimeError('Runtime/dependencies changed')
    if packages()!=m['runtime_packages'] or Path(sys.executable).resolve()!=Path(m['python_executable']).resolve():raise RuntimeError('Interpreter or installed package inventory changed')
    for path,h in m['snapshot_hashes'].items():
        if sha(run/'snapshot'/path)!=h:raise RuntimeError('Snapshot changed: '+path)
    actual={p.relative_to(run/'snapshot').as_posix() for p in (run/'snapshot').rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    if actual!=set(m['snapshot_hashes']):raise RuntimeError('Snapshot file inventory changed')
    if sha(run/'inputs.jsonl.gz')!=m['input_sha256']:raise RuntimeError('Frozen inputs changed')
    for path,h in m['model_hashes'].items():
        stat=(run/path).stat()
        if [stat.st_size,stat.st_mtime_ns]!=m['model_stats'][path]:raise RuntimeError('Model asset metadata changed: '+path)
        if full_assets and sha(run/path)!=h:raise RuntimeError('Model asset changed: '+path)
    return m

def bootstrap_verify(run):
    """Old runs validate with their own frozen harness, not a newer working verifier."""
    run=Path(run);m=load(run/'manifest.json')
    if sha(run/'manifest.json')!=load(run/'manifest-seal.json')['manifest_sha256'] or digest({k:v for k,v in m.items() if k!='context_hash'})!=m['context_hash']:raise RuntimeError('Manifest checksum changed')
    for path,h in m['snapshot_hashes'].items():
        if sha(run/'snapshot'/path)!=h:raise RuntimeError('Snapshot changed: '+path)
    return m
