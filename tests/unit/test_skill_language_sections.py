import asyncio
import pytest
from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.domain.document import ParsedDocument

@pytest.fixture
def taxonomy():
    names=[('Java',[]),('JavaScript',[]),('Core Java',[]),('Go',['Go Lang']),
        ('C',[]),('C++',[]),('C#',[]),('Less',[]),('APEX',[]),('Python',[]),('Ruby',[]),('Heroku',[]),('SQL',[])]
    rows=[dict(concept_id=name,canonical=name,aliases=aliases,entity_type='TECHNICAL_SKILL',group=None) for name,aliases in names]
    rows.append(dict(concept_id='English',canonical='English',aliases=[],entity_type='LANGUAGE',group=None))
    class Repository:
        async def get_version(self,v):return {'status':'PUBLISHED','runtime_hash':'test'}
        async def verify(self,m):return rows
    service=TaxonomyService(Repository());asyncio.run(service.refresh('test'));return service

def cv(taxonomy,text):return CVExtractor(taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='test')

@pytest.mark.parametrize('body,bad',[
    ('This framework is at an early stage of development','is'),
    ('Proficiency in one or more modern programming languages - Java and JavaScript preferable','one'),
    ('Experience level: Senior','level: Senior')])
def test_all_jd_candidate_paths_reject_grammar(taxonomy,body,bad):
    result=JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Requirements\n'+body,parsing_method='TEXT'),document_id='test')
    assert bad not in [m.surface for m in result.mentions if m.entity_type=='TECHNICAL_SKILL']

@pytest.mark.parametrize('body,names',[
    ('Languages: Core Java, Go Lang',{'Core Java','Go Lang'}),
    ('Languages: C, C++, C#',{'C','C++','C#'}),
    ('Programming languages\nPython, Java',{'Python','Java'})])
def test_programming_language_section(taxonomy,body,names):
    result=cv(taxonomy,body)
    assert names<={m.surface for m in result.mentions if m.entity_type=='TECHNICAL_SKILL'}
    assert not any(m.entity_type=='LANGUAGE' and m.surface!='English' for m in result.mentions)
    assert all(body[m.evidence.start:m.evidence.end]==m.surface for m in result.mentions)

def test_natural_languages_preserved(taxonomy):
    result=cv(taxonomy,'Languages\nEnglish')
    assert any(m.surface=='English' and m.entity_type=='LANGUAGE' for m in result.mentions)

def test_mixed_language_list_preserves_both_types(taxonomy):
    result=cv(taxonomy,'Languages: English, Python')
    assert any(m.surface=='English' and m.entity_type=='LANGUAGE' for m in result.mentions)
    assert any(m.surface=='Python' and m.entity_type=='TECHNICAL_SKILL' for m in result.mentions)

def test_unseen_natural_language_preserved(taxonomy):
    result=cv(taxonomy,'Languages\nEsperanto')
    assert any(m.surface=='Esperanto' and m.entity_type=='LANGUAGE' and not m.concept_id for m in result.mentions)

def test_heading_ends_skill_section(taxonomy):
    result=cv(taxonomy,'Skills\nJava\nLINKS\nADDITIONAL INFORMATION\nTechnical Proficiency\nPython')
    assert {'Java','Python'}<={m.surface for m in result.mentions if m.entity_type=='TECHNICAL_SKILL'}
    assert not any(m.surface in {'LINKS','ADDITIONAL INFORMATION','Technical Proficiency'} for m in result.mentions)

def test_less_duration_does_not_remove_less_technology(taxonomy):
    result=cv(taxonomy,'Skills\nAPEX (Less than 1 year)\nLess, Java')
    less=[m for m in result.mentions if m.concept_id=='Less']
    assert len(less)==1 and less[0].evidence.start>30

def test_hyphenated_identifier_does_not_trigger_prose_guard(taxonomy):
    text='Requirements\ne-commerce open-source ruby-on-rails sql heroku'
    result=JDExtractor(taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='test')
    assert any(m.surface=='sql' and m.concept_id=='SQL' for m in result.mentions)


def test_natural_language_in_skills_list_stays_language(taxonomy):
    # 20/11/2026: a Skills list admits reviewed LANGUAGE concepts; the typed
    # Skills fallback must not turn 'English' into a technical skill.
    for text in ('Skills\nEnglish, Python', 'Kỹ năng: English, Python'):
        result=cv(taxonomy,text)
        assert any(m.entity_type=='LANGUAGE' for m in result.mentions)
        assert not any(m.entity_type=='TECHNICAL_SKILL' and m.surface=='English' for m in result.mentions)
        assert any(m.surface=='Python' and m.entity_type=='TECHNICAL_SKILL' for m in result.mentions)
