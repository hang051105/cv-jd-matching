"""CLI entrypoint. run/resume re-execute the frozen harness, never the working tree."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from .snapshot import ROOT,freeze,inventory,bootstrap_verify
from .journal import atomic,load

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['inventory','freeze','run','resume','execute','report','compare'])
    p.add_argument('--run-dir',type=Path);p.add_argument('--from-run',type=Path);p.add_argument('--output',type=Path);p.add_argument('--before',type=Path);p.add_argument('--after',type=Path)
    p.add_argument('--modes',nargs='+',choices=['lexical','semantic'],default=['lexical','semantic']);p.add_argument('--lexical-workers',type=int,default=4);p.add_argument('--semantic-workers',type=int,default=2)
    p.add_argument('--fixture-input',type=Path);p.add_argument('--stop-after',type=int)
    p.add_argument('--taxonomy',type=Path,help='Explicit local candidate artifact to pin; default remains taxonomy 4.2.0')
    a=p.parse_args()
    if a.command=='inventory':
        value=inventory()
        if a.output:atomic(a.output,value)
        print(json.dumps(value,ensure_ascii=False));return 0
    if a.command=='freeze':
        if not a.run_dir or not (a.from_run or a.fixture_input):p.error('freeze needs --run-dir and --from-run (or explicit test fixture)')
        if min(a.lexical_workers,a.semantic_workers)<1:p.error('Worker counts must be positive')
        print(json.dumps(freeze(a.run_dir,a.from_run,fixture_input=a.fixture_input,modes=a.modes,lexical_workers=a.lexical_workers,semantic_workers=a.semantic_workers,taxonomy_path=a.taxonomy),ensure_ascii=False));return 0
    if a.command in ('run','resume'):
        run=a.run_dir.resolve();bootstrap_verify(run)
        if a.command=='run' and (run/'state.json').exists():p.error('Run already started; use resume')
        command=[sys.executable,'-B','-m','scripts.jd_benchmark','execute','--run-dir',str(run)]
        if a.stop_after is not None:command+=['--stop-after',str(a.stop_after)]
        env={**os.environ,'PYTHONPATH':str(run/'snapshot'),'PYTHONDONTWRITEBYTECODE':'1','PYTHONUTF8':'1','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','OMP_NUM_THREADS':'1','MKL_NUM_THREADS':'1'}
        return subprocess.call(command,cwd=run/'snapshot',env=env)
    if a.command=='execute':
        run=a.run_dir.resolve()
        if ROOT.resolve()!=(run/'snapshot').resolve():raise RuntimeError('Controller must execute from frozen snapshot')
        from .supervisor import execute
        return execute(run,stop_after=a.stop_after)
    if a.command=='report':
        from .report import create_report
        out,summary=create_report(a.run_dir);print(json.dumps(dict(report=str(out),summary=summary),ensure_ascii=False));return 0
    if a.command=='compare':
        from .report import compare
        if not a.output:p.error('compare requires --output')
        if a.output.exists():raise FileExistsError('Never overwrite a prior comparison')
        atomic(a.output,compare(a.before,a.after));return 0

if __name__=='__main__':raise SystemExit(main())
