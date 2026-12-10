"""Durable per-attempt commits; append-only events are not the recovery authority."""
import gzip
import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

def now():return datetime.now(timezone.utc).isoformat()
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def load(path):return json.loads(Path(path).read_text(encoding='utf8'))
def atomic(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.'+uuid4().hex+'.tmp')
    with tmp.open('x',encoding='utf8') as f:
        json.dump(value,f,ensure_ascii=False,allow_nan=False,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)

class RunLock:
    def __init__(self,root):self.path=Path(root)/'controller.lock';self.f=None
    def __enter__(self):
        self.f=self.path.open('a+b');self.f.seek(0)
        if self.path.stat().st_size==0:self.f.write(b'0');self.f.flush()
        self.f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except (OSError,BlockingIOError):
            self.f.close();raise RuntimeError('Another controller owns this run')
        return self
    def __exit__(self,*args):
        if os.name=='nt':
            import msvcrt
            self.f.seek(0);msvcrt.locking(self.f.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(self.f,fcntl.LOCK_UN)
        self.f.close()

class Journal:
    def __init__(self,root,context):
        self.root=Path(root);self.context=context
        (self.root/'events').mkdir(exist_ok=True)
        self.events=(self.root/'events'/(now().replace(':','-')+'-'+uuid4().hex+'.jsonl')).open('x',encoding='utf8',buffering=1)
    def event(self,kind,**fields):
        self.events.write(json.dumps(dict(time=now(),kind=kind,context_hash=self.context,**fields),ensure_ascii=False)+'\n');self.events.flush();os.fsync(self.events.fileno())
    @staticmethod
    def key(mode,identifier):return mode+'/'+hashlib.sha256(identifier.encode()).hexdigest()
    def next_attempt(self,mode,identifier):
        folder=self.root/'attempts'/self.key(mode,identifier);folder.mkdir(parents=True,exist_ok=True)
        return max([int(p.name) for p in folder.iterdir() if p.is_dir() and p.name.isdigit()],default=0)+1
    def begin(self,mode,row,attempt):
        folder=self.root/'attempts'/self.key(mode,row['id'])/f'{attempt:04d}'
        folder.mkdir(parents=True,exist_ok=False);(folder/'details').mkdir()
        atomic(folder/'start.json',dict(mode=mode,jd_id=row['id'],attempt=attempt,context_hash=self.context,time=now()))
        self.event('JD_STARTED',mode=mode,jd_id=row['id'],attempt=attempt);return folder
    def commit(self,mode,row,attempt,folder,result):
        detail=Path(folder)/'details'/(row['id']+'.json.gz')
        payload=json.loads(gzip.decompress(detail.read_bytes()))
        if payload['input']['id']!=row['id'] or payload['input']['text_sha256']!=row['text_sha256']:raise RuntimeError('Worker detail/input identity mismatch')
        with detail.open('r+b') as f:os.fsync(f.fileno())
        value=dict(schema='JD_COLLECTION_COMMIT_V1',context_hash=self.context,mode=mode,jd_id=row['id'],attempt=attempt,time=now(),input_sha256=row['text_sha256'],detail=detail.relative_to(self.root).as_posix(),detail_sha256=sha(detail),result=result)
        value['field_hashes']={key:hashlib.sha256(json.dumps(payload.get('extraction',{}).get(key),sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest() for key in ('mentions','requirement_atoms','requirement_clauses','requirement_tree','review_items')}
        target=self.root/'records'/self.key(mode,row['id'])/f'{attempt:04d}.json'
        if target.exists():raise RuntimeError('Attempt commit already exists')
        atomic(target,value);self.event('JD_COMMITTED',mode=mode,jd_id=row['id'],attempt=attempt,technical_status=result['technical_status']);return value
    def scan(self):
        latest={};bad=[]
        for path in sorted((self.root/'records').glob('*/*/*.json')):
            try:
                record=load(path)
                if record['context_hash']!=self.context:raise RuntimeError('Commit belongs to another frozen context: '+str(path))
                detail=self.root/record['detail']
                if not detail.resolve().is_relative_to(self.root.resolve()):raise RuntimeError('Unsafe detail path')
                if sha(detail)!=record['detail_sha256']:raise ValueError('Detail checksum mismatch')
                d=json.loads(gzip.decompress(detail.read_bytes()))
                if d['input']['id']!=record['jd_id'] or d['input']['text_sha256']!=record['input_sha256']:raise ValueError('Detail identity mismatch')
                latest[(record['mode'],record['jd_id'])]=record
            except RuntimeError:raise
            except (OSError,ValueError,KeyError,EOFError) as exc:bad.append(dict(path=path.relative_to(self.root).as_posix(),reason=str(exc)))
        for item in bad:
            parent=(self.root/item['path']).parent
            for key in list(latest):
                if self.root/'records'/self.key(*key)==parent:
                    try:bad_attempt=int(Path(item['path']).stem)
                    except ValueError:bad_attempt=10**12
                    if latest[key]['attempt']>bad_attempt:item['recovered_by_attempt']=latest[key]['attempt']
                    else:latest.pop(key)
        violation=self.root/'integrity-violation.json'
        if violation.exists():
            invalid=set(load(violation).get('suspect_commits',[]))
            for key,r in list(latest.items()):
                if (Path('records')/self.key(*key)/f"{r['attempt']:04d}.json").as_posix() in invalid:latest.pop(key)
        return latest,bad
    def close(self):self.events.close()
