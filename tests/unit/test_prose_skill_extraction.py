import asyncio
import pytest
from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.source_candidates import candidates
from app.domain.document import ParsedDocument
from app.services.cv_extractor.structure import lines


@pytest.fixture
def taxonomy():
    names=[('Python',[]),('SQL',[]),('Go',[]),('AWS',[]),('GCP',[]),('Azure',[]),('iOS',[]),
           ('Named Entity Recognition',[]),('Defect Management',[])]
    rows=[dict(concept_id=name,canonical=name,aliases=aliases,entity_type='TECHNICAL_SKILL',group=None) for name,aliases in names]
    class Repository:
        async def get_version(self,v):return {'status':'PUBLISHED','runtime_hash':'test'}
        async def verify(self,m):return rows
    service=TaxonomyService(Repository());asyncio.run(service.refresh('test'));return service


@pytest.mark.parametrize('text',['We accept one or more requests.','He or she can apply.','If or as needed.'])
def test_prose_conjunction_does_not_create_skills(text):
    assert not candidates(text)


def test_explicit_unknown_technology_alternatives_are_preserved():
    text='Knowledge of QuasarDB or NebulaDB'
    assert {text[c.start:c.end] for c in candidates(text)}=={'QuasarDB','NebulaDB'}


@pytest.mark.parametrize('text,expected',[('Requirements\niOS platform development','iOS'),
    ('Requirements\npython sql azure','sql'),('Requirements\npython azure go','go')])
def test_reviewed_case_and_compact_known_list(taxonomy,text,expected):
    result=JDExtractor(taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='sample')
    assert any(m.surface==expected and m.concept_id for m in result.mentions)
    assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in result.mentions)


def test_lowercase_go_in_prose_is_not_a_programming_language(taxonomy):
    text='Requirements\nWe go to Python and Azure events'
    result=JDExtractor(taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='sample')
    assert not any(m.surface=='go' and m.concept_id=='Go' for m in result.mentions)


def test_known_wrapped_skill_has_valid_fact_ownership(taxonomy):
    text='Experience\nSoftware Engineer\n2020 - 2022\nWorked on processing messages using Named\nEntity Recognition in the service.'
    result=CVExtractor(taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='sample')
    mention=next(m for m in result.mentions if m.concept_id=='Named Entity Recognition')
    assert mention.surface=='Named\nEntity Recognition'
    assert any(mention.id in fact.skill_mention_ids for fact in result.employments)
    assert text[mention.evidence.start:mention.evidence.end]==mention.surface


def test_no_join_across_blank_line_or_heading():
    text='Skills\nNamed\n\nEntity Recognition\nEducation\nDefect\nManagement'
    result=lines(ParsedDocument(canonical_text=text,parsing_method='TEXT'),known_skill_terms={'named entity recognition','defect management'})
    assert not any('Named\n\nEntity' in r.text for r in result)
    assert not any('Defect\nManagement' in r.text for r in result)
