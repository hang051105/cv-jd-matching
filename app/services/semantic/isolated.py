"""Same semantic provider/policy in one killable, persistent private worker."""
import json
import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

from app.services.process_guard import child_environment, resident_bytes
from app.services.document_parser.isolated import IsolatedDocumentParser
from .sentence_transformer_provider import SentenceTransformerProvider

MAX_MESSAGE = 64*1024*1024


def send_message(channel, value):
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
    if len(payload)>MAX_MESSAGE:
        raise ValueError('Semantic message budget exceeded')
    channel.sendall(struct.pack('!I',len(payload))+payload)


def read_message(channel, check=lambda: None):
    def read(size):
        chunks=[]
        while size:
            check()
            try:
                chunk=channel.recv(min(size,65536))
            except socket.timeout:
                continue
            if not chunk:raise OSError('Semantic worker disconnected')
            chunks.append(chunk);size-=len(chunk)
        return b''.join(chunks)
    size=struct.unpack('!I',read(4))[0]
    if size>MAX_MESSAGE:raise ValueError('Semantic response budget exceeded')
    return json.loads(read(size))


class IsolatedSemanticProvider(SentenceTransformerProvider):
    def __init__(self, *, timeout_seconds=120, max_rss_mb=1536, **kwargs):
        super().__init__(**kwargs)
        if self.cache_dir:self.cache_dir=str(Path(self.cache_dir).resolve())
        self.timeout_seconds,self.max_rss_mb=timeout_seconds,max_rss_mb
        self._process=self._channel=None

    def _worker_command(self):
        return [sys.executable,'-B','-m','app.services.semantic.worker']

    def _start(self):
        if not sys.platform.startswith('linux'):
            raise OSError('Isolated semantic runtime requires Linux')
        parent,child=socket.socketpair()
        try:
            self._process=subprocess.Popen(self._worker_command(),stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(child.fileno(),),
                start_new_session=True,env={**child_environment(),'CVJD_SEMANTIC_FD':str(child.fileno())},
                cwd=Path(__file__).resolve().parents[3])
            self._channel=parent
        except BaseException:
            parent.close();raise
        finally:
            child.close()

    def close(self):
        if self._channel is not None:self._channel.close();self._channel=None
        if self._process is not None:
            IsolatedDocumentParser._stop(self._process)
            self._process=None

    def _call(self, method, args, kwargs=None):
        started=time.monotonic()
        if self.unavailable:return None
        if not self._lock.acquire(timeout=self.timeout_seconds):
            return None
        try:
            if self.unavailable:return None
            if self._process is None or self._process.poll() is not None:
                self.close();self._start()
            deadline=started+self.timeout_seconds
            def check():
                if time.monotonic()>=deadline:raise TimeoutError('Semantic deadline exceeded')
                if resident_bytes(self._process.pid)>self.max_rss_mb*1024*1024:
                    raise MemoryError('Semantic worker RSS budget exceeded')
            check()
            self._channel.settimeout(max(.001,deadline-time.monotonic()))
            send_message(self._channel,{'method':method,'args':args,'kwargs':kwargs or {},
                'config':dict(model_name=self.model_name,min_similarity=self.min_similarity,
                    match_min_similarity=self.match_min_similarity,cache_dir=self.cache_dir,offline=self.offline)})
            self._channel.settimeout(.1)
            response=read_message(self._channel,check)
            self.model_revision=response['revision']
            if response['health']['state']=='READY':self._record_success()
            else:
                self._record_failure();self._retry_after=time.monotonic()+60
            return response['result']
        except (OSError,ValueError,KeyError,TypeError,MemoryError) as exc:
            self.close();self._record_failure();self._retry_after=time.monotonic()+60
            self._last_error_code=('SEMANTIC_DEADLINE_EXCEEDED' if isinstance(exc,TimeoutError) else
                'SEMANTIC_RSS_EXCEEDED' if isinstance(exc,MemoryError) else 'SEMANTIC_INFERENCE_UNAVAILABLE')
            return None
        finally:
            self._lock.release()

    def rank_many(self,queries,texts,*,cache_key):
        if not queries:return []
        if not texts:return [[] for _ in queries]
        return self._call('rank_many',[queries,texts],{'cache_key':cache_key})

    def warm_texts(self,texts):
        return self._call('warm_texts',[texts])

    def compare(self,requirement_text,evidence_text):
        if not requirement_text.strip() or not evidence_text.strip():return None
        return self._call('compare',[requirement_text,evidence_text])
