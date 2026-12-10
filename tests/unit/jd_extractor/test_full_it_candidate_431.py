"""Repository release behavior plus lossless historical 4.3 migration checks."""
import asyncio,json
from datetime import date
from pathlib import Path
from tests.campaign_fixtures import CURRENT_TAXONOMY, source_input, historical_release
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.jobs.review_validation import validate_scoring_requirements
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
@pytest.fixture(scope='module')
def taxonomy_431():return asyncio.run(taxonomy_from(CURRENT_TAXONOMY))

def test_full03_real_three_role_duration_choices_score_in_scope(taxonomy_431):
 sid='vietjobs-2e42e7188c5e9f7e0f9317ef';row=source_input('test_full_it_candidate_431',sid)
 jd=JDExtractor(taxonomy_431).extract(text_document(row['text']),document_id=sid,input_context=row['input_context']);clause=jd.requirement_clauses[0]
 assert clause.expression.type=='ANY_OF'
 ids={c.atom_id for c in clause.expression.children};atoms=[a for a in jd.requirement_atoms if a.id in ids]
 assert len(atoms)==3
 assert all(a.experience_constraint.role_mention_id and a.experience_constraint.duration.value==2 and not a.unsupported_scope for a in atoms)
 isolated=jd.model_copy(update={'requirement_clauses':[clause],'requirement_atoms':atoms,'requirement_tree':clause.expression})
 validate_scoring_requirements(isolated)
 scores=[]
 for title in ['Site Reliability Engineer','Accountant']:
  cv=CVExtractor(taxonomy_431).extract(text_document(f'Work Experience\n{title} at Acme\n01/2021 - 01/2026\nResponsibilities\nManaged services.'),document_id='cv')
  matches=MatchingEngine(taxonomy_431).match(isolated,cv,reference_date=date(2026,10,23));scores.append(ScoringEngine().score(matches,ScoringConfig(),config_version='431-test',jd_metadata=isolated).requirement_scores[0].score)
 assert scores[0]==1
 assert scores[1]!=1

@pytest.mark.parametrize('title',['Senior System Engineer','Embedded System Engineer','Edge System Engineer','System Administrator'])
def test_plain_system_engineer_alias_preserves_specialty(taxonomy_431,title):
 jd=JDExtractor(taxonomy_431).extract(text_document('At least 2 years experience as '+title),document_id='jd',input_context='REQUIREMENTS')
 roles=[m for m in jd.mentions if m.entity_type=='ROLE'];assert roles
 assert all(m.canonical_name!='Systems Engineer' for m in roles)

def test_candidate_431_exactly_two_aliases_no_new_id():
 from data_pipeline.taxonomy_release_validation import validate_artifact
 base=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json').read_text(encoding='utf8'));v=historical_release('4.3.1');validate_artifact(v)
 assert [c['concept_id'] for c in base['concepts']]==[c['concept_id'] for c in v['concepts']]
 assert v['alias_count']==base['alias_count']+2

def test_final_candidate_withholds_context_sensitive_major_alias():
 from data_pipeline.taxonomy_release_validation import validate_artifact
 base=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json').read_text(encoding='utf8'));v=historical_release('4.3.2');validate_artifact(v)
 assert v['alias_count']==base['alias_count']+1
 assert not any('Information Technology' in c['aliases'] for c in v['concepts'] if c['entity_type']=='MAJOR')
