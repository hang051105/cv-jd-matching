import pytest
from app.services.cv_extractor import CVExtractor
from tests.unit.test_taxonomy_normalization import load,concept,document


@pytest.mark.parametrize('arrangement,expected',[('FULLTIME','FULL_TIME'),('full-time','FULL_TIME'),('part time','PART_TIME')])
def test_role02_role11_cv_full_title_keeps_specialty_and_separate_arrangement(arrangement,expected):
    taxonomy=load([concept('Developer',kind='ROLE'),concept('Python',kind='TECHNICAL_SKILL')])
    source=f'Work Experience\nJunior Tableau Developer {arrangement}\nJan 2020 - Dec 2024\nPython'
    value=CVExtractor(taxonomy).extract(document(source),document_id='synthetic')
    fact=value.employments[0]
    assert fact.position_raw=='Junior Tableau Developer'
    assert fact.employment_type==expected
    mention=next(m for m in value.mentions if m.id==fact.role_mention_id)
    assert mention.surface==fact.position_raw and mention.normalization_method=='UNRESOLVED'
    assert source[mention.evidence.start:mention.evidence.end]==mention.surface
    assert not any(m.canonical_name=='Developer' for m in value.mentions)


def test_sfx05_attached_negative_list_is_not_an_employment_header():
    taxonomy=load([concept('Developer',kind='ROLE'),concept('Python',kind='TECHNICAL_SKILL'),concept('Docker',kind='TECHNICAL_SKILL')])
    value=CVExtractor(taxonomy).extract(document('Work Experience\nDeveloper\nJan 2020 - Dec 2024\nPython (never used), Docker'),document_id='synthetic')
    assert len(value.employments)==1
    assert {m.surface:m.assertion.value for m in value.mentions if m.entity_type=='TECHNICAL_SKILL'}=={'Python':'NEGATED','Docker':'USED'}


@pytest.mark.parametrize('title',['DevOps Lead','Senior Infrastructure Engineer','Tier 1 Support Technician','Splunk Admin','Infrastructure Advisor'])
def test_role_full_sentence_punctuation_does_not_drop_role_duration(title):
    from app.services.jd_extractor import JDExtractor
    taxonomy=load([concept('Developer',kind='ROLE'),concept('DevOps',kind='TECHNICAL_SKILL'),concept('Splunk',kind='TECHNICAL_SKILL')])
    source=f'Requirements\n3 years of work experience as a {title}.'
    value=JDExtractor(taxonomy).extract(document(source),document_id='synthetic')
    role=next(m for m in value.mentions if m.entity_type=='ROLE' and m.surface==title)
    assert any(a.experience_constraint and a.experience_constraint.role_mention_id==role.id and a.experience_constraint.duration.value==3 for a in value.requirement_atoms)
    assert not any(a.skill_duration for a in value.requirement_atoms)
    assert source[role.evidence.start:role.evidence.end]==title
