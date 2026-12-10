"""Persistent engines in supervised processes; extraction rules stay in app/."""
import gzip
import json
import os
import random
import time
import traceback
from pathlib import Path

def error_detail(folder,row,result):
    path=Path(folder)/'details'/(row['id']+'.json.gz')
    with gzip.open(path,'wt',encoding='utf8') as f:json.dump(dict(input=row,error=result),f,ensure_ascii=False)

def bind_to_controller():
    """Linux counterpart of the Windows job: the kernel kills this worker when its controller dies."""
    if not os.path.exists('/proc/self'):return
    import ctypes,multiprocessing,signal
    try:ctypes.CDLL(None,use_errno=True).prctl(1,signal.SIGKILL)  # PR_SET_PDEATHSIG
    except (AttributeError,OSError):return
    parent=multiprocessing.parent_process()
    if parent is not None and os.getppid()!=parent.pid:os._exit(75)  # controller died before binding

def entry(channel):
    if os.name!='nt':os.setsid();bind_to_controller()
    request=channel.recv()  # Controller assigns lifetime containment before INIT.
    run=Path(request['run']);mode=request['mode'];m=request['manifest'];provider=None
    os.environ.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false')
    try:
        random.seed(m['settings']['seed'])
        from .snapshot import verify
        verify(run,full_assets=False)
        expected=(run/'snapshot/app').resolve()
        import app
        if not Path(app.__file__).resolve().is_relative_to(expected):raise RuntimeError('Worker imported app outside frozen snapshot')
        if m['backend']!='fixture':
            import scripts.full_it_jd_audit as audit
            audit.initialize(str(run/'snapshot'/m.get('taxonomy_path','data/taxonomy_runtime/taxonomy_v4.2.0.json')),str(run))
            if mode=='semantic':
                from app.services.semantic import runtime_provider
                from app.services.jd_extractor import JDExtractor
                provider=runtime_provider(model_name=m['model_name'],min_similarity=m['settings']['min_similarity'],match_min_similarity=m['settings']['match_min_similarity'],cache_dir=str(run/'model-cache'),offline=True)
                if provider.compare('Python','Python') is None or provider.health_snapshot()['state']!='READY' or provider.model_revision!=m['model_revision']:raise RuntimeError('Pinned semantic model not READY')
                audit._ENGINE=JDExtractor(audit._ENGINE.mentions.taxonomy if hasattr(audit._ENGINE.mentions,'taxonomy') else audit._ENGINE.suggestions.taxonomy,semantic=provider,automatic=False)
                import torch
                torch.set_num_threads(1)
        channel.send(dict(kind='READY',pid=os.getpid(),context_hash=m['context_hash'],source_root=str(expected),model_health=provider.health_snapshot() if provider else None))
    except BaseException as exc:
        channel.send(dict(kind='INIT_ERROR',error=type(exc).__name__,message=str(exc),traceback=traceback.format_exc()));return
    while True:
        request=channel.recv()
        if request['kind']=='STOP':return
        row=request['row'];folder=request['folder'];attempt=request['attempt'];started=time.monotonic()
        before=provider.health_snapshot() if provider else None
        try:
            if m['backend']=='fixture':
                fixture=row['fixture'];action=fixture.get('action','success')
                if action=='hang':time.sleep(60)
                if action=='hold_first_attempt' and attempt==1:time.sleep(60)
                if action=='delay':time.sleep(fixture.get('seconds',.5))
                if action=='crash_always' or action=='crash_once' and attempt==1:os._exit(72)
                if action=='exception':raise ValueError('Fixture deterministic extraction exception')
                if action=='input_invalid':raise TypeError('Fixture invalid input')
                result=dict(id=row['id'],primary='CUSTOM_REVIEW_REQUIRED' if action=='review' else 'PASS',seconds=time.monotonic()-started)
                with gzip.open(Path(folder)/'details'/(row['id']+'.json.gz'),'wt',encoding='utf8') as f:json.dump(dict(input=row,extraction={'fixture':True},audit={'primary':result['primary']}),f)
                if action=='semantic_unavailable':result.update(system_error='MODEL_NOT_READY')
            else:
                audit._OUT=Path(folder);result=audit.work(row)
            result['technical_status']='ERROR' if 'error' in result else 'SUCCESS'
            if provider:
                after=provider.health_snapshot();result['model_health']=after
                if after['state']!='READY' or after['last_failure']!=before['last_failure'] or provider.model_revision!=m['model_revision']:result['system_error']='SEMANTIC_HEALTH_LOST'
            if result.get('system_error'):result['technical_status']='SYSTEM_UNTRUSTED'
        except BaseException as exc:
            result=dict(id=row['id'],technical_status='ERROR',error=type(exc).__name__,message=str(exc),technical_stage='worker',traceback=traceback.format_exc(),seconds=time.monotonic()-started)
            try:error_detail(folder,row,result)
            except OSError:
                result['system_error']='ARTIFACT_IO_FAILURE';result['technical_status']='SYSTEM_UNTRUSTED'
        result.update(worker_pid=os.getpid(),context_hash=m['context_hash'],mode=mode,wall_seconds=round(time.monotonic()-started,4))
        try:channel.send(dict(kind='RESULT',result=result))
        except (EOFError,BrokenPipeError):return
