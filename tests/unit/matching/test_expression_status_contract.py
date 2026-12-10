"""Categorical conjunction/alternative semantics, independent of numeric scores."""
from types import SimpleNamespace
import pytest
from app.services.matching.policy import expression_status


@pytest.mark.parametrize('kind,states,expected',[
    ('ALL_OF',['SATISFIED','SATISFIED'],'SATISFIED'),
    ('ALL_OF',['SATISFIED','PARTIAL'],'PARTIAL'),
    ('ALL_OF',['SATISFIED','MISSING'],'MISSING'),
    ('ALL_OF',['SATISFIED','UNKNOWN'],'UNKNOWN'),
    ('ALL_OF',['MISSING','UNKNOWN'],'MISSING'),
    ('ALL_OF',['PARTIAL','UNKNOWN'],'UNKNOWN'),
    ('ANY_OF',['SATISFIED','UNKNOWN'],'SATISFIED'),
    ('ANY_OF',['PARTIAL','MISSING'],'PARTIAL'),
    ('ANY_OF',['MISSING','MISSING'],'MISSING'),
    ('ANY_OF',['UNKNOWN','MISSING'],'UNKNOWN'),
    ('OPEN_ANY_OF',['PARTIAL','PARTIAL'],'PARTIAL'),
])
def test_group_reflects_children_without_upgrading_partial_identity(kind,states,expected):
    for order in [states,list(reversed(states))]:
        assert expression_status(kind,[SimpleNamespace(status=s) for s in order])[0]==expected


def test_empty_or_unrecognized_structure_is_not_accepted():
    assert expression_status('ALL_OF',[])[0]=='UNKNOWN'
    assert expression_status('AMBIGUOUS',[SimpleNamespace(status='SATISFIED')])[0]=='UNKNOWN'
