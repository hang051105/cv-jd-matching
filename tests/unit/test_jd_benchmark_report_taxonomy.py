"""Post-collection export recovery must honor the actual pinned dictionary."""
import json
import pytest
from scripts.jd_benchmark.report import finalize_report

@pytest.mark.parametrize('explicit',[False,True])
def test_report_uses_pinned_taxonomy_with_legacy_default(tmp_path,explicit):
    relative='data/taxonomy_runtime/taxonomy_v4.2.1.json' if explicit else 'data/taxonomy_runtime/taxonomy_v4.2.0.json'
    path=tmp_path/'snapshot'/relative;path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'concepts':[{'canonical':'Python','entity_type':'TECHNICAL_SKILL','concept_id':'synthetic-python'}]}),encoding='utf8')
    m={'context_hash':'synthetic-context','source_fingerprint':'synthetic-source','backend':'production','taxonomy_sha256':'synthetic-sha'}
    if explicit:m['taxonomy_path']=relative
    summary={'context_hash':m['context_hash'],'source_fingerprint':m['source_fingerprint'],'collection_kind':'SYNTHETIC_POSTPROCESSING_TEST','complete':True,'modes':{'lexical':{'expected':1,'technical_status':{'SUCCESS':1},'pending':0,'gate_diagnostics':{'PASS':1}}}}
    out=tmp_path/'report';out.mkdir()
    finalize_report(tmp_path,m,out,summary,[])
    contracts=json.loads((out/'regression-confirmed-contracts.json').read_text(encoding='utf8'))
    assert contracts['cases'][0]['expected']['concept_id']=='synthetic-python'
    assert (out/'REPORT.md').exists() and (tmp_path/'latest-report.json').exists()
