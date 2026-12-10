"""B11 EVAL-01–08 offline regressions, never benchmark labels or inference."""
import copy
import csv
import json
import subprocess
import sys
from pathlib import Path
import pytest
from scripts import evaluation_integrity as integrity

@pytest.mark.parametrize('name', ['scripts/rapid_thesis_evaluation.py','scripts/automatic_ranking_evaluation.py',
    'scripts/metrics.py','data_pipeline/corpus_text.py','app/services/taxonomy_normalization.py',
    'data/reference/language_conversion_v1.json','requirements.txt'])
def test_eval01_eval02_transitive_fingerprint(tmp_path,name):
    target=tmp_path/name
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text('before',encoding='utf-8')
    before=integrity.source_fingerprint(tmp_path)[0]
    target.write_text('after',encoding='utf-8')
    assert integrity.source_fingerprint(tmp_path)[0] != before

@pytest.mark.parametrize('key', ['reference_date','scoring_config','embedding_revision','source_hashes','versions'])
def test_eval02_context_edits_fail_explicitly(key):
    manifest=integrity.seal_manifest({'reference_date':'2026-10-22','scoring_config':{},'embedding_revision':'local',
        'source_hashes':{'source':'hash'},'versions':{'extractor':'new'}})
    manifest[key]='changed'
    with pytest.raises(ValueError,match='context changed'):
        integrity.verify_manifest(manifest)


def test_eval02_guards_survive_optimized_python():
    code="from scripts.evaluation_integrity import require; require(False,'optimized guard')"
    result=subprocess.run([sys.executable,'-O','-c',code],capture_output=True,text=True,check=False)
    assert result.returncode != 0 and 'optimized guard' in result.stderr


def test_eval03_checksum_context_and_origin_no_relabel():
    payload={'jd':{'extractor_version':'old'},'candidates':[{'id':'a','matching':{'jd_extractor_version':'old'}}]}
    origin={'implementation':'hash','candidate_hashes':{'a':'rawhash'}}
    envelope=integrity.seal_cache(payload,origin)
    assert integrity.verify_cache(envelope,origin) == payload
    assert envelope['payload']['jd']['extractor_version']=='old'
    edited=copy.deepcopy(envelope)
    edited['payload']['candidates'][0]['matching']['jd_extractor_version']='new'
    with pytest.raises(ValueError,match='checksum'):
        integrity.verify_cache(edited,origin)
    with pytest.raises(ValueError,match='context/source'):
        integrity.verify_cache(envelope,{**origin,'implementation':'new'})
    with pytest.raises(ValueError,match='Legacy'):
        integrity.verify_cache(payload,origin)


def test_eval04_fresh_defaults_and_legacy_manifests():
    from scripts import rjdb_experiment as rj, rapid_thesis_evaluation as rapid, automatic_ranking_evaluation as automatic
    assert all('basic-' in str(value) for value in (rj.DEFAULT_RUN,rapid.OUT,automatic.OUT))
    assert automatic.REUSE == []
    with pytest.raises(ValueError,match='Legacy'):
        integrity.verify_manifest({'code_fingerprint':'old'})


def test_eval05_eval06_report_same_headline_ids_csv_json(tmp_path,monkeypatch):
    from scripts import rapid_thesis_evaluation as rapid
    def candidate(i,label,status='success'):
        return {'id':i,'label':label,'score':str(label) if status=='success' else None,'keys':[str(label)],'status':status}
    data={}
    for method in ['tfidf','minilm','full','lexical']:
        rows=[]
        for dataset in ['multiview','rjdb']:
            for idx in [1,2]:
                valid=method in ('tfidf','minilm') or idx==1
                rows.append({'dataset':dataset,'id':dataset+str(idx),'scope':'PASS','rankable':valid,'query_seconds':1,
                    'candidates':[candidate('a',1),candidate('b',0,'success' if valid else 'error')]})
        data[method]=rows
    monkeypatch.setattr(rapid,'OUT',tmp_path)
    monkeypatch.setattr(rapid,'freeze',lambda:{'selection':{d:[d+'1',d+'2'] for d in ['multiview','rjdb']}})
    monkeypatch.setattr(rapid,'records',lambda method:data[method])
    monkeypatch.setattr(rapid,'summarize',lambda rows:{'queries':len(rows),**{k:{'mean':sum(r[k] for r in rows)/len(rows) if rows else None} for k in ['ndcg5','ndcg10','p5','map','mrr','pairwise']}})
    rapid.report()
    results=json.loads((tmp_path/'ranking-metrics.json').read_text(encoding='utf-8'))
    table=list(csv.DictReader((tmp_path/'ranking-table.csv').open(encoding='utf-8-sig')))
    assert len(table)==7
    for row in table:
        value=results[row['dataset']+'-'+row['method']]
        assert value['headline_query_ids']==[row['dataset']+'1']
        assert int(row['headline_queries'])==value['headline']['queries']==1
        assert float(row['NDCG@5'])==value['headline']['ndcg5']['mean']
    assert results['multiview-tfidf']['eligible_queries']==2
    assert results['multiview-full']['eligible_queries']==1
    assert not rapid.eligible(data['full'][1])
    altered=copy.deepcopy(data)
    altered['full'][0]['candidates'].pop()
    with pytest.raises(ValueError,match='candidate pools'):
        integrity.comparable_pools({method:{r['id']:r for r in rows} for method,rows in altered.items()},['multiview1'])


def test_eval07_raw_canonicalization_parity():
    from app.services.document_parser import DocumentParserService
    text='Skills\r\nPython\u00a0 Docker\r\n'
    actual=integrity.text_document(text)
    expected=DocumentParserService().parse_text(text).document
    assert actual.model_dump()==expected.model_dump()


def test_eval01_no_optimization_sensitive_assert_in_runners():
    import ast
    for name in ['rjdb_experiment','rapid_thesis_evaluation','automatic_ranking_evaluation']:
        tree=ast.parse(Path('scripts',name+'.py').read_text(encoding='utf-8'))
        assert not any(isinstance(node,ast.Assert) for node in ast.walk(tree))
