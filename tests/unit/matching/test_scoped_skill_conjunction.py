"""Complete dated skill-duration branches can establish their conjunction."""
import asyncio
from datetime import date
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.4.json')))


@pytest.mark.parametrize('dated',[True,False])
def test_skill_duration_conjunction_keeps_date_requirement(runtime,dated):
    jd=JDExtractor(runtime).extract(text_document('Requirements:\n2 years Python and 3 years SQL'),document_id='jd')
    cv=CVExtractor(runtime).extract(text_document('Experience\nSoftware Engineer at Example\n'
        +('01/2020 - 12/2022\n' if dated else '')+'Used Python and SQL for data analysis.'),document_id='cv')
    result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    group=next(m for m in result.requirement_matches if m.children)
    assert len(group.children)==2
    assert {m.status for m in group.children}==({'SATISFIED'} if dated else {'PARTIAL'})
    assert group.status==('SATISFIED' if dated else 'PARTIAL')


def test_unscoped_all_of_status_reflects_proven_children(runtime):
    jd=JDExtractor(runtime).extract(text_document('Requirements:\nPython and SQL'),document_id='jd')
    cv=CVExtractor(runtime).extract(text_document('Skills\nPython and SQL'),document_id='cv')
    result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    group=next(m for m in result.requirement_matches if m.children)
    assert all(child.status=='SATISFIED' for child in group.children)
    assert group.status=='SATISFIED'
