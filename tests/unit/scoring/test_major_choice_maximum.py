"""A fully proved major alternative dominates only a homogeneous major OR."""
import pytest
from decimal import Decimal
from .conftest import atomic,score

@pytest.mark.parametrize('kind',['ANY_OF','OPEN_ANY_OF'])
def test_proved_major_maximum_does_not_need_unused_alternative(kind):
    result=score(atomic('known',category='education',entity_type='MAJOR',assertion='OBTAINED'),atomic('unknown',category='education',entity_type='MAJOR',status='UNKNOWN',assertion='UNKNOWN'),expression=kind)
    root=result.requirement_scores[0]
    assert root.score==Decimal('1')
    assert result.final_score==Decimal('100')
    assert root.children[1].score is None
    assert root.inputs['winning_child']=='known'
    assert root.inputs['maximum_proof']=='RESOLVED_MAJOR_ALTERNATIVE_AT_UPPER_BOUND_V1'

@pytest.mark.parametrize('kind,category,entity_type',[
    ('ALL_OF','education','MAJOR'),
    ('ANY_OF','technical','TECHNICAL_SKILL'),
    ('ANY_OF','education','DEGREE'),
])
def test_maximum_proof_does_not_expand_to_other_contracts(kind,category,entity_type):
    result=score(atomic('known',category=category,entity_type=entity_type,assertion='OBTAINED' if category=='education' else 'USED'),atomic('unknown',category=category,entity_type=entity_type,status='UNKNOWN',assertion='UNKNOWN'),expression=kind)
    assert result.final_score is None
    assert 'maximum_proof' not in result.requirement_scores[0].inputs

def test_uncertain_major_only_does_not_prove_maximum():
    result=score(atomic('partial',category='education',entity_type='MAJOR',assertion='OBTAINED',authority='GROUP',status='PARTIAL'),atomic('unknown',category='education',entity_type='MAJOR',status='UNKNOWN',assertion='UNKNOWN'),expression='ANY_OF')
    assert result.final_score is None
