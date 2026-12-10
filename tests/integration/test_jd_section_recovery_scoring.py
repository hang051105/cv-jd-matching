"""Section recovery must flow through validation and CV matching/scoring."""
import asyncio
from pathlib import Path
from datetime import date
from decimal import Decimal
import pytest
from app.services.document_parser.text_parser import parse_text
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.remaining_jd_audit import primary_gate

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('skill,expected',[('Python','SATISFIED'),('React','MISSING')])
def test_recovered_requirement_is_scored_but_duty_is_not(runtime,skill,expected):
    text='Phát triển sản phẩm React.\n\nCó tối thiểu 2 năm kinh nghiệm.\nThành thạo Python.\n\nĐược đào tạo tiếng Nhật miễn phí.'
    doc=parse_text(text).document;jd=JDExtractor(runtime).extract(doc,document_id='jd')
    assert primary_gate(jd,doc.canonical_text)=='PASS'
    cvsource='Experience\nSoftware Engineer at Example\n01/2020 - 12/2021\nUsed '+skill+' for development.'
    cv=CVExtractor(runtime).extract(parse_text(cvsource).document,document_id='cv')
    result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
    def leaves(nodes):return [x for n in nodes for x in (leaves(n.children) if n.children else [n])]
    matches=leaves(result.requirement_matches)
    am={a.id:a for a in jd.requirement_atoms};mm={m.id:m for m in jd.mentions}
    python=next(x for x in matches if x.requirement_id in am and any(mm[i].surface=='Python' for i in am[x.requirement_id].mention_ids))
    assert python.status==expected
    scored=ScoringEngine().score(result,ScoringConfig(),config_version='section-recovery',jd_metadata=jd)
    if expected=='SATISFIED':assert scored.final_score==Decimal('100')
    else:assert scored.final_score is not None and scored.final_score<Decimal('100')
    assert primary_gate(jd,doc.canonical_text)=='PASS'
