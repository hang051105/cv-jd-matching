"""REM03/04/05 supplemental source->typed extraction->roundtrip->score controls.

Synthetic taxonomy only. No development labels, aliases or scoring policy added.
"""
import asyncio
from datetime import date
from decimal import Decimal,localcontext
import pytest
from app.domain.document import ParsedDocument, DocumentBlock
from app.domain.requirement import JDExtractionResult
from app.domain.scoring import ScoringConfig
from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine

@pytest.fixture(scope='module')
def taxonomy():
    terms={'TECHNICAL_SKILL':['Python','Java','Docker','DevOps','.NET','Tableau','EDI','Perl','Unix','CA'],
           'ROLE':['Developer','Tester','Java Developer','Technical Analyst','Lead Generation Specialist'],
           'DEGREE':['Bachelor']}
    rows=[dict(concept_id=f'{kind}:{name}',entity_type=kind,canonical=name,aliases=[],group=None)
          for kind,names in terms.items() for name in names]
    class Repository:
        async def get_version(self,version):return dict(version=version,status='PUBLISHED',runtime_hash='remaining-role-test')
        async def verify(self,metadata):return rows
    service=TaxonomyService(Repository());asyncio.run(service.refresh('remaining-role-test'));return service

def extract(taxonomy,text,*,document=None):
    source=document or ParsedDocument(canonical_text='Requirements\n'+text,parsing_method='TEXT')
    result=JDExtractor(taxonomy).extract(source,document_id='jd-remaining')
    # Persist/deserialize full typed contract, retaining all evidence positions and quantities.
    restored=JDExtractionResult.model_validate_json(result.model_dump_json())
    assert restored.model_dump()==result.model_dump()
    for mention in restored.mentions:
        assert source.canonical_text[mention.evidence.start:mention.evidence.end]==mention.surface
    for atom in restored.requirement_atoms:
        for evidence in atom.evidence:
            assert source.canonical_text[evidence.start:evidence.end]==evidence.text
    return restored

def roles(result):return [m for m in result.mentions if m.entity_type=='ROLE']
def duration_atoms(result):return [a for a in result.requirement_atoms if a.experience_constraint or a.skill_duration]
def scored(taxonomy,jd,cvtext):
    cv=CVExtractor(taxonomy).extract(ParsedDocument(canonical_text=cvtext,parsing_method='TEXT'),document_id='cv-remaining')
    draft=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,23))
    return ScoringEngine().score(draft,ScoringConfig(),config_version='test',jd_metadata=jd)

@pytest.mark.parametrize('case,title',[
 ('ROLE-01','Senior Infrastructure Engineer'),('ROLE-02','Junior Tableau Developer'),
 ('ROLE-03','Lead .NET Programmer Analyst'),('ROLE-04','DevOps Lead'),('ROLE-04','Team Lead'),
 ('ROLE-05','MSCRM Architect'),('ROLE-05','Network Administrator'),
 ('ROLE-06','BI Developer/Analyst'),('ROLE-06','EDI Programmer/Analyst'),
 ('ROLE-10','Lead Generation Specialist')])
def test_full_role_span_and_specialty_survive_roundtrip(taxonomy,case,title):
    suffix=' FULLTIME' if case=='ROLE-02' else ''
    result=extract(taxonomy,f'Experience as a {title}{suffix}')
    assert any(m.surface==title for m in roles(result)),[(m.surface,m.entity_type) for m in result.mentions]
    assert not any(m.surface.upper()=='FULLTIME' for m in result.mentions)
    if '/' in title:
        assert not any(c.expression.type=='ANY_OF' for c in result.requirement_clauses)
    if title=='Lead Generation Specialist':
        assert next(m for m in roles(result) if m.surface==title).concept_id=='ROLE:Lead Generation Specialist'
    else:
        mention=next(m for m in roles(result) if m.surface==title)
        assert mention.normalization_method=='UNRESOLVED'
        assert any(i.mandatory and i.source_id for i in result.review_items if not i.message.startswith('RECRUITER_CONFIRMATION_REQUIRED'))

@pytest.mark.parametrize('text',['lead processes and people','lead time','lead generation','senior citizens','junior college','senior-level knowledge of Python'])
def test_role08_09_negative_trigger_controls(taxonomy,text):
    assert not roles(extract(taxonomy,text))

def test_role07_explicit_or_keeps_two_role_alternatives(taxonomy):
    result=extract(taxonomy,'Experience as Developer or Tester')
    assert {m.surface for m in roles(result)}=={'Developer','Tester'}
    assert any(c.expression.type=='ANY_OF' for c in result.requirement_clauses)

@pytest.mark.parametrize('title',['Senior Infrastructure Engineer','Lead .NET Programmer Analyst','DevOps Lead'])
def test_role11_title_metadata_clause_cv_header_agree_without_skills_employment(taxonomy,title):
    text=f'Vị trí: {title}\nRequirements\nPython'
    document=ParsedDocument(canonical_text=text,parsing_method='TEXT',blocks=[DocumentBlock(id='title',text=f'Vị trí: {title}',start=0,end=len('Vị trí: '+title),section='job_title')])
    metadata=extract(taxonomy,'',document=document)
    assert any(m.surface==title for m in roles(metadata))
    cvtext=f'Work Experience\n{title} | Example Company\nJan 2020 - Dec 2024\nPython'
    cv=CVExtractor(taxonomy).extract(ParsedDocument(canonical_text=cvtext,parsing_method='TEXT'),document_id='cv-header')
    assert any(f.position_raw and title in f.position_raw for f in cv.employments)
    skills=CVExtractor(taxonomy).extract(ParsedDocument(canonical_text='Skills\n'+title,parsing_method='TEXT'),document_id='cv-skills')
    assert not skills.employments

@pytest.mark.parametrize('title',['Senior Java Developer','Junior Java Developer','Quantum Infrastructure Engineer'])
def test_role12_unknown_seniority_never_exact_or_positive_duration(taxonomy,title):
    jd=extract(taxonomy,f'At least 3 years as a {title}')
    role=next(m for m in roles(jd) if m.surface==title)
    assert role.normalization_method=='UNRESOLVED'
    score=scored(taxonomy,jd,'Work Experience\nDeveloper | Example Company\nJan 2010 - Dec 2025\nJava\nSkills\nJava')
    assert score.final_score is None or score.final_score==Decimal(0)
    if title.split()[0] in ('Senior','Junior'):
        # A grade outside the taxonomy is never compared literally.
        assert any(a.unsupported_scope for a in duration_atoms(jd))
        assert any(i.mandatory for i in jd.review_items)
    else:
        # 16/11/2026 ROLE_TITLE_LITERAL_V1: a clean unknown title is compared by its own
        # words; a different CV title ('Developer') earns nothing for the duration.
        assert 'ROLE_TITLE_LITERAL' in role.detection_reasons

@pytest.mark.parametrize('case,text,title,quantity',[
 ('BIND-01','3 years as a DevOps Lead','DevOps Lead',3),
 ('BIND-02','1 year as a Senior DevOps Engineer in Foster City, CA','Senior DevOps Engineer',1),
 ('BIND-03','3 years as Technical Analyst in Perl/Unix environment','Technical Analyst',3),
 ('BIND-04','3 years as Java Developer','Java Developer',3),
 ('BIND-06','Experience as DevOps Lead for 2 years, using Python and Docker','DevOps Lead',2)])
def test_role_duration_binds_whole_role_not_nearby_technology(taxonomy,case,text,title,quantity):
    result=extract(taxonomy,text)
    role=next(m for m in roles(result) if m.surface==title)
    bound=[a for a in result.requirement_atoms if a.experience_constraint and a.experience_constraint.role_mention_id==role.id]
    assert len(bound)==1 and bound[0].experience_constraint.duration.value==quantity
    assert not any(a.skill_duration for a in result.requirement_atoms)
    assert not any(m.surface=='CA' for m in result.mentions)
    if case in ('BIND-02','BIND-03'):
        assert bound[0].unsupported_scope

@pytest.mark.parametrize('text',['3 years using Python','Python (3+ years)'])
def test_bind01_skill_duration_uses_direct_employment_not_general_experience(taxonomy,text):
    result=extract(taxonomy,text)
    assert any(a.skill_duration and a.skill_duration.value==3 for a in result.requirement_atoms)
    assert not any(a.experience_constraint for a in result.requirement_atoms)
    score=scored(taxonomy,result,'Work Experience\nDeveloper | Example\nJan 2010 - Dec 2025\nPython')
    assert score.final_score == Decimal('100.00')
    assert any('SKILL_DURATION_BOUND' in i.message for i in result.review_items)

def test_bind05_two_roles_two_quantities_are_local(taxonomy):
    result=extract(taxonomy,'2 years as Developer and 5 years as Tester')
    mapping={m.id:m.surface for m in roles(result)}
    actual={mapping[a.experience_constraint.role_mention_id]:a.experience_constraint.duration.value
            for a in result.requirement_atoms if a.experience_constraint and a.experience_constraint.role_mention_id}
    assert actual=={'Developer':2,'Tester':5}
    assert not any(a.skill_duration for a in result.requirement_atoms)

def test_bind04_unrelated_years_and_skill_listing_cannot_satisfy_specialized_role(taxonomy):
    jd=extract(taxonomy,'3 years as Java Developer')
    score=scored(taxonomy,jd,'Work Experience\nTester | Example Company\nJan 2010 - Dec 2025\nTesting\nSkills\nJava')
    assert score.final_score is None or score.final_score==0
    control=scored(taxonomy,jd,'Work Experience\nJava Developer | Example Company\nJan 2010 - Dec 2025\nJava')
    assert control.final_score==100

@pytest.mark.parametrize('case,phrase,value,inferred',[
 ('NUM-01','two years',2,True),('NUM-01','Three years',3,True),('NUM-01','Five years',5,True),
 ('NUM-01','four years',4,True),('NUM-01','six years',6,True),('NUM-01','seven years',7,True),
 ('NUM-01','eight years',8,True),('NUM-01','nine years',9,True),('NUM-01','ten years',10,True),
 ('NUM-02','2-year',2,True),('NUM-02','one-year',1,True),
 ('NUM-03','at least a year',1,False),('NUM-03','At minimum 4 years',4,False),
 ('NUM-04','one year’s',1,True),('NUM-04','two years’',2,True),('NUM-04',"3 year's",3,True)])
def test_explicit_quantity_full_extraction_raw_evidence_roundtrip(taxonomy,case,phrase,value,inferred):
    result=extract(taxonomy,f'{phrase} experience using Python')
    atom=next(a for a in result.requirement_atoms if a.skill_duration)
    assert atom.skill_duration.value==value and atom.skill_duration.unit=='years'
    assert atom.skill_duration.comparator=='GTE' and atom.skill_duration.comparator_inferred is inferred
    assert any(phrase in e.text for e in atom.evidence)
    assert any('SKILL_DURATION_BOUND' in i.message for i in result.review_items)
    score=scored(taxonomy,result,'Skills\nPython')
    # Approved missing-duration floor; raw numeric extraction above is unchanged.
    with localcontext() as context:
        context.prec=34
        expected=Decimal(str(ScoringConfig().evidence_weights.stated_technical))*(Decimal(3)/(Decimal(value)*12))*100
        # The existing weighted category aggregation rounds at 34 digits.
        assert abs(score.final_score-expected)<Decimal('1e-30')
        assert Decimal(score.requirement_scores[0].inputs['duration_factor'])==Decimal(3)/(Decimal(value)*12)
    assert score.requirement_scores[0].inputs['assumed_duration_months']=='3'

@pytest.mark.parametrize('text',['2-year degree in computing','2-year course in Python','Age 25; knowledge of Python','Splunk V6; knowledge of Python','Foster City, CA; knowledge of Python'])
def test_num05_degree_age_version_location_are_not_professional_duration(taxonomy,text):
    assert not duration_atoms(extract(taxonomy,text))

@pytest.mark.parametrize('text',['2 years and 6 months using Python','2 years as Developer and additional 3 years as Tester','2 years as Developer followed by 3 years as Tester'])
def test_num06_composite_or_sequential_scope_is_retained_for_review(taxonomy,text):
    result=extract(taxonomy,text)
    assert duration_atoms(result)
    # One unsupported atom may carry a composite quantity in source evidence;
    # do not demand an invented sum or a new multi-duration representation.
    assert any(text in e.text for a in duration_atoms(result) for e in a.evidence)
    independent = any(r.details.get('policy')=='INDEPENDENT_ROLE_DURATIONS_V1' for r in result.review_items)
    if independent:
        assert len(duration_atoms(result))==2
        assert all(a.experience_constraint.role_mention_id and not a.unsupported_scope for a in duration_atoms(result))
    else:
        assert any(a.unsupported_scope for a in duration_atoms(result))
    assert any(e.text and ('2' in e.text or '3' in e.text or '6' in e.text) for a in duration_atoms(result) for e in a.evidence)
    score=scored(taxonomy,result,'Work Experience\nDeveloper | Example\nJan 2010 - Dec 2025\nPython')
    if independent:
        # User-selected independent-role policy: Developer is proven, Tester
        # is absent. Preserve the existing mean of the two scoped scores.
        assert score.final_score==50
    else:
        assert score.final_score is None or score.final_score==0
