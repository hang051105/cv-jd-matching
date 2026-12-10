"""Editorial source-conformance controls; not independent whole-JD gold."""
import asyncio,json,os
from pathlib import Path
from datetime import date
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine

@pytest.fixture(scope='module')
def runtime():
    path=os.environ.get('JD_TRAIT_TEST_TAXONOMY','data/taxonomy_runtime/taxonomy_v4.2.7.json')
    return asyncio.run(taxonomy_from(Path(path)))

@pytest.mark.parametrize('text,surface,canonical',[
    ('Strong sense of ownership.','ownership','Trách nhiệm'),
    ('A strong sense of **ownership**.','ownership','Trách nhiệm'),
    ('Take end-to-end ownership of deliverables.','ownership','Trách nhiệm'),
    ('A bias toward action and ownership.','ownership','Trách nhiệm'),
    ('Sẵn sàng thích nghi với công nghệ mới.','thích nghi','Linh hoạt'),
    ('Có thể chịu được áp lực cao trong công việc.','chịu được áp lực','Chịu áp lực công việc'),
    ('Có khả năng chịu áp lực và tuân thủ thời hạn.','chịu áp lực','Chịu áp lực công việc'),
    ('Làm việc dưới áp lực.','Làm việc dưới áp lực','Chịu áp lực công việc'),
])
def test_professional_predicate_resolves_existing_concept(runtime,text,surface,canonical):
    r=JDExtractor(runtime).extract(text_document(text),document_id='trait',input_context='REQUIREMENTS')
    m=next(m for m in r.mentions if m.surface==surface)
    assert m.entity_type=='SOFT_SKILL' and m.canonical_name==canonical
    assert text[m.evidence.start:m.evidence.end]==surface
    assert any(m.id in a.mention_ids for a in r.requirement_atoms)

@pytest.mark.parametrize('text',[
    'Knowledge of stock ownership rights.',
    'Data ownership policies are required.',
    'Understand intellectual property ownership.',
    'Hệ thống thích nghi với tải.',
    'Thiết bị chịu áp lực cao.',
])
def test_assets_and_systems_do_not_become_personal_traits(runtime,text):
    jd=JDExtractor(runtime).extract(text_document(text),document_id='not-trait',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document('Experience\nEngineer at Example\n01/2020 - 12/2021\n'+text),document_id='cv-not-trait')
    for r in (jd,cv):
        assert not any(m.entity_type=='SOFT_SKILL' and m.surface.casefold() in {'ownership','thích nghi','chịu áp lực'} for m in r.mentions)

def test_unclear_ownership_is_retained_unresolved_instead_of_deleted(runtime):
    r=JDExtractor(runtime).extract(text_document('Ownership expectations.'),document_id='unclear',input_context='REQUIREMENTS')
    assert any(m.surface=='Ownership' and m.entity_type=='SOFT_SKILL' and m.concept_id is None for m in r.mentions)

def test_education_alias_keeps_industry_separate(runtime):
    jd=JDExtractor(runtime).extract(text_document("Bachelor's degree in Information Technology."),document_id='education',input_context='REQUIREMENTS')
    m=next(m for m in jd.mentions if m.surface=='Information Technology')
    assert m.entity_type=='MAJOR' and m.canonical_name=='Công nghệ thông tin'
    assert runtime.lookup('Information Technology','INDUSTRY')['concept_id']!=m.concept_id

@pytest.mark.parametrize('claim',['Ownership','Ownership, SQL'])
def test_alias_roundtrip_keeps_cv_assertion_and_matches(runtime,claim):
    jd=JDExtractor(runtime).extract(text_document('Strong sense of ownership.'),document_id='trait-jd',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document('Skills\n'+claim),document_id='trait-cv')
    m=next(m for m in cv.mentions if m.surface=='Ownership')
    assert m.assertion=='STATED' and m.canonical_name=='Trách nhiệm'
    result=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    assert result.requirement_matches[0].status=='SATISFIED'

def test_degree_alternatives_keep_english_education_alias(runtime):
    text='Bachelor’s degree or Master in Information Technology, Data Science, Information Systems, or equivalent.'
    jd=JDExtractor(runtime).extract(text_document(text),document_id='degree-alternatives',input_context='REQUIREMENTS')
    matches=[m for m in jd.mentions if m.surface=='Information Technology']
    assert matches and all(m.entity_type=='MAJOR' and m.canonical_name=='Công nghệ thông tin' for m in matches)

@pytest.mark.parametrize('text',[
    'Bachelor’s Degree or above in Electronic Engineering, Telecommunication, Computer Science, Computer Engineering, Information Technology or equivalent.',
    'Diploma / Bachelor’s Degree / Professional Certificates in Computer Science / Information Technology / Software Engineering, etc.',
    'Fresh graduates in Computer Science, Information Technology, Software Engineering or related technical field.',
])
def test_education_list_frame_keeps_every_named_field(runtime,text):
    r=JDExtractor(runtime).extract(text_document(text),document_id='field-list',input_context='REQUIREMENTS')
    rows=[m for m in r.mentions if m.surface=='Information Technology']
    assert rows and all(m.entity_type=='MAJOR' and m.canonical_name=='Công nghệ thông tin' for m in rows)

@pytest.mark.parametrize('connector',['; ',' and '])
def test_education_context_ends_before_independent_work_predicate(runtime,connector):
    text='Bachelor degree in Computer Science'+connector+'experience in ngân hàng.'
    r=JDExtractor(runtime).extract(text_document(text),document_id='field-scope',input_context='REQUIREMENTS')
    assert any(m.surface.casefold()=='ngân hàng' and m.entity_type=='INDUSTRY' for m in r.mentions)
    assert not any(m.surface.casefold()=='ngân hàng' and m.entity_type=='MAJOR' for m in r.mentions)

def test_candidate_has_no_new_concepts_or_unreviewed_group_changes():
    old=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json').read_text(encoding='utf8'))
    new=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.7.json').read_text(encoding='utf8'))
    assert old['concept_count']==new['concept_count']==5257
    before={c['concept_id']:c for c in old['concepts']}
    assert set(before)=={c['concept_id'] for c in new['concepts']}
    for c in new['concepts']:
        b=before[c['concept_id']]
        assert all(c.get(k)==b.get(k) for k in ('canonical','entity_type','group','relations'))
        assert set(b['aliases'])<=set(c['aliases'])
