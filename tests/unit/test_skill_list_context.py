import asyncio
import pytest
from app.domain.document import ParsedDocument
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.rjdb_experiment import ROOT

@pytest.fixture(scope='module')
def taxonomy():return asyncio.run(taxonomy_from(ROOT/'data/taxonomy_runtime/taxonomy_v4.1.0.json'))

def extract(taxonomy,text,cv=False):
 result=(CVExtractor if cv else JDExtractor)(taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='regression')
 assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in result.mentions)
 return result.mentions

@pytest.mark.parametrize('prefix',['','Requirements\n'])
def test_title_slash_list_keeps_known_technologies_without_discovering_location(taxonomy,prefix):
 mentions=extract(taxonomy,prefix+'Test Analyst / Selenium / Web Testing / HTML / JavaScript / Agile / Newcastle')
 skills=[m for m in mentions if m.entity_type=='TECHNICAL_SKILL']
 assert {'Selenium','HTML','JavaScript'}<={m.surface for m in skills}
 assert not {'Newcastle','Test Analyst'}&{m.surface for m in skills}

@pytest.mark.parametrize('term',['Developer','Test Consultant','maintain','use'])
def test_unresolved_list_does_not_promote_roles_or_bare_verbs(taxonomy,term):
 mentions=extract(taxonomy,'Requirements\nPython, '+term+', JavaScript')
 assert not any(m.surface==term and m.entity_type=='TECHNICAL_SKILL' for m in mentions)

def test_unknown_technology_still_preserved_in_real_skill_list(taxonomy):
 mentions=extract(taxonomy,'Technical skills\nPython, ZetaForge, JavaScript')
 assert any(m.surface=='ZetaForge' and m.entity_type=='TECHNICAL_SKILL' for m in mentions)

def test_geographic_tail(taxonomy):
 mentions=extract(taxonomy,'Requirements\nKnowledge of Windows and Linux to support clients throughout London and Kent.')
 assert not any(m.surface in {'London','Kent'} and m.entity_type=='TECHNICAL_SKILL' for m in mentions)

def test_dotnet_reviewed_alias_not_blocked_as_short_word(taxonomy):
 assert any(m.canonical_name=='.NET' and m.surface=='. Net' for m in extract(taxonomy,'Experience in a dynamic . Net environment.'))

@pytest.mark.parametrize('surface',['PL-SQL','Oracle PL-SQL','Oracle\nPL-SQL'])
@pytest.mark.parametrize('cv',[False,True])
def test_plsql_notation_protected_from_subterm_split(taxonomy,surface,cv):
 text=('Skills\n' if cv else 'Requirements\n')+surface+' programming'
 mentions=extract(taxonomy,text,cv)
 assert any(m.canonical_name=='PL/SQL' and m.surface==surface for m in mentions)
 assert not any(m.canonical_name=='SQL' for m in mentions)

def test_soft_skill_wrap_with_trailing_comma(taxonomy):
 text='Test Management - Resource forecasting, team sizing and budgeting, release planning, team\nmanagement, technical\nguidance to the team.'
 assert any(m.surface=='team\nmanagement' and m.canonical_name=='People Management' for m in extract(taxonomy,text,True))

def test_inline_heading_persists_for_wrapped_qualified_name(taxonomy):
 text='Technical Proficiency\nLanguages: Core Java, Oracle\nPL-SQL programming, JavaScript.'
 mentions=extract(taxonomy,text,True)
 assert any(m.surface=='Oracle\nPL-SQL' and m.canonical_name=='PL/SQL' for m in mentions)

def test_led_verb_distinguished_from_hardware(taxonomy):
 mentions=extract(taxonomy,'Led teams across disciplines.\nSkills\nLED circuits',True)
 assert not any(m.surface=='Led' and m.canonical_name=='Light-Emitting Diode (LED)' for m in mentions)
 assert any(m.surface=='LED' and m.canonical_name=='Light-Emitting Diode (LED)' for m in mentions)

def test_metadata_ends_skill_section(taxonomy):
 mentions=extract(taxonomy,'Skills\nPython\nProject 2:\nDescription:\nResponsibilities:\nImplemented services using JavaScript',True)
 assert not any(m.surface in {'Description:','Responsibilities:'} for m in mentions)
 assert any(m.canonical_name=='JavaScript' for m in mentions)

def test_author_not_discovered_as_technology(taxonomy):
 mentions=extract(taxonomy,'Publications\nJournals: H. Edelsbrunner, Dynamic Skin Triangulation',True)
 assert not any(m.surface=='H. Edelsbrunner' and m.entity_type=='TECHNICAL_SKILL' for m in mentions)

def test_rejected_access_homograph_not_left_as_unresolved_skill(taxonomy):
 mentions=extract(taxonomy,'Requirements\nKnowledge of Python and how they access, use and improve systems.')
 assert not any(m.surface=='access' and m.entity_type=='TECHNICAL_SKILL' for m in mentions)
