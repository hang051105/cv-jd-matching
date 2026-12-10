import pytest
from tests.unit.test_skill_list_context import taxonomy,extract
from app.services.cv_extractor.structural import structural_fields
from app.services.cv_extractor.structure import Item,Line
from app.services.jd_extractor.candidates import Candidate,PRIORITIES,candidate_priority,resolve

@pytest.mark.parametrize('text,canonical',[
 ('Used Java to write Batches for fetching Bulk Data.','Java'),
 ('Also made test Suites For running multiple test cases.','Test Suite'),
 ('Developed Python services at Example Company.','Python'),
 ('Implemented JavaScript applications.','JavaScript'),
 ('Đã sử dụng Python để xử lý dữ liệu.','Python'),
 ('Strong knowledge of Python and JavaScript.','Python'),
 ('Technologies: Java, Python','Java'),
])
def test_action_line_not_turned_into_position(taxonomy,text,canonical):
 mentions=extract(taxonomy,'Work Experience\n'+text,True)
 assert any(m.canonical_name==canonical and m.entity_type=='TECHNICAL_SKILL' for m in mentions)
 assert not any(m.entity_type=='ROLE' and m.surface==text.rstrip('.') for m in mentions)
 company,school,position,blocked,headers=structural_fields(Item('WORK_EXPERIENCE',[Line(0,len(text),text,'WORK_EXPERIENCE')]))
 assert not headers and position is None and not blocked

@pytest.mark.parametrize('text,position,company',[
 ('Senior Software Engineer at Example Ltd','Senior Software Engineer','Example Ltd'),
 ('Lead Developer','Lead Developer',None),
 ('Role: Applied Scientist','Applied Scientist',None),
])
def test_real_positions_still_preserved(text,position,company):
 c,_,p,_,headers=structural_fields(Item('WORK_EXPERIENCE',[Line(0,len(text),text,'WORK_EXPERIENCE')]))
 assert p==position and c==company and headers=={0}

def test_explicit_unknown_name_wins_over_broader_unresolved_list_item():
 narrow=Candidate(0,6,'TECHNICAL_SKILL',None,'UNRESOLVED','UNKNOWN_CUE',candidate_priority('UNKNOWN_CUE','design'))
 broad=Candidate(0,18,'TECHNICAL_SKILL',None,'UNRESOLVED','SOURCE_STRUCTURE',PRIORITIES['SOURCE_STRUCTURE'])
 assert resolve([broad,narrow])[0][0]==narrow

def test_cued_tool_coordination_keeps_original_priority():
 assert candidate_priority('UNKNOWN_CUE','n8n/Make/Zapier/Apps Script')==60

def test_approved_technology_remains_stronger_than_unknown_cue():
 known=Candidate(0,6,'TECHNICAL_SKILL',{'concept_id':'known'},'EXACT','TAXONOMY',PRIORITIES['TAXONOMY'])
 unknown=Candidate(0,18,'TECHNICAL_SKILL',None,'UNRESOLVED','UNKNOWN_CUE',PRIORITIES['UNKNOWN_CUE'])
 assert resolve([unknown,known])[0][0]==known

def test_go_idiom_not_language_but_genuine_go_is_preserved(taxonomy):
 mentions=extract(taxonomy,'Work Experience\nUsed Java to run all tests at one go.\nSkills\nGo',True)
 assert not any(m.surface=='go' and m.entity_type=='TECHNICAL_SKILL' for m in mentions)
 assert any(m.surface=='Go' and m.canonical_name=='Go' for m in mentions)

def test_sap_project_name_not_aurora_database(taxonomy):
 mentions=extract(taxonomy,'Work Experience\nImplemented Aurora BI (SAP) dashboards.\nSkills\nAmazon Aurora',True)
 assert not any(m.surface=='Aurora' and m.canonical_name=='Amazon Aurora' for m in mentions)
 assert any(m.surface=='Amazon Aurora' and m.canonical_name=='Amazon Aurora' for m in mentions)
