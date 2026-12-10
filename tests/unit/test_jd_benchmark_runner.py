"""Real isolated fixture controllers; no production data, model, network or business edits."""
import gzip,json,os,shutil,subprocess,sys,time
from pathlib import Path
import pytest
from scripts.jd_benchmark.snapshot import freeze,verify,ROOT
from scripts.jd_benchmark.journal import Journal,RunLock,load,sha
from scripts.jd_benchmark.report import create_report

@pytest.fixture
def factory(tmp_path):
    shadow=tmp_path/'working';(shadow/'scripts').mkdir(parents=True);(shadow/'app').mkdir();(shadow/'data_pipeline').mkdir()
    (shadow/'app/__init__.py').write_text('');(shadow/'data_pipeline/__init__.py').write_text('')
    shutil.copytree(ROOT/'scripts/jd_benchmark',shadow/'scripts/jd_benchmark',ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copyfile(ROOT/'scripts/evaluation_integrity.py',shadow/'scripts/evaluation_integrity.py')
    counter=0
    def make(cases,modes=('lexical',),deadline=.4,guard_seconds=30):
        nonlocal counter
        counter+=1;data=tmp_path/f'cases-{counter}.json';data.write_text(json.dumps(cases))
        run=tmp_path/f'run-{counter}'
        freeze(run,root=shadow,fixture_input=data,modes=modes,lexical_workers=1,semantic_workers=1,deadlines=dict(lexical=deadline,semantic=deadline),guard_seconds=guard_seconds)
        return run
    make.shadow=shadow
    return make

def cli(run,command='run',*extra,check=False):
    return subprocess.run([sys.executable,'-B','-m','scripts.jd_benchmark',command,'--run-dir',str(run),*extra],cwd=ROOT,capture_output=True,text=True,timeout=45,check=check)

def records(run):
    j=Journal(run,load(run/'manifest.json')['context_hash'])
    try:return j.scan()
    finally:j.close()

def wait_for(fn,seconds=12):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if fn():return
        time.sleep(.05)
    raise AssertionError('Condition did not arrive')

def terminate_owned(pid):
    if os.name=='nt':
        import ctypes as c
        from ctypes import wintypes as w
        k=c.WinDLL('kernel32',use_last_error=True);k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
        k.TerminateProcess.argtypes=[w.HANDLE,w.UINT];k.CloseHandle.argtypes=[w.HANDLE]
        h=k.OpenProcess(1,False,pid)
        if h:k.TerminateProcess(h,73);k.CloseHandle(h)
    else:
        import signal
        os.kill(pid,signal.SIGKILL)

def alive(pid):
    if os.name=='nt':
        import ctypes as c
        from ctypes import wintypes as w
        k=c.WinDLL('kernel32',use_last_error=True);k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
        k.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD];k.CloseHandle.argtypes=[w.HANDLE]
        h=k.OpenProcess(0x100000,False,pid)
        if not h:return False
        result=k.WaitForSingleObject(h,0);k.CloseHandle(h);return result==258
    try:
        os.kill(pid,0)
        return ') Z' not in Path(f'/proc/{pid}/stat').read_text()
    except (OSError,FileNotFoundError):return False

def test_exception_and_review_do_not_stop_other_jds(factory):
    run=factory([{'id':'bad','action':'exception'},{'id':'review','action':'review'},{'id':'good'}]);r=cli(run)
    assert r.returncode==0,r.stderr
    data,bad=records(run);assert not bad and len(data)==3
    assert data[('lexical','bad')]['result']['technical_status']=='ERROR'
    assert data[('lexical','review')]['result']['technical_status']=='SUCCESS'
    assert data[('lexical','review')]['result']['primary']=='CUSTOM_REVIEW_REQUIRED'
    assert len(list((run/'attempts').glob('*/*/*/start.json')))==3

def test_timeout_is_local_and_never_automatically_retried(factory):
    run=factory([{'id':'timeout','action':'hang'},{'id':'next'}]);r=cli(run)
    assert r.returncode==0,r.stderr
    data,_=records(run);assert data[('lexical','timeout')]['result']['error']=='JD_TIMEOUT'
    assert data[('lexical','timeout')]['attempt']==1 and data[('lexical','next')]['result']['technical_status']=='SUCCESS'

@pytest.mark.parametrize('action,expected',[('crash_once','SUCCESS'),('crash_always','ERROR')])
def test_transient_retry_is_bounded_and_keeps_both_attempts(factory,action,expected):
    run=factory([{'id':'crash','action':action},{'id':'next'}]);r=cli(run)
    assert r.returncode==0,r.stderr
    data,_=records(run);assert data[('lexical','crash')]['attempt']==2
    assert data[('lexical','crash')]['result']['technical_status']==expected
    assert len(list((run/'records/lexical').glob('*/*.json')))==3

def test_checkpoint_resume_preserves_success_and_retries_only_incomplete(factory):
    run=factory([{'id':'first'},{'id':'second','action':'delay','seconds':.1}])
    r=cli(run,'run','--stop-after','1');assert r.returncode==2,r.stderr
    first=records(run)[0][('lexical','first')];path=run/'records'/Journal.key('lexical','first')/'0001.json';before=sha(path)
    r=cli(run,'resume');assert r.returncode==0,r.stderr
    data,_=records(run);assert len(data)==2 and data[('lexical','first')]==first and sha(path)==before

def test_corrupt_detail_is_retained_and_superseded_not_silently_reused(factory):
    run=factory([{'id':'a'},{'id':'b'}]);assert cli(run).returncode==0
    old=records(run)[0][('lexical','a')];detail=run/old['detail'];detail.write_bytes(b'torn-gzip')
    assert cli(run,'resume').returncode==0
    data,bad=records(run);assert data[('lexical','a')]['attempt']==2 and data[('lexical','b')]['attempt']==1
    assert detail.read_bytes()==b'torn-gzip' and bad[0]['recovered_by_attempt']==2
    _,summary=create_report(run);assert summary['complete']

def test_orphan_staging_file_does_not_erase_or_count_as_success(factory):
    run=factory([{'id':'a'}]);j=Journal(run,load(run/'manifest.json')['context_hash'])
    folder=j.begin('lexical',{'id':'a'},1);(folder/'details/a.json.gz').write_bytes(b'partial');j.close()
    assert cli(run).returncode==0
    assert records(run)[0][('lexical','a')]['attempt']==2 and (folder/'details/a.json.gz').read_bytes()==b'partial'

def test_changed_snapshot_refuses_resume_without_touching_working_tree(factory):
    run=factory([{'id':'a'}]);target=run/'snapshot/app/__init__.py';target.chmod(0o666);target.write_text('changed=1')
    r=cli(run);assert r.returncode!=0 and 'Snapshot changed' in r.stderr
    assert not (run/'records').exists() and (factory.shadow/'app/__init__.py').read_text()==''

def test_manifest_edit_cannot_be_resumed(factory):
    run=factory([{'id':'a'}]);m=load(run/'manifest.json');m['settings']['workers']['lexical']=99
    (run/'manifest.json').write_text(json.dumps(m));r=cli(run)
    assert r.returncode!=0 and 'Manifest checksum changed' in r.stderr

def test_model_health_loss_cannot_be_claimed_as_lexical_success(factory):
    run=factory([{'id':'unavailable','action':'semantic_unavailable'},{'id':'later'}],modes=('semantic',))
    r=cli(run);assert r.returncode!=0
    data,_=records(run);assert data[('semantic','unavailable')]['result']['technical_status']=='SYSTEM_UNTRUSTED'
    assert ('semantic','later') not in data and load(run/'state.json')['state']=='SYSTEM_STOP'
    _,report=create_report(run);assert not report['complete'] and report['modes']['semantic']['pending']==2

def test_controller_lock_prevents_second_writer(factory):
    run=factory([{'id':'a'}])
    with RunLock(run):
        with pytest.raises(RuntimeError,match='Another controller'): 
            with RunLock(run):pass

def test_killed_controller_leaves_commits_and_kills_owned_worker(factory):
    run=factory([{'id':'first'},{'id':'long','action':'hold_first_attempt'}],deadline=60)
    process=subprocess.Popen([sys.executable,'-B','-m','scripts.jd_benchmark','run','--run-dir',str(run)],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        wait_for(lambda:len(list((run/'records').glob('*/*/*.json')))==1)
        wait_for(lambda:len(list((run/'attempts').glob('*/*/*/start.json')))==2)
        events=[json.loads(line) for p in (run/'events').glob('*.jsonl') for line in p.read_text().splitlines()]
        worker=next(e['pid'] for e in events if e['kind']=='WORKER_READY');controller=load(run/'state.json')['pid']
        first=next((run/'records').glob('*/*/*.json'));before=sha(first)
        terminate_owned(controller);process.wait(timeout=15);wait_for(lambda:not alive(worker))
        r=cli(run,'resume');assert r.returncode==0,r.stderr
        assert sha(first)==before and len(records(run)[0])==2
    finally:
        if process.poll() is None:
            if (run/'state.json').exists():terminate_owned(load(run/'state.json')['pid'])
            process.wait(timeout=15)

def test_report_does_not_invent_gold_from_previous_pass(factory):
    run=factory([{'id':'a','action':'review'}]);assert cli(run).returncode==0
    out,report=create_report(run);assert report['quality_accuracy']=='NOT_MEASURED_NO_INDEPENDENT_GOLD'
    assert load(out/'regression-confirmed-contracts.json')['cases']==[]
    assert report['handoff']=='AWAIT_BUSINESS_FIX_APPROVAL'

def test_working_tree_drift_does_not_change_snapshot_or_stop_collection(factory):
    run=factory([{'id':'a','action':'delay','seconds':.4}],deadline=2,guard_seconds=.1)
    (factory.shadow/'app/__init__.py').write_text('working_edit=1')
    r=cli(run);assert r.returncode==0,r.stderr
    events=[json.loads(line) for path in (run/'events').glob('*.jsonl') for line in path.read_text().splitlines()]
    assert any(e['kind']=='WORKING_TREE_DRIFT_SNAPSHOT_UNCHANGED' for e in events)
    assert (run/'snapshot/app/__init__.py').read_text()==''

def test_snapshot_drift_during_execution_stops_and_keeps_evidence(factory):
    run=factory([{'id':'a','action':'hold_first_attempt'}],deadline=60,guard_seconds=.1)
    process=subprocess.Popen([sys.executable,'-B','-m','scripts.jd_benchmark','run','--run-dir',str(run)],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
    try:
        wait_for(lambda:len(list((run/'attempts').glob('*/*/*/start.json')))==1)
        path=run/'snapshot/app/__init__.py';path.chmod(0o666);path.write_text('bad_drift=1')
        _,err=process.communicate(timeout=15)
        assert process.returncode!=0 and 'Snapshot changed' in err
        assert load(run/'state.json')['state']=='SYSTEM_STOP' and (run/'integrity-violation.json').exists()
        assert (run/'attempts').exists() and path.read_text()=='bad_drift=1'
    finally:
        if process.poll() is None:terminate_owned(load(run/'state.json')['pid']);process.wait(timeout=15)

def test_torn_event_line_is_retained_without_reprocessing_committed_success(factory):
    run=factory([{'id':'a'}]);assert cli(run).returncode==0
    path=run/'events/torn.jsonl';path.write_text('{"unfinished":')
    assert cli(run,'resume').returncode==0
    assert records(run)[0][('lexical','a')]['attempt']==1 and path.read_text()=='{"unfinished":'
    _,summary=create_report(run);assert summary['complete'] and summary['event_corruptions_preserved']

def test_wrong_context_commit_is_not_reused(factory):
    run=factory([{'id':'a'}]);assert cli(run).returncode==0
    path=next((run/'records').glob('*/*/*.json'));value=load(path);value['context_hash']='different'
    path.write_text(json.dumps(value));r=cli(run,'resume')
    assert r.returncode!=0 and 'another frozen context' in r.stderr

def test_package_inventory_preserves_installed_versions():
    from importlib import metadata
    from scripts.jd_benchmark.snapshot import packages
    values=packages()
    for name in ('pydantic','numpy','torch','pytest'):
        assert values[name]==metadata.version(name)

def test_snapshot_never_copies_environment_secret_files(factory):
    (factory.shadow/'app/.env').write_text('PRIVATE_TOKEN=fixture-secret')
    (factory.shadow/'scripts/.env.local').write_text('PRIVATE_TOKEN=other-fixture-secret')
    run=factory([{'id':'a'}])
    assert not list((run/'snapshot').glob('**/.env*'))
    assert not any('.env' in p for p in load(run/'manifest.json')['snapshot_hashes'])
