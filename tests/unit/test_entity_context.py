import pytest
from tests.unit.test_skill_list_context import taxonomy,extract
from app.services.cv_extractor.structural import implicit_position

@pytest.mark.parametrize('text',[
 'This role requires a wide variety of strengths and capabilities including:',
 'Our team is in a unique position to architect design deliver solutions.',
 'Position overview',
])
def test_prose_not_role(taxonomy,text):
 assert not any(m.entity_type=='ROLE' for m in extract(taxonomy,'Requirements\n'+text))

@pytest.mark.parametrize('text',['Education','Education & Credentials','Education:'])
def test_education_heading_not_industry(taxonomy,text):
 assert not any(m.entity_type=='INDUSTRY' and m.surface.casefold()=='education' for m in extract(taxonomy,text,True))

@pytest.mark.parametrize('text',['French tire manufacturer','Italian cars','Chinese University of Hong Kong','Tamil Nadu'])
def test_nationality_or_location_not_language(taxonomy,text):
 assert not any(m.entity_type=='LANGUAGE' for m in extract(taxonomy,text,True))

def test_real_languages_remain(taxonomy):
 mentions=extract(taxonomy,'Languages\nEnglish, French',True)
 assert {'English','French'}<={m.surface for m in mentions if m.entity_type=='LANGUAGE'}

def test_named_roles_in_compact_slash_list_are_roles_not_skills(taxonomy):
 mentions=extract(taxonomy,'Dynamics CRM / Developer / Programmer / Technical Consultant / Analyst / Architect / Application Consultant /')
 assert {'Developer','Programmer','Technical Consultant','Analyst','Architect','Application Consultant'}<={m.surface for m in mentions if m.entity_type=='ROLE'}
 assert not any(m.entity_type=='TECHNICAL_SKILL' and m.surface in {'Developer','Programmer','Analyst'} for m in mentions)

def test_nationality_guard_survives_jd_clause_partition(taxonomy):
 text='Requirements\nOur clients include Sixt Swiss telecommunication provider Sunrise Communications or French tire manufacturer Example.'
 assert not any(m.surface=='French' for m in extract(taxonomy,text))

def test_at_in_narrative_is_not_position_company_separator(taxonomy):
 text='Work Experience\no As an intern part of the Global Retail Insights team at Oracle Retail, work involved creating a data case.'
 assert not any(m.entity_type=='ROLE' and m.surface.startswith('o As') for m in extract(taxonomy,text,True))

@pytest.mark.parametrize('text',['B+ Average','A Completed','McKesson, Singapore Provident Fund, SSE Home Services'])
def test_implicit_title_excludes_grade_and_client_lists(text):assert not implicit_position(text)

@pytest.mark.parametrize('text',['Senior Software Engineer','Product Owner','Research Fellow','Lead Developer'])
def test_implicit_real_titles(text):assert implicit_position(text)
