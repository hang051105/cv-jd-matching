"""OPS06/07 injected transitions. No real model, native timeout or runtime claim."""
from types import SimpleNamespace
from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
from app.services.workflow.runtime import RuntimeFactory
from app.services.processing.queue import ProcessingQueue


class Model:
    broken=False
    def encode(self,texts,**kwargs):
        if self.broken:
            raise RuntimeError('private text must never appear in health')
        return [[1.0,0.0] for _ in texts]


def test_semantic_ready_fail_cooldown_expiry_and_recovery():
    provider=SentenceTransformerProvider(offline=True)
    provider._model=Model()
    runtime=RuntimeFactory.__new__(RuntimeFactory)
    runtime.semantic=provider;runtime.semantic_state={'state':'READY'}
    assert provider.compare('first','second')==1
    assert runtime.semantic_health()['state']=='READY'
    provider._model.broken=True
    assert provider.compare('third','fourth') is None
    failed=runtime.semantic_health()
    assert failed['state']=='UNAVAILABLE' and failed['last_failure']
    assert 'private' not in repr(failed)
    provider._retry_after=0
    assert runtime.semantic_health()['state']=='RECOVERY_PENDING'
    provider._model.broken=False
    assert provider.compare('third','fourth')==1
    assert runtime.semantic_health()['state']=='READY'
    assert runtime.semantic_health()['error_code'] is None


def test_startup_failure_can_recover_without_stale_waiting_health():
    provider=SentenceTransformerProvider(offline=True)
    provider._model=Model()
    runtime=RuntimeFactory.__new__(RuntimeFactory)
    runtime.semantic=provider;runtime.semantic_state={'state':'WAITING_FOR_TAXONOMY_OR_MODEL'}
    provider._record_failure()
    assert runtime.semantic_health()['state']=='RECOVERY_PENDING'
    provider.compare('a','b')
    assert runtime.semantic_health()['state']=='READY'


def test_live_worker_can_be_stalled_and_stage_progress_restores_readiness(monkeypatch):
    import app.services.processing.queue as module
    clock=[1000.0]
    monkeypatch.setattr(module,'monotonic',lambda:clock[0])
    queue=ProcessingQueue(SimpleNamespace(processing_tasks=object()),SimpleNamespace(processing_stall_seconds=10),object())
    queue.running=True
    queue.workers=[SimpleNamespace(done=lambda:False)]
    queue.scanner=SimpleNamespace(done=lambda:False)
    queue._active_work={'hidden-id':dict(started=980.0,stage_started=980.0,stage='PARSE_CV')}
    assert not queue.ready
    state=queue.progress_snapshot()
    assert state['stalled'] and state['oldest_task_seconds']==20 and state['hard_timeout'] is False
    assert 'hidden-id' not in repr(state)
    queue._active_work['hidden-id']['stage_started']=clock[0]
    queue._active_work['hidden-id']['stage']='EXTRACT_CV'
    assert queue.ready and not queue.progress_snapshot()['stalled']
