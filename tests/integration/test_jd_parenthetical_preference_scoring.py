"""Preferred skill cannot replace a missing mandatory skill under approved policy."""
import asyncio
from pathlib import Path
from datetime import date
from decimal import Decimal
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from scripts.remaining_jd_audit import primary_gate

@pytest.fixture(scope='module')
def runtime():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('skills,complete',[
 ('TypeScript, HTML, CSS, TailwindCSS',True),
 ('TypeScript, HTML, CSS',True),
 ('TypeScript, HTML, TailwindCSS',False),
 ('TypeScript, CSS, TailwindCSS',False),
])
def test_preferred_tailwind_does_not_replace_required_skill(runtime,skills,complete):
 text='Thành thạo TypeScript, HTML, CSS (hoặc TailwindCSS là một lợi thế).'
 jd=JDExtractor(runtime).extract(text_document(text),document_id='jd-pref',input_context='REQUIREMENTS')
 assert primary_gate(jd,text)=='PASS'
 cv=CVExtractor(runtime).extract(text_document('Skills\n'+skills),document_id='cv-pref')
 matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,29))
 required=next(c for c in jd.requirement_clauses if c.requiredness=='REQUIRED')
 index=jd.requirement_clauses.index(required)
 assert (matched.requirement_matches[index].status=='SATISFIED') is complete
 scored=ScoringEngine().score(matched,ScoringConfig(),config_version='separate-preference',jd_metadata=jd)
 if complete:assert scored.required_score==Decimal('85')
 else:assert scored.required_score is not None and scored.required_score<Decimal('85')
 assert primary_gate(jd,text)=='PASS'
