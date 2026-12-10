import math
import pytest
from scripts.rapid_thesis_evaluation import ranking_metrics,flatten

def candidates(values):return [{'id':str(i),'label':label,'keys':[score]} for i,(label,score) in enumerate(values)]

def test_perfect_and_reversed_two_candidate_ranking():
 good=ranking_metrics(candidates([(1,1),(0,0)]))
 bad=ranking_metrics(candidates([(1,0),(0,1)]))
 assert good['ndcg5']==good['mrr']==good['map']==good['pairwise']==1
 assert bad['ndcg5']==pytest.approx(1/math.log2(3))
 assert bad['mrr']==bad['map']==.5 and bad['pairwise']==0

def test_ties_are_expected_values_not_source_order_or_label_order():
 a=ranking_metrics(candidates([(1,0),(0,0)]))
 b=ranking_metrics(candidates([(0,0),(1,0)]))
 assert a==b
 assert a['pairwise']==.5 and a['mrr']==a['map']==.75
 assert a['ndcg5']==pytest.approx((1+1/math.log2(3))/2)

def test_mixed_tie_block_average_precision_and_mrr():
 r=ranking_metrics(candidates([(0,2),(1,1),(1,1),(0,1)]))
 # Exact average across all three placements of the one negative in tie block.
 expected_map=sum([(1/2+2/3)/2,(1/2+2/4)/2,(1/3+2/4)/2])/3
 expected_mrr=(1/2+1/2+1/3)/3
 assert r['map']==pytest.approx(expected_map)
 assert r['mrr']==pytest.approx(expected_mrr)

def test_missing_source_fields_do_not_inject_none_or_python_repr():
 assert flatten(None)==flatten('None')==flatten('[]')==''
 assert flatten(['Python','Java'])=='Python\nJava'

def test_no_relevant_candidates_is_undefined_not_perfect():
 assert ranking_metrics(candidates([(0,1),(0,0)]))['ndcg5'] is None
