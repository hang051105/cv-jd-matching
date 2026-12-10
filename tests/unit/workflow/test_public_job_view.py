from types import SimpleNamespace
from app.domain.document import ParsedDocument
from app.services.applications.public_job_view import public_sections, public_metadata

def test_public_view_reuses_sections_and_reviewed_requiredness_without_changing_source():
 text='Mô tả công việc\nBuild systems\nYêu cầu ứng viên\nDocker\nƯu tiên\nPython\nQuyền lợi\nInsurance\nĐịa điểm làm việc\nHà Nội'
 doc=SimpleNamespace(id='doc',raw_text=text,canonical_text=text,blocks=[],sections=[],parsing_method='TEXT')
 start=text.index('Docker')
 clause=SimpleNamespace(requiredness=SimpleNamespace(value='PREFERRED'),evidence=[SimpleNamespace(document_id='doc',start=start,end=start+6)])
 version=SimpleNamespace(requirement_clauses=[clause],requirement_atoms=[])
 rows=public_sections(doc,version)
 groups={r['kind']:r['items'] for r in rows}
 assert groups['description']==[{'text':'Build systems','requiredness':None}]
 assert groups['requirements']==[{'text':'Docker','requiredness':'PREFERRED'},{'text':'Python','requiredness':'PREFERRED'}]
 assert groups['benefits'][0]['text']=='Insurance'
 assert groups['information'][0]['text']=='Hà Nội'
 assert doc.canonical_text==text
 assert public_metadata(version)==[]

def test_public_view_does_not_invent_requiredness_for_mixed_reviewed_clause():
 text='Yêu cầu ứng viên\nDocker and Python';start=text.index('Docker')
 doc=SimpleNamespace(id='doc',raw_text=text,canonical_text=text,blocks=[],sections=[],parsing_method='TEXT')
 evidence=[SimpleNamespace(document_id='doc',start=start,end=len(text))]
 version=SimpleNamespace(requirement_clauses=[SimpleNamespace(requiredness=SimpleNamespace(value=l),evidence=evidence) for l in ['REQUIRED','PREFERRED']])
 assert public_sections(doc,version)[0]['items'][0]['requiredness'] is None
