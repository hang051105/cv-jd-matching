"""Distinct policies on the same evidence need distinct, deterministic review IDs."""
import asyncio
from pathlib import Path
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.jobs.review_validation import validate_interpretation
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.fixture(scope='module')
def engine():return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json'))))

@pytest.mark.parametrize('text',[
 'Có ít nhất 2 năm kinh nghiệm trong lĩnh vực IT HelpDesk/Support, nắm vững kiến thức CNTT.',
 'Có kinh nghiệm ít nhất 2 năm ở lĩnh vực IT HelpDesk/Support, nắm vững kiến thức về CNTT.',
])
def test_overlapping_metadata_policies_keep_both_records_with_unique_ids(engine,text):
 doc=text_document(text)
 r=engine.extract(doc,document_id='overlap',input_context='REQUIREMENTS')
 validate_interpretation(r,'overlap',doc.canonical_text)
 assert len({i.id for i in r.review_items})==len(r.review_items)
 group=[i for i in r.review_items if i.details.get('policy') in ('DOMAIN_KNOWLEDGE_NOT_SCORED_V1','GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1')]
 assert {i.details['policy'] for i in group}=={'DOMAIN_KNOWLEDGE_NOT_SCORED_V1','GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1'}
 assert len({i.id for i in group})==2
 assert len({(i.details['evidence']['start'],i.details['evidence']['end']) for i in group})==1
 assert all(not i.mandatory and i.resolved for i in group)
 assert engine.extract(doc,document_id='overlap',input_context='REQUIREMENTS').model_dump(mode='json')==r.model_dump(mode='json')


def test_single_metadata_policy_keeps_required_python(engine):
 text='Requirements\nPython\nCó kiến thức CNTT.'
 r=engine.extract(text_document(text),document_id='single')
 validate_interpretation(r,'single',text)
 assert len({i.id for i in r.review_items})==len(r.review_items)
 assert len([i for i in r.review_items if i.details.get('policy')=='GENERAL_IT_KNOWLEDGE_NOT_SCORED_V1'])==1
 assert any(m.surface=='Python' for m in r.mentions)
