"""Independent known siblings supply domain context, never an equivalent concept."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.5.json')))


@pytest.mark.parametrize('text,surface,expected',[
    ('Experience with LLM and LangChain.','LLM','Large Language Models (LLM)'),
    ('LLM: LangChain, vector embeddings.','LLM','Large Language Models (LLM)'),
    ('Nắm vững NLP, Computer Vision.','NLP','Natural Language Processing (NLP)'),
    ('Biết CSDL như Oracle, MySQL.','Oracle','Oracle Database'),
    ('Experience with AI and RAG.','AI','Artificial Intelligence (AI)'),
])
def test_direct_list_sibling_can_prove_alias_domain(runtime,text,surface,expected):
    result=JDExtractor(runtime).extract(text_document(text),document_id='anchor',input_context='REQUIREMENTS')
    mention=next(m for m in result.mentions if m.surface==surface)
    assert mention.canonical_name==expected
    assert mention.detection_metadata['source_context_anchor_policy']=='INDEPENDENT_TAXONOMY_SIBLING_V1'
    assert text[mention.evidence.start:mention.evidence.end]==surface


@pytest.mark.parametrize('text,surface',[
    ('LLM. LangChain.','LLM'),
    ('LLM; LangChain.','LLM'),
    ('Master of Laws (LLM) and LangChain.','LLM'),
    ('Oracle Linux.','Oracle'),
    ('Oracle company and MySQL.','Oracle'),
    ('Photoshop and AI.','AI'),
    ('LLM and UnknownNewFramework.','LLM'),
])
def test_no_cross_sentence_cross_domain_conflicting_or_invented_anchors(runtime,text,surface):
    result=JDExtractor(runtime).extract(text_document(text),document_id='anchor-negative',input_context='REQUIREMENTS')
    assert not any(m.surface==surface and m.concept_id for m in result.mentions)


def test_cv_and_shared_scan_use_same_pinned_domain_proof(runtime):
    text='LLM and LangChain'
    cv=CVExtractor(runtime).extract(text_document('Skills\n'+text),document_id='anchor-cv')
    assert any(m.surface=='LLM' and m.canonical_name=='Large Language Models (LLM)' for m in cv.mentions)
    assert any(c['canonical']=='Large Language Models (LLM)' for c in runtime.scan_text(text,'TECHNICAL_SKILL'))
