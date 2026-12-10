"""Actual default activation and pinned versions in a synthetic Mongo database."""
import asyncio,json
from pathlib import Path
from datetime import date
import pytest
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
from app.services.taxonomy_service import TaxonomyService
from tests.integration.test_persistence import isolated_db
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig

def test_candidate_default_activation_and_source_scoring_preserves_old_pins(mongo_uri):
 async def run():
  async with isolated_db(mongo_uri) as db:
   root=Path(__file__).resolve().parents[2]
   old=json.loads((root/'data/taxonomy_runtime/taxonomy_v4.2.10.json').read_text(encoding='utf8'))
   new=json.loads((root/'data/taxonomy_runtime/taxonomy_v4.2.11.json').read_text(encoding='utf8'))
   repo=TaxonomyLifecycleRepository(db);await repo.ensure_indexes();await repo.import_artifact(old,publish=True)
   await db.jobs.insert_one({'_id':'synthetic-pinned-job','taxonomy_version':'4.2.10'})
   pinned=TaxonomyService(repo);await pinned.refresh('4.2.10')
   from scripts.activate_reviewed_taxonomy import activate
   plan=await activate(db,new,'4.2.10')
   assert plan['status']=='PREFLIGHT_PASSED' and not plan['executed']
   assert await repo.default_version()=='4.2.10'
   applied=await activate(db,new,'4.2.10',execute=True)
   assert applied['old_pins_preserved'] and applied['executed']
   runtime=TaxonomyService(repo);await runtime.refresh()
   assert runtime.version=='4.2.11'
   assert (await db.jobs.find_one({'_id':'synthetic-pinned-job'}))['taxonomy_version']=='4.2.10'
   assert await repo.verify(old)
   for jdtext,cvtext,expected in [
    ('Use data analysis software.','Skills\nMatplotlib',85),
    ('Use financial software.','Skills\nOracle Hyperion Planning',85),
    ('Đại học hoặc 5 năm kinh nghiệm làm việc.','Education\nGraduated Bachelor degree',100),
    ('University degree or equivalent experience.','Experience\nEngineer at A\n01/2020 - 12/2020',100),
   ]:
    jd=JDExtractor(runtime).extract(text_document(jdtext),document_id='jd',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document(cvtext),document_id='cv')
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    score=ScoringEngine().score(matched,ScoringConfig(),config_version='synthetic-release',jd_metadata=jd)
    assert score.final_score==expected,(jdtext,score.model_dump(mode='json'))
   await repo.set_default('4.2.10')
   restored=TaxonomyService(repo);await restored.refresh();assert restored.version=='4.2.10'
 asyncio.run(run())
