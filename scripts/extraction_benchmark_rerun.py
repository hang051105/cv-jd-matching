"""Stage dev first, then resume full extraction benchmarks on frozen code."""
import argparse
from types import SimpleNamespace
from scripts import skillspan_experiment as skill
from scripts import green_dotin_experiment as gd
from scripts.rjdb_experiment import ROOT,write_new,file_hash

SKILL=ROOT/'artifacts/skillspan-extraction-fix-20261016'
GREEN=ROOT/'artifacts/green-dotin-extraction-fix-20261016'


def main():
    p=argparse.ArgumentParser()
    p.add_argument('command',choices=['prepare','run','report'])
    p.add_argument('--phase',choices=['dev','all'],default='all')
    p.add_argument('--method',choices=['lexical','semantic'],default='semantic')
    a=p.parse_args()
    sa=SimpleNamespace(run=SKILL,taxonomy=gd.TAXONOMY,method=a.method)
    ga=SimpleNamespace(run=GREEN,method=a.method)
    SKILL.mkdir(exist_ok=True);GREEN.mkdir(exist_ok=True)
    if a.command=='prepare':
        skill.prepare(sa);gd.prepare(ga)
        for folder in (SKILL,GREEN):
            write_new(folder/'execution-plan.json',{'wrapper_sha256':file_hash(__file__),
                'phases':['dev','all'],'note':'Dev phase suppresses only test loading; all resumes completed dev and runs full test. No extraction changes.'})
    elif a.command=='run':
        assert all(__import__('json').loads((folder/'execution-plan.json').read_text())['wrapper_sha256']==file_hash(__file__) for folder in (SKILL,GREEN))
        original_skill,original_green,original_dotin=skill.load,gd.green,gd.dotin
        try:
            if a.phase=='dev':
                skill.load=lambda split:[] if split=='test' else original_skill(split)
                gd.green=lambda split:[] if split=='test' else original_green(split)
                gd.dotin=lambda split:[] if split=='test' else original_dotin(split)
            skill.run(sa);gd.run(ga)
        finally:
            skill.load,gd.green,gd.dotin=original_skill,original_green,original_dotin
    else:
        skill.report(sa);gd.report(ga)


if __name__=='__main__':main()
