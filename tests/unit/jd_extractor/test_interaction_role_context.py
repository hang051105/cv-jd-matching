"""Human-approved cooperation semantics: partners are context, not held roles."""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from datetime import date


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.6.json')))


@pytest.mark.parametrize('text',[
    'Willing to work closely and continuously with programmers, developers, and product managers.',
    'Ability to collaborate with product managers and designers.',
    'Có khả năng phối hợp với lập trình viên và kỹ sư.',
])
def test_recipient_roles_do_not_become_applicant_experience_requirements(runtime,text):
    r=JDExtractor(runtime).extract(text_document(text),document_id='cooperation',input_context='REQUIREMENTS')
    assert any(m.canonical_name=='Hợp tác' for m in r.mentions)
    assert r.requirement_atoms and all(a.category=='soft_skill' for a in r.requirement_atoms)
    roles=[m for m in r.mentions if m.entity_type=='ROLE']
    assert roles and all('INTERACTION_RECIPIENT' in m.detection_reasons for m in roles)
    assert not any(i.mandatory and i.message.startswith(('UNCLASSIFIED_SOURCE_PROPOSALS','UNRESOLVED_CONCEPT')) for i in r.review_items)


def test_technical_name_inside_partner_title_is_preserved_as_context(runtime):
    text='Ability to collaborate with UI/UX designers.'
    r=JDExtractor(runtime).extract(text_document(text),document_id='partner-detail',input_context='REQUIREMENTS')
    term=next(m for m in r.mentions if m.surface=='UI/UX')
    assert 'INTERACTION_CONTEXT_ARGUMENT' in term.detection_reasons
    assert not any(term.id in a.mention_ids for a in r.requirement_atoms)


def test_independent_tool_requirement_and_acting_role_are_not_hidden(runtime):
    e=JDExtractor(runtime)
    r=e.extract(text_document('Collaborate with product managers and use Python.'),document_id='mixed',input_context='REQUIREMENTS')
    python=next(m for m in r.mentions if m.surface=='Python')
    assert any(python.id in a.mention_ids for a in r.requirement_atoms)
    r=e.extract(text_document('2 years as Product Manager.'),document_id='held-role',input_context='REQUIREMENTS')
    assert any(a.experience_constraint and a.experience_constraint.role_mention_id for a in r.requirement_atoms)


def test_working_with_role_does_not_mean_working_as_that_role(runtime):
    r=JDExtractor(runtime).extract(text_document('2 years working with product managers.'),document_id='interaction-time',input_context='REQUIREMENTS')
    assert not any(a.experience_constraint and a.experience_constraint.role_mention_id for a in r.requirement_atoms)
    assert any(a.experience_constraint and a.experience_constraint.duration.value==2 for a in r.requirement_atoms)
    assert any(i.mandatory for i in r.review_items)


def test_cv_cooperation_is_claimed_but_partner_technology_is_not_a_skill(runtime):
    source='Experience\nSoftware Engineer at Example\n01/2020 - 12/2022\nCollaborated with UI/UX designers and product managers.'
    cv=CVExtractor(runtime).extract(text_document(source),document_id='cooperation-cv')
    assert any(m.canonical_name=='Hợp tác' and m.assertion=='USED' for m in cv.mentions)
    ui=next(m for m in cv.mentions if m.surface=='UI/UX')
    assert 'CV_INTERACTION_CONTEXT_ARGUMENT' in ui.detection_reasons
    assert not any(ui.id in f.skill_mention_ids for f in cv.employments)
    jd=JDExtractor(runtime).extract(text_document('Knowledge of UI/UX.'),document_id='ui',input_context='REQUIREMENTS')
    match=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    assert match.requirement_matches[0].status=='MISSING'


@pytest.mark.parametrize('ending',['','.'])
def test_cooperation_action_line_is_not_an_employment_title(runtime,ending):
    source='Experience\nCollaborated with Product Manager'+ending
    cv=CVExtractor(runtime).extract(text_document(source),document_id='action-not-title')
    assert cv.employments and all(f.position_raw is None and f.role_mention_id is None for f in cv.employments)
    assert any(m.canonical_name=='Hợp tác' and m.assertion=='USED' for m in cv.mentions)


def test_cv_independent_technical_use_survives_partner_context(runtime):
    source=('Experience\nSoftware Engineer at Example\n01/2020 - 12/2022\n'
            'Collaborated with UI/UX designers and used UI/UX for wireframes.')
    cv=CVExtractor(runtime).extract(text_document(source),document_id='actual-tool-use')
    used=[m for m in cv.mentions if m.surface=='UI/UX' and 'CV_INTERACTION_CONTEXT_ARGUMENT' not in m.detection_reasons]
    assert used and all(m.assertion=='USED' for m in used)
    assert any(used[0].id in f.skill_mention_ids for f in cv.employments)
