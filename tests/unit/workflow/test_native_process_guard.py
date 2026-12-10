"""Regression controls for cancellation ownership, thread descendants and health."""
import asyncio
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.core.exceptions import WorkflowError
from app.services.auth.service import AuthService
from app.services.process_guard import resident_bytes
from app.services.workflow.runtime import RuntimeFactory


def test_cancelled_login_retains_capacity_until_actual_verifier_thread_finishes(monkeypatch):
    from app.services.auth import service as module
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    real_verify = module.verify_password
    calls = []

    def blocked_native_verify(password, encoded):
        calls.append(threading.get_ident())
        entered.set()
        try:
            if not release.wait(10):
                raise RuntimeError('Synthetic test verifier release deadline exceeded')
            return real_verify(password, encoded)
        finally:
            finished.set()

    monkeypatch.setattr(module, 'verify_password', blocked_native_verify)
    class Users:
        async def get_by_email(self, email):
            return None

    async def run():
        auth = AuthService(Users(), None, secret='synthetic-secret', max_parallel_verifications=1)
        request = SimpleNamespace(email='unknown@example.test',password=SecretStr('SyntheticGuess123'))
        first = asyncio.create_task(auth.login(request))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert not finished.is_set(), 'Client cancellation must leave the native worker running'
            with pytest.raises(WorkflowError) as blocked:
                await auth.login(request)
            assert blocked.value.code == 'AUTHENTICATION_BUSY' and len(calls) == 1
            release.set()
            assert await asyncio.to_thread(finished.wait, 5)
            deadline = time.monotonic()+5
            while auth._verification_slots.locked() and time.monotonic()<deadline:
                await asyncio.sleep(.005)
            # Negative control: the actual finished worker returns capacity.
            with pytest.raises(WorkflowError) as invalid:
                await auth.login(request)
            assert invalid.value.code == 'INVALID_CREDENTIALS' and len(calls) == 2
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)
    asyncio.run(run())


@pytest.mark.skipif(not sys.platform.startswith('linux'),reason='Actual /proc Linux process-tree contract')
def test_rss_includes_real_child_spawned_from_nonmain_thread():
    ready = queue.Queue()
    release = threading.Event()
    def spawn():
        process = subprocess.Popen([sys.executable,'-B','-c',
            'import sys; allocation=bytearray(48*1024*1024); print("READY",flush=True); sys.stdin.read()'],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        ready.put(process)
        release.wait(15)
    owner = threading.Thread(target=spawn)
    owner.start()
    process = ready.get(timeout=5)
    try:
        assert process.stdout.readline() == b'READY\n'
        main_children = Path(f'/proc/{os.getpid()}/task/{os.getpid()}/children').read_text().split()
        thread_children = Path(f'/proc/{os.getpid()}/task/{owner.native_id}/children').read_text().split()
        assert str(process.pid) not in main_children and str(process.pid) in thread_children
        def own_rss(pid):
            return next(int(row.split()[1])*1024 for row in Path(f'/proc/{pid}/status').read_text().splitlines() if row.startswith('VmRSS:'))
        parent_rss, child_rss = own_rss(os.getpid()),own_rss(process.pid)
        assert child_rss >= 48*1024*1024
        # A narrow tolerance permits concurrent interpreter bookkeeping; the
        # former main-thread-only walk misses the entire >48 MiB child.
        assert resident_bytes(os.getpid()) >= parent_rss+child_rss-2*1024*1024
        assert resident_bytes(process.pid) >= child_rss-2*1024*1024
    finally:
        process.kill();process.communicate(timeout=5)
        release.set();owner.join(timeout=5)
        assert not owner.is_alive()


@pytest.mark.parametrize('child_state',['UNAVAILABLE','RECOVERY_PENDING'])
def test_background_inference_failure_overrides_parent_ready_health(child_state):
    provider = SimpleNamespace(model_name='synthetic',model_revision='fixed',
        health_snapshot=lambda:dict(state='READY',last_success='synthetic-success',error_code=None))
    runtime = RuntimeFactory({'taxonomy_versions':None,'taxonomy_concepts':None},semantic=provider)
    assert runtime.semantic_health()['state'] == 'READY'
    runtime.background_semantic_health = dict(state=child_state,error_code='SEMANTIC_INFERENCE_UNAVAILABLE')
    value = runtime.semantic_health()
    assert value['state'] == child_state and value['background']['error_code']=='SEMANTIC_INFERENCE_UNAVAILABLE'
    # A subsequent actual successful background observation recovers the state.
    runtime.background_semantic_health = dict(state='READY',error_code=None)
    assert runtime.semantic_health()['state']=='READY'
