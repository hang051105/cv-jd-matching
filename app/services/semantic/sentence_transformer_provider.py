import logging
import math
import threading
import time
import unicodedata
from collections import OrderedDict
from numbers import Real

logger = logging.getLogger(__name__)
MODEL_NAME = 'paraphrase-multilingual-MiniLM-L12-v2'


def valid_similarity(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        return None
    return min(1.0, max(-1.0, float(value)))


class SentenceTransformerProvider:
    """Singleton per container, lazy CPU model, bounded process-local embeddings."""
    def __init__(self, *, model_name=MODEL_NAME, min_similarity=.35, match_min_similarity=.65, cache_dir=None, offline=False):
        self.model_name, self.min_similarity = model_name, min_similarity
        self.cache_dir, self.offline = cache_dir, offline
        self.match_min_similarity = match_min_similarity
        self._model = None
        self._lock = threading.RLock()
        self._retry_after = 0.0
        self._embeddings = OrderedDict()
        self._indexes = OrderedDict()
        self._query_embeddings = OrderedDict()
        self.model_revision = None
        self._last_success = None
        self._last_failure = None
        self._last_error_code = None

    def _record_success(self):
        from datetime import datetime, timezone
        self._last_success = datetime.now(timezone.utc)
        self._last_error_code = None

    def _record_failure(self):
        from datetime import datetime, timezone
        self._last_failure = datetime.now(timezone.utc)
        self._last_error_code = 'SEMANTIC_INFERENCE_UNAVAILABLE'

    def health_snapshot(self):
        # Cooldown expiry permits a retry; it does not prove recovery.
        failed = self._last_error_code is not None
        return dict(state='UNAVAILABLE' if self.unavailable else 'RECOVERY_PENDING' if failed else
            'READY' if self._last_success else 'NOT_PREPARED',
            last_success=self._last_success.isoformat() if self._last_success else None,
            last_failure=self._last_failure.isoformat() if self._last_failure else None,
            error_code=self._last_error_code)

    @property
    def unavailable(self):
        return time.monotonic() < self._retry_after

    def rank_texts(self, query, texts, *, cache_key):
        if not query.strip() or not texts:return []
        rows = self.rank_many([query], texts, cache_key=cache_key)
        return None if rows is None else rows[0]

    def rank_many(self, queries, texts, *, cache_key):
        """One batch of private queries against a persistent public-label index.

        Only taxonomy/prototype vectors are persisted. Never write CV/JD query
        text or its vectors to disk. Content/model hashes invalidate old indexes.
        """
        if not queries:
            return []
        if not texts:
            return [[] for _ in queries]
        import hashlib
        import json
        import os
        from pathlib import Path
        from uuid import uuid4
        with self._lock:
            if self.unavailable:
                return None
            try:
                import numpy as np
                if self._model is None:
                    self._model = self._load_model()
                signature = dict(policy='normalized-index-v2', model=self.model_name,
                    revision=self.model_revision, labels_hash=hashlib.sha256(
                        json.dumps(list(texts),ensure_ascii=False,separators=(',',':')).encode()).hexdigest(),
                    scope=repr(cache_key))
                key = hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
                disk = Path(self.cache_dir)/'semantic-indexes'/key if self.cache_dir and self.model_revision else None
                if key not in self._indexes:
                    vectors = None
                    if disk:
                        try:
                            metadata = json.loads(disk.with_suffix('.json').read_text())
                            payload = disk.with_suffix('.npy').read_bytes()
                            import io
                            loaded = np.load(io.BytesIO(payload),allow_pickle=False)
                            if metadata.get('signature')==signature and metadata.get('sha256')==hashlib.sha256(payload).hexdigest():
                                vectors = loaded
                        except (OSError,ValueError,KeyError):
                            pass
                    if vectors is None:
                        vectors = np.asarray(self._model.encode(texts,batch_size=64,
                            normalize_embeddings=True,show_progress_bar=False),dtype=np.float32)
                        norms = np.linalg.norm(vectors,axis=1,keepdims=True)
                        vectors = np.divide(vectors,norms,out=np.zeros_like(vectors),where=norms>0)
                        if disk and vectors.ndim==2 and len(vectors)==len(texts) and np.isfinite(vectors).all():
                            try:
                                import io
                                disk.parent.mkdir(parents=True,exist_ok=True)
                                buffer = io.BytesIO();np.save(buffer,vectors,allow_pickle=False)
                                payload = buffer.getvalue();token=uuid4().hex
                                tmp = disk.with_suffix('.'+token+'.tmp');tmp.write_bytes(payload)
                                os.replace(tmp,disk.with_suffix('.npy'))
                                tmp = disk.with_suffix('.'+token+'.json.tmp')
                                tmp.write_text(json.dumps(dict(signature=signature,sha256=hashlib.sha256(payload).hexdigest())))
                                os.replace(tmp,disk.with_suffix('.json'))
                            except OSError:
                                logger.warning('Semantic index disk cache unavailable; using memory')
                    if vectors.ndim!=2 or len(vectors)!=len(texts) or not np.isfinite(vectors).all():
                        raise ValueError('Invalid semantic index')
                    self._indexes[key]=vectors
                self._indexes.move_to_end(key)
                while len(self._indexes)>12:
                    self._indexes.popitem(last=False)
                unique=list(dict.fromkeys(queries))
                vectors=self._indexes[key]
                missing=[query for query in unique if query not in self._query_embeddings]
                if missing:
                    encoded=np.asarray(self._model.encode(missing,batch_size=64,
                        normalize_embeddings=True,show_progress_bar=False),dtype=np.float32)
                    if encoded.ndim!=2 or encoded.shape!=(len(missing),vectors.shape[1]) or not np.isfinite(encoded).all():
                        raise ValueError('Invalid query embedding')
                    for query,vector in zip(missing,encoded):self._query_embeddings[query]=vector.copy()
                query_vectors=np.asarray([self._query_embeddings[query] for query in unique],dtype=np.float32)
                for query in unique:self._query_embeddings.move_to_end(query)
                while len(self._query_embeddings)>512:self._query_embeddings.popitem(last=False)
                if query_vectors.ndim!=2 or query_vectors.shape[1]!=vectors.shape[1] or not np.isfinite(query_vectors).all():
                    raise ValueError('Invalid query embedding')
                norms=np.linalg.norm(query_vectors,axis=1,keepdims=True)
                query_vectors=np.divide(query_vectors,norms,out=np.zeros_like(query_vectors),where=norms>0)
                scores=np.clip(query_vectors@vectors.T,-1,1)
                mapping={query:scores[i].tolist() for i,query in enumerate(unique)}
                self._record_success()
                return [mapping[query] for query in queries]
            except Exception as exc:
                logger.warning('Semantic retrieval unavailable: model=%s error=%s',self.model_name,type(exc).__name__)
                self._retry_after=time.monotonic()+60
                self._record_failure()
                return None

    def warm_texts(self, texts):
        """Batch matching evidence in bounded RAM only; no private disk cache."""
        with self._lock:
            if self.unavailable:
                return
            try:
                if self._model is None:
                    self._model=self._load_model()
                unique=list(dict.fromkeys(' '.join(unicodedata.normalize('NFC',t).split()) for t in texts if t.strip()))
                missing=[t for t in unique if t not in self._embeddings]
                if missing:
                    vectors=self._model.encode(missing,batch_size=64,normalize_embeddings=True,show_progress_bar=False)
                    for t,v in zip(missing,vectors):
                        values=tuple(float(x) for x in v)
                        if values and all(math.isfinite(x) for x in values):self._embeddings[t]=values
                while len(self._embeddings)>512:self._embeddings.popitem(last=False)
                self._record_success()
            except Exception as exc:
                logger.warning('Semantic warmup unavailable: %s',type(exc).__name__)
                self._retry_after=time.monotonic()+60
                self._record_failure()

    def _load_model(self):
        from pathlib import Path
        import torch
        # One serialized CPU provider does not benefit from oversubscribing
        # every host core for small sentence batches.
        torch.set_num_threads(2)
        from sentence_transformers import SentenceTransformer
        from huggingface_hub import snapshot_download
        from huggingface_hub.errors import LocalEntryNotFoundError
        repository = 'sentence-transformers/' + self.model_name
        model_files = (
            'config.json', 'config_sentence_transformers.json', 'modules.json',
            'sentence_bert_config.json', 'model.safetensors', 'tokenizer.json',
            'tokenizer_config.json', 'special_tokens_map.json', '1_Pooling/config.json',
        )
        # Prefer cached weights even when networking is allowed. Once prepared,
        # regular startup/inference does not need to contact the model registry.
        try:
            snapshot = snapshot_download(repository, cache_dir=self.cache_dir, local_files_only=True)
            if not all((Path(snapshot) / name).is_file() for name in model_files):
                raise FileNotFoundError('MiniLM snapshot is incomplete')
        except (LocalEntryNotFoundError, FileNotFoundError):
            if self.offline:
                raise
            snapshot = snapshot_download(repository, cache_dir=self.cache_dir, allow_patterns=model_files)
        model = SentenceTransformer(snapshot, cache_folder=self.cache_dir,
            device='cpu', local_files_only=True, trust_remote_code=False)
        transformer = model._first_module()
        self.model_revision = getattr(getattr(getattr(transformer,'auto_model',None),'config',None),'_commit_hash',None)
        if not self.model_revision:
            self.model_revision = Path(snapshot).name
        return model

    def compare(self, requirement_text: str, evidence_text: str) -> float | None:
        texts = [' '.join(unicodedata.normalize('NFC', text).split()) for text in (requirement_text, evidence_text)]
        if not all(texts):
            return None
        with self._lock:
            if time.monotonic() < self._retry_after:
                return None
            try:
                if self._model is None:
                    self._model = self._load_model()
                missing = list(dict.fromkeys(text for text in texts if text not in self._embeddings))
                if missing:
                    vectors = self._model.encode(missing, normalize_embeddings=True, show_progress_bar=False)
                    if len(vectors) != len(missing):
                        raise ValueError('Invalid embedding batch')
                    for text, vector in zip(missing, vectors):
                        values = tuple(float(x) for x in vector)
                        if not values or not all(math.isfinite(x) for x in values):
                            raise ValueError('Invalid embedding values')
                        self._embeddings[text] = values
                left, right = (self._embeddings[text] for text in texts)
                if len(left) != len(right):
                    raise ValueError('Embedding dimensions disagree')
                denominator = math.sqrt(math.fsum(x*x for x in left)*math.fsum(x*x for x in right))
                similarity = valid_similarity(math.fsum(x*y for x,y in zip(left,right))/denominator) if denominator else None
                for text in texts:
                    self._embeddings.move_to_end(text)
                while len(self._embeddings) > 256:
                    self._embeddings.popitem(last=False)
                if similarity is not None:
                    self._record_success()
                return similarity
            except Exception as exc:
                # Never log input CV/JD text; retry later, not for every mention.
                logger.warning('Semantic provider unavailable: model=%s offline=%s error=%s',
                    self.model_name, self.offline, type(exc).__name__)
                self._embeddings.clear()
                self._retry_after = time.monotonic()+60
                self._record_failure()
                return None
