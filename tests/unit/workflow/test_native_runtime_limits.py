"""Actual Linux processes/native calls; no fake coroutine timeout claims."""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from app.services.semantic.isolated import IsolatedSemanticProvider
from app.services.processing.task_process import TaskProcessRunner,TaskProcessFailure

pytestmark=pytest.mark.skipif(not sys.platform.startswith('linux'),reason='Production native lifetime/resource contract requires Linux/Docker')


def alive(pid):
    try:
        state=Path(f'/proc/{pid}/stat').read_text().split()[2]
        return state!='Z'
    except FileNotFoundError:return False


def test_abrupt_parent_kill_stops_native_descendant(tmp_path):
    pidfile=tmp_path/'native.pid'
    child=("from app.services.process_guard import bind_parent_lifetime; bind_parent_lifetime(); "
        "import ctypes,os; from pathlib import Path; "
        f"Path({str(pidfile)!r}).write_text(str(os.getpid())); ctypes.CDLL(None).sleep(30)")
    parent=("import subprocess,sys,time; from app.services.process_guard import child_environment; "
        f"subprocess.Popen([sys.executable,'-B','-c',{child!r}],env=child_environment(),start_new_session=True); time.sleep(30)")
    process=subprocess.Popen([sys.executable,'-B','-c',parent],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    descendant=None
    try:
        deadline=time.monotonic()+10
        while not pidfile.exists() and time.monotonic()<deadline:time.sleep(.02)
        assert pidfile.exists(),'Native child never entered its work'
        descendant=int(pidfile.read_text());assert alive(descendant)
        process.kill();process.wait(timeout=3)
        deadline=time.monotonic()+3
        while alive(descendant) and time.monotonic()<deadline:time.sleep(.02)
        assert not alive(descendant)
    finally:
        if process.poll() is None:process.kill();process.wait()
        if descendant and alive(descendant):os.kill(descendant,9)


def test_semantic_native_timeout_reaps_worker_and_reports_safe_health(monkeypatch,tmp_path):
    provider=IsolatedSemanticProvider(offline=True,timeout_seconds=3)
    pidfile=tmp_path/'model.pid'
    program=("from app.services.process_guard import bind_parent_lifetime; bind_parent_lifetime(); "
        "import ctypes,os,socket; from pathlib import Path; from app.services.semantic.isolated import read_message; "
        "channel=socket.socket(fileno=int(os.environ['CVJD_SEMANTIC_FD'])); read_message(channel); "
        f"Path({str(pidfile)!r}).write_text(str(os.getpid())); ctypes.CDLL(None).sleep(30)")
    monkeypatch.setattr(provider,'_worker_command',lambda:[sys.executable,'-B','-c',program])
    assert provider.compare('private candidate text','private requirement text') is None
    assert pidfile.exists()
    assert not alive(int(pidfile.read_text()))
    health=provider.health_snapshot()
    assert health['state']=='UNAVAILABLE' and health['error_code']=='SEMANTIC_DEADLINE_EXCEEDED'
    assert 'private' not in repr(health) and provider._process is None
    provider.close()


@pytest.mark.parametrize('mode,expected',[('hang','TASK_DEADLINE_EXCEEDED'),('rss','TASK_RSS_EXCEEDED')])
def test_task_process_hard_budget_reaps_actual_native_work(monkeypatch,tmp_path,mode,expected):
    async def run():
        from app.core.api_config import APISettings
        settings=APISettings(_env_file=None,mongo_uri='mongodb://unused.invalid',mongo_db_name='synthetic',
            jwt_secret='synthetic-test-secret-at-least-32-bytes',processing_task_timeout_seconds=3 if mode=='hang' else 10,
            processing_task_max_rss_mb=64)
        runner=TaskProcessRunner(settings,SimpleNamespace(token_prefix='synthetic:'))
        pidfile=tmp_path/'task.pid'
        program=("import sys,ctypes,os,json,time; from pathlib import Path; sys.stdin.buffer.readline(); "
            f"Path({str(pidfile)!r}).write_text(str(os.getpid())); "
            "print(json.dumps({'stage':'NATIVE_WORK'}),flush=True); ")
        if mode=='hang':program+="ctypes.CDLL(None).sleep(30)"
        else:program+="chunks=[]\nfor i in range(20):\n chunks.append(bytearray(8*1024*1024)); time.sleep(.08)\ntime.sleep(30)"
        monkeypatch.setattr(runner,'_worker_command',lambda:[sys.executable,'-B','-c',program])
        record={}
        with pytest.raises(TaskProcessFailure) as failed:
            await runner.run({'kind':'CV','entity_id':'0'*24},record)
        assert failed.value.code==expected
        assert pidfile.exists() and not alive(int(pidfile.read_text()))
        assert record['stage']=='NATIVE_WORK'
        if mode=='rss':assert record['peak_rss_bytes']>64*1024*1024
    asyncio.run(run())


@pytest.mark.skipif(os.environ.get('RUN_HANDOFF_REAL_RUNTIME')!='1',reason='Opt-in real cached-model parity')
def test_real_isolated_model_preserves_native_numeric_policy_and_recovers(monkeypatch):
    from scripts.real_runtime_smoke import ROOT
    from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
    cache=str(ROOT/'.semantic-cache')
    direct=SentenceTransformerProvider(cache_dir=cache,offline=True)
    isolated=IsolatedSemanticProvider(cache_dir=cache,offline=True,timeout_seconds=120)
    try:
        query='Python programming with Docker containers'
        texts=['Python backend services and Docker','Restaurant accounting and cooking']
        expected=direct.compare(query,texts[0])
        assert expected is not None
        assert isolated.compare(query,texts[0])==pytest.approx(expected,abs=1e-7)
        assert isolated.rank_many([query],texts,cache_key=('synthetic-parity','v1'))==direct.rank_many([query],texts,cache_key=('synthetic-parity','v1'))
        assert isolated.model_revision==direct.model_revision
        assert isolated.health_snapshot()['state']=='READY'
        isolated.close()
        # A genuinely new process reloads the same cached revision/policy.
        assert isolated.compare(query,texts[0])==pytest.approx(expected,abs=1e-7)
    finally:isolated.close()
