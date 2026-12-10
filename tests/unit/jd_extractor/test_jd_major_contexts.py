"""Real five-source major regressions and independent industry controls."""
import asyncio
from tests.campaign_fixtures import CURRENT_TAXONOMY, historical_release, major_source_rows
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.jd_extractor.mentions import _major_context
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

# Compact source rows; collection reads no campaign ledger.
ROWS=major_source_rows()

@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(CURRENT_TAXONOMY)))

@pytest.mark.parametrize('row',ROWS,ids=[r['id'] for r in ROWS])
def test_five_real_major_contexts(engine,row):
    text=row['input']['text']
    end=text.index('Information Technology')+len('Information Technology')
    assert _major_context(text,end)
    jd=engine.extract(text_document(text),document_id=row['id'],input_context=row['input']['input_context'])
    hits=[m for m in jd.mentions if m.surface=='Information Technology']
    assert hits
    assert all(m.entity_type=='MAJOR' and m.concept_id for m in hits)

@pytest.mark.parametrize('text',[
    'Experience in Information Technology industry.',
    'Knowledge of Information Technology services.',
    'Bachelor degree required. Experience in Information Technology industry.',
    'A degree in Economics. Knowledge of Information Technology industry.',
    'A degree in Economics\nExperience in Information Technology industry.',
    'Major customers work in Information Technology industry.',
])
def test_industry_not_academic_major(engine,text):
    end=text.index('Information Technology')+len('Information Technology')
    assert not _major_context(text,end)
    jd=engine.extract(text_document(text),document_id='industry-control',input_context='REQUIREMENTS')
    assert not any(m.surface=='Information Technology' and m.entity_type=='MAJOR' for m in jd.mentions)

def test_candidate_preserves_ids_and_only_adds_major_alias():
    from data_pipeline.taxonomy_release_validation import validate_artifact
    base=historical_release('4.3.2')
    candidate=historical_release('4.4.0')
    validate_artifact(candidate)
    assert candidate['version']=='4.4.0'
    b={c['concept_id']:c for c in base['concepts']};c={x['concept_id']:x for x in candidate['concepts']}
    assert b.keys()==c.keys()
    changed=[k for k in b if b[k]!=c[k]]
    assert len(changed)==1
    assert c[changed[0]]['entity_type']=='MAJOR'
    assert set(c[changed[0]]['aliases'])-set(b[changed[0]]['aliases'])=={'Information Technology'}
