"""Editorial candidate conformance, not independent accuracy/gold labels."""
import asyncio,json
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor


@pytest.fixture(scope='module')
def candidate():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.2.json')))


@pytest.mark.parametrize('text,mode',[
    ('Khả năng học hỏi nhanh.','REQUIRED'),
    ('Khả năng học hỏi nhanh là lợi thế.','PREFERRED'),
    ('Fast learner.','REQUIRED'),
])
def test_learning_speed_is_soft_not_willingness_or_technical(candidate,text,mode):
    jd=JDExtractor(candidate).extract(text_document(text),document_id='learning',input_context='REQUIREMENTS')
    found=[m for m in jd.mentions if m.canonical_name=='Learning Agility']
    assert len(found)==1 and found[0].entity_type=='SOFT_SKILL'
    assert found[0].normalization_method=='ALIAS'
    assert jd.requirement_clauses[0].requiredness==mode
    assert text[found[0].evidence.start:found[0].evidence.end]==found[0].surface


def test_candidate_does_not_turn_model_property_into_personal_trait(candidate):
    jd=JDExtractor(candidate).extract(text_document('Mô hình có khả năng học hỏi nhanh.'),document_id='model',input_context='REQUIREMENTS')
    assert not any(m.entity_type=='SOFT_SKILL' for m in jd.mentions)


def test_cv_uses_same_alias_with_original_evidence(candidate):
    cv=CVExtractor(candidate).extract(text_document('Skills\nHọc hỏi nhanh'),document_id='cv')
    assert any(m.entity_type=='SOFT_SKILL' and m.canonical_name=='Learning Agility'
               and m.evidence.text==m.surface for m in cv.mentions)


def test_candidate_changes_only_one_existing_concept_aliases():
    before=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.1.json').read_text(encoding='utf8'))
    after=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.2.json').read_text(encoding='utf8'))
    left={r['concept_id']:r for r in before['concepts']};right={r['concept_id']:r for r in after['concepts']}
    assert left.keys()==right.keys()
    changed=[key for key in left if left[key]!=right[key]]
    assert len(changed)==1
    key=changed[0]
    assert left[key]['canonical']==right[key]['canonical']=='Learning Agility'
    assert {k:v for k,v in left[key].items() if k!='aliases'}=={k:v for k,v in right[key].items() if k!='aliases'}
