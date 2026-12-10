"""Bounded worker lifetime, independent jobs, retry policy and frozen-run supervision."""
import gzip
import json
import multiprocessing as mp
import os
import signal
import subprocess
import time
import traceback
from collections import deque,Counter
from pathlib import Path
from .journal import Journal,RunLock,atomic,load,now
from .snapshot import verify
from .worker import entry,error_detail

class WindowsJob:
    """Kernel closes owned descendants if the controller dies; no global process matching."""
    def __init__(self,pid):
        self.handle=None
        if os.name!='nt':return
        import ctypes as c
        from ctypes import wintypes as w
        class Basic(c.Structure):
            _fields_=[('process_time',c.c_longlong),('job_time',c.c_longlong),('flags',w.DWORD),('minimum',c.c_size_t),('maximum',c.c_size_t),('active',w.DWORD),('affinity',c.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]
        class IO(c.Structure):_fields_=[(name,c.c_ulonglong) for name in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]
        class Extended(c.Structure):_fields_=[('basic',Basic),('io',IO),('process_memory',c.c_size_t),('job_memory',c.c_size_t),('peak_process',c.c_size_t),('peak_job',c.c_size_t)]
        k=c.WinDLL('kernel32',use_last_error=True)
        k.CreateJobObjectW.argtypes=[c.c_void_p,w.LPCWSTR];k.CreateJobObjectW.restype=w.HANDLE
        k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD];k.SetInformationJobObject.restype=w.BOOL
        k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
        k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];k.AssignProcessToJobObject.restype=w.BOOL
        k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
        self.kernel=k;job=k.CreateJobObjectW(None,None)
        if not job:raise c.WinError(c.get_last_error())
        info=Extended();info.basic.flags=0x2000
        process=None
        try:
            if not k.SetInformationJobObject(job,9,c.byref(info),c.sizeof(info)):raise c.WinError(c.get_last_error())
            process=k.OpenProcess(0x0100|0x0001,False,pid)
            if not process or not k.AssignProcessToJobObject(job,process):raise c.WinError(c.get_last_error())
            self.handle=job
        except BaseException:k.CloseHandle(job);raise
        finally:
            if process:k.CloseHandle(process)
    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None

class Slot:
    def __init__(self,run,mode,manifest):
        ctx=mp.get_context('spawn');self.channel,child=ctx.Pipe();self.process=ctx.Process(target=entry,args=(child,));self.process.start();child.close();self.pid=self.process.pid;self.closed=False
        try:self.job=WindowsJob(self.process.pid)
        except BaseException:self.process.terminate();self.process.join();self.channel.close();raise
        self.channel.send(dict(run=str(run),mode=mode,manifest=manifest));self.started=time.monotonic();self.ready=False;self.active=None
    def close(self):
        if self.closed:return
        self.closed=True
        if self.process.is_alive():
            if os.name=='nt':self.job.close()
            else:
                try:os.killpg(self.process.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            self.process.join(2)
            if self.process.is_alive():self.process.kill();self.process.join(2)
        self.job.close();self.process.join();self.channel.close();self.process.close()

def available_memory():
    if os.name=='nt':
        import ctypes as c
        class Memory(c.Structure):
            _fields_=[('length',c.c_ulong),('load',c.c_ulong)]+[(n,c.c_ulonglong) for n in ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]
        value=Memory();value.length=c.sizeof(value)
        if c.windll.kernel32.GlobalMemoryStatusEx(c.byref(value)):return value.available
    else:
        try:
            for line in Path('/proc/meminfo').read_text().splitlines():
                if line.startswith('MemAvailable:'):return int(line.split()[1])*1024
        except OSError:pass
    return None

TERMINAL={'SUCCESS','ERROR'}

def execute(run,*,stop_after=None):
    run=Path(run).resolve();slots=[];journal=None
    with RunLock(run):
        m=verify(run);journal=Journal(run,m['context_hash']);latest,bad=journal.scan();boundary=[];since_guard=[]
        rows=[json.loads(line) for line in gzip.open(run/'inputs.jsonl.gz','rt',encoding='utf8')]
        if len(rows)!=m['records'] or len({r['id'] for r in rows})!=len(rows):raise RuntimeError('Frozen cohort cardinality mismatch')
        if bad:journal.event('CORRUPT_COMMITS_PRESERVED',items=bad)
        progress={};committed_this_invocation=0;last_guard=time.monotonic();last_print=0;drift_seen=False
        atomic(run/'state.json',dict(state='RUNNING',time=now(),context_hash=m['context_hash'],pid=os.getpid()))
        journal.event('CONTROLLER_STARTED',pid=os.getpid())
        try:
            for mode in m['modes']:
                todo=deque(r for r in rows if latest.get((mode,r['id']),{}).get('result',{}).get('technical_status') not in TERMINAL)
                mode_done=len(rows)-len(todo);retry_at={};failures={k[1]:v['result'].get('transient_failures',0) for k,v in latest.items() if k[0]==mode}
                if not todo:progress[mode]=dict(terminal=mode_done,total=len(rows));continue
                if mode=='semantic' and m['backend']=='production':
                    memory=available_memory();journal.event('MEMORY_ADMISSION',available_bytes=memory,workers=m['settings']['workers'][mode])
                    if memory is not None and memory<(m['settings']['workers'][mode]*m['settings']['memory_per_semantic_worker_mb']+m['settings']['semantic_memory_reserve_mb'])*1024**2:raise RuntimeError('Insufficient free memory for fixed semantic concurrency')
                for _ in range(m['settings']['workers'][mode]):slots.append(Slot(run,mode,m))
                def finish(slot,result):
                    nonlocal mode_done,committed_this_invocation
                    row,attempt,folder,started=slot.active;result.setdefault('seconds',round(time.monotonic()-started,4));result.setdefault('id',row['id'])
                    result.update(context_hash=m['context_hash'],mode=mode,worker_pid=slot.pid)
                    if result.get('error')=='WORKER_LOST':
                        failures[row['id']]=failures.get(row['id'],0)+1;result['transient_failures']=failures[row['id']]
                        if failures[row['id']]<m['settings']['max_worker_attempts']:result['technical_status']='RETRYABLE'
                    detail=folder/'details'/(row['id']+'.json.gz')
                    if result.get('error') in ('JD_TIMEOUT','WORKER_LOST') and detail.exists():
                        detail.rename(detail.with_suffix('.incomplete.gz'))
                    if not detail.exists():error_detail(folder,row,result)
                    record=journal.commit(mode,row,attempt,folder,result);latest[(mode,row['id'])]=record
                    since_guard.append((Path('records')/journal.key(mode,row['id'])/f'{attempt:04d}.json').as_posix());slot.active=None
                    if result['technical_status']=='RETRYABLE':retry_at[row['id']]=time.monotonic()+m['settings']['retry_delay_seconds'];todo.append(row)
                    elif result['technical_status'] in TERMINAL:mode_done+=1;committed_this_invocation+=1
                    if result.get('system_error'):raise RuntimeError(result['system_error'])
                while todo or any(s.active for s in slots):
                    t=time.monotonic()
                    for slot in list(slots):
                        try:message=slot.channel.recv() if slot.channel.poll() else None
                        except (EOFError,OSError):message=None
                        if message:
                            if message['kind']=='READY':
                                if message['context_hash']!=m['context_hash']:raise RuntimeError('Worker context mismatch')
                                slot.ready=True;journal.event('WORKER_READY',mode=mode,**{k:v for k,v in message.items() if k not in ('kind','context_hash')})
                            elif message['kind']=='INIT_ERROR':raise RuntimeError('Worker initialization failed: '+json.dumps(message))
                            elif message['kind']=='RESULT':finish(slot,message['result'])
                        if not slot.process.is_alive():
                            if slot.active:finish(slot,dict(technical_status='ERROR',error='WORKER_LOST',message='Owned worker exited unexpectedly'))
                            elif not slot.ready:raise RuntimeError('Worker exited before READY')
                            slot.close();slots.remove(slot)
                            if todo:slots.append(Slot(run,mode,m))
                            continue
                        if not slot.ready and t-slot.started>m['settings']['startup'][mode]:raise RuntimeError('Worker startup deadline exceeded')
                        if slot.active and t-slot.active[3]>m['settings']['deadlines'][mode]:
                            slot.close()
                            finish(slot,dict(technical_status='ERROR',error='JD_TIMEOUT',message='Per-JD deadline exceeded; no automatic retry'))
                            slot.close();slots.remove(slot)
                            if todo:slots.append(Slot(run,mode,m))
                            continue
                        if slot.ready and slot.active is None and todo:
                            row=todo.popleft()
                            if retry_at.get(row['id'],0)>t:todo.append(row);continue
                            attempt=journal.next_attempt(mode,row['id']);folder=journal.begin(mode,row,attempt)
                            slot.active=(row,attempt,folder,time.monotonic());slot.channel.send(dict(kind='JD',row=row,attempt=attempt,folder=str(folder)))
                    if t-last_guard>=m['settings']['guard_seconds']:
                        try:verify(run,full_assets=False)
                        except BaseException as exc:
                            atomic(run/'integrity-violation.json',dict(time=now(),reason=str(exc),suspect_commits=since_guard));raise
                        journal.event('INTEGRITY_BOUNDARY',completed=mode_done,mode=mode);since_guard=[];last_guard=t
                        if not drift_seen:
                            from scripts.evaluation_integrity import source_fingerprint
                            if source_fingerprint(Path(m['working_root']))[0]!=m['source_fingerprint']:
                                journal.event('WORKING_TREE_DRIFT_SNAPSHOT_UNCHANGED');drift_seen=True
                    if t-last_print>=30:
                        status=dict(mode=mode,terminal=mode_done,total=len(rows),pending=len(todo),active=sum(s.active is not None for s in slots),time=now())
                        atomic(run/'checkpoint.json',dict(context_hash=m['context_hash'],**status));print(json.dumps(status),flush=True);last_print=t
                    if stop_after is not None and committed_this_invocation>=stop_after:
                        journal.event('REQUESTED_CHECKPOINT_STOP',committed=committed_this_invocation)
                        atomic(run/'state.json',dict(state='INTERRUPTED',reason='REQUESTED_CHECKPOINT',time=now(),context_hash=m['context_hash']));return 2
                    time.sleep(.01)
                for slot in slots:slot.close()
                slots=[];progress[mode]=dict(terminal=mode_done,total=len(rows));journal.event('MODE_COMPLETE',mode=mode,terminal=mode_done)
            try:verify(run)
            except BaseException as exc:
                atomic(run/'integrity-violation.json',dict(time=now(),reason=str(exc),suspect_commits=[p.relative_to(run).as_posix() for p in (run/'records').glob('*/*/*.json')]));raise
            atomic(run/'state.json',dict(state='COMPLETE',time=now(),context_hash=m['context_hash'],progress=progress));journal.event('COLLECTION_COMPLETE');return 0
        except BaseException as exc:
            journal.event('SYSTEM_STOP',error=type(exc).__name__,message=str(exc),traceback=traceback.format_exc())
            atomic(run/'state.json',dict(state='SYSTEM_STOP',time=now(),context_hash=m['context_hash'],reason=str(exc)));raise
        finally:
            for slot in slots:slot.close()
            journal.close()
