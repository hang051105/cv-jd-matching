import pytest
from app.domain.document import ParsedDocument
from app.services.jd_extractor.structure import segment, requiredness, is_metadata

def clauses(text,context='REQUIREMENTS'):
 return [(text[s.start:s.end],s.section,requiredness(text[s.start:s.end],s.section).value) for s in segment(ParsedDocument(canonical_text=text,parsing_method='TEXT'),input_context=context)]

def test_full02_sentence_scope_and_protected_notation():
 text='Strong SQL skills. Hands-on experience with BI tools (Power BI, Tableau, or Qlik). Familiarity with cloud platforms (e.g., AWS). Familiarity with Bravo ERP is a plus.'
 rows=clauses(text)
 assert len(rows)==4
 assert rows[-1][2]=='PREFERRED'
 assert all(r[2]=='REQUIRED' for r in rows[:-1])
 assert len(clauses('Proficient in Node.js, .NET, CI/CD (e.g., AWS or Azure). Knowledge of SQL.'))==2

def test_full08_inline_labels_keep_quantity_span():
 text="Education: Bachelor's degree. Experience: Minimum of 02 -03 years in HR analytics. Technical Skills: Proficient in SQL."
 rows=clauses(text)
 assert any(r[0]=='Minimum of 02 -03 years in HR analytics.' and r[2]=='REQUIRED' for r in rows)
 assert not any('Education:' in r[0] for r in rows)

@pytest.mark.parametrize('text',['Có laptop cá nhân','Độ tuổi từ 20–35','Working hours: 9AM - 6PM'])
def test_full07_metadata(text):
 assert is_metadata(text)
 assert clauses(text)[0][2]=='INFORMATIONAL'

def test_full07_unknown_custom_requirement_stays_active():
 assert clauses('Có khả năng điều khiển thiết bị Quantum')[0][2]=='REQUIRED'

@pytest.mark.parametrize('heading',["Here’s what we’d love to see:",'The Senior React Native Developer must have the following key skills:'])
def test_full12_transition(heading):
 rows=clauses('Build software\n'+heading+'\nStrong SQL skills\nBenefits\nAWS training','AUTO')
 assert next(r for r in rows if 'Strong SQL' in r[0])[2]=='REQUIRED'
 assert rows[-1][2]=='INFORMATIONAL'

def test_full12_unheaded_cluster():
 rows=clauses('Phát triển giao diện HTML\n\nTối thiểu 2 năm kinh nghiệm Front-End Developer.\nThành thạo HTML5, CSS3 và JavaScript.\nLương Net 20M\nNghỉ phép 12 ngày','AUTO')
 assert rows[0][2]=='INFORMATIONAL'
 assert rows[1][2]==rows[2][2]=='REQUIRED'
 assert rows[-1][2]=='INFORMATIONAL'

@pytest.mark.parametrize('context',['AUTO','REQUIREMENTS'])
def test_full13_offered_training(context):
 rows=clauses('Requirements\nSQL\nĐÃI NGỘ\nĐược đào tạo tiếng Nhật miễn phí tại công ty.\nCơ hội hỗ trợ thi chứng chỉ AWS.',context)
 assert rows[0][2]=='REQUIRED'
 assert all(r[2]=='INFORMATIONAL' for r in rows[1:])
 assert clauses('Có khả năng đào tạo nhân viên')[0][2]=='REQUIRED'
