"""Typed CV headers can expand unique pinned role initials without alias leakage."""
import asyncio,warnings
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.cv_extractor import CVExtractor


@pytest.fixture(scope='module')
def engine():
    return CVExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json'))))


@pytest.mark.parametrize('title,expected',[
    ('BA','Business Analyst'),('Senior BA','Senior Business Analyst'),('Lead BA','Lead Business Analyst'),
])
def test_dated_position_retains_seniority_and_resolves_role(engine,title,expected):
    source='Experience\n'+title+' at Example\n01/2020 - 12/2022'
    r=engine.extract(text_document(source),document_id='cv-role')
    assert len(r.employments)==1
    owner=r.employments[0].role_mention_id
    role=next(m for m in r.mentions if m.id==owner)
    assert role.surface==title and role.canonical_name==expected
    assert role.normalization_method=='ALIAS'
    assert source[role.evidence.start:role.evidence.end]==title
    assert not any(x.message.startswith('UNRESOLVED_POSITION') for x in r.review_items)
    with warnings.catch_warnings():
        warnings.simplefilter('error',UserWarning)
        serialized=r.model_dump(mode='json')
    restored=type(r).model_validate(serialized)
    assert next(m for m in restored.mentions if m.id==owner).canonical_name==expected


def test_degree_initials_are_not_an_employment_role(engine):
    r=engine.extract(text_document('Education\nBA degree at Example University\n2018 - 2021'),document_id='degree')
    assert not r.employments
    assert not any(m.canonical_name=='Business Analyst' for m in r.mentions)
