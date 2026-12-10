"""PERF-01/02 bounded synthetic instrumentation; no latency targets."""
import asyncio
import math
import pytest
from scripts.synthetic_workflow_measurement import fixture,measure
from scripts.evaluation_integrity import overlap_audit
from app.models.matching_result import MatchingResult
from app.services.ranking.pool import project_pool


def test_measurement_executes_real_pool_and_rerank_with_repeatable_calls():
    value=asyncio.run(measure(sizes=(1,10,30),repeats=2))
    assert value['protocol']=='SYNTHETIC_IN_MEMORY_WORKFLOW_V1'
    for case in value['cases']:
        assert case['calls_repeatable'] and case['repeats']==2
        assert case['projection_logical_calls']['matching:one']==case['candidates']
        assert case['rerank_with_guard_logical_calls']['transition:MatchingResult']==case['candidates']
        for field in ['projection_ms','rerank_guard_hold_ms']:
            assert math.isfinite(case[field]['median']) and case[field]['median']>0
            assert case[field]['p95_nearest_rank']>=case[field]['median']
        assert case['rerank_tracemalloc_peak_bytes']['max']>0
    assert any('not process RSS' in text for text in value['limits'])


def test_measurement_fixture_does_not_bypass_runtime_consistency_guard():
    async def run():
        env=fixture(3)
        row=env.repo.rows[MatchingResult,'result-1']
        row.cv_extractor_version='old'
        row.matching_snapshot['cv_extractor_version']='old'
        row.scoring_snapshot['cv_extractor_version']='old'
        entries,_,unranked,_,counts=await project_pool(env.repo,env.matching,env.job,env.context)
        # Result provenance now disagrees with its retained extraction source.
        assert len(entries)==2 and counts=={'total':3,'ranked':2,'unranked':1,'ranked_with_latest_issue':0,'by_state':{'RECOVERY_REQUIRED':1}}
        assert unranked[0]['state']=='RECOVERY_REQUIRED'
    asyncio.run(run())

@pytest.mark.parametrize('sizes,repeats', [((0,),1),((101,),1),((1,),0)])
def test_measurement_bounds(sizes,repeats):
    with pytest.raises(ValueError,match='Synthetic bounds'):
        asyncio.run(measure(sizes=sizes,repeats=repeats))


def test_eval08_overlap_helper_reports_exact_near_and_negative_control():
    common='Python Docker SQL AWS Azure Kafka Redis PostgreSQL Kubernetes Java React Vue Angular'
    result=overlap_audit({'train':common},{'exact':'  '+common.upper()+'  ','near':common+' Git','negative':'Accounting payroll financial auditing taxation'},threshold=.8)
    assert result['exact']==[{'left_id':'train','right_id':'exact'}]
    assert [row['right_id'] for row in result['near']]==['near']
    assert result['truncated'] is False
    assert 'text' not in str(result)
    incomplete=overlap_audit({'a':'one','b':'two'},{'c':'three','d':'four'},max_comparisons=1)
    assert incomplete['truncated'] and incomplete['comparisons']==1
    with pytest.raises(ValueError,match='raw text'):
        overlap_audit({'id':{'label':1}},{'other':'text'})
