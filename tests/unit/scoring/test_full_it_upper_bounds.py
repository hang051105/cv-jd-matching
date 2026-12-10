"""FULL-10 user-approved hard caps, exact/incomplete duration boundaries."""
from decimal import Decimal
import pytest
from .conftest import atomic,temporal,score

@pytest.mark.parametrize('months,comparator,lower,upper,expected',[
 (0,'BETWEEN',0,5,1),(60,'BETWEEN',0,5,1),(61,'BETWEEN',0,5,0),
 (0,'GTE',0,None,1),(11,'LT',1,None,1),(12,'LT',1,None,0),
 (12,'LTE',1,None,1),(13,'LTE',1,None,0),(60,'LT',1,None,0),
 (18,'BETWEEN',3,5,Decimal('.5'))])
def test_full10_hard_cap(months,comparator,lower,upper,expected):
 r=score(atomic(category='experience',temporal=temporal(months,comparator,lower,upper))).requirement_scores[0]
 assert r.score==expected
 assert r.inputs['source_constraint']['value']==lower

@pytest.mark.parametrize('months,expected',[(6,None),(60,Decimal(0))])
def test_full10_incomplete_total_cannot_prove_under_cap(months,expected):
 r=score(atomic(category='experience',temporal=temporal(months,'LT',1,complete=False))).requirement_scores[0]
 assert r.score==expected
 assert ('EXPERIENCE_UPPER_BOUND_NOT_VERIFIED' if expected is None else 'EXPERIENCE_UPPER_BOUND_EXCEEDED') in r.diagnostics
