"""Editorial headings set section scope; they are never empty requirements."""
import pytest
from app.services.jd_extractor.structure import section_name

REQUIRED=['Educational Background:','Required skills & experiences','TECHNICAL SKILLS & EXPERIENCE:',
 'General qualifications','Qualifications and Skills:','Education & Experience:',
 'Yêu cầu chung:','Năng lực/Kỹ năng:','1. Kiến thức bắt buộc:','Requirement']
PREFERRED=['Nice-to-Have Qualifications:','Nice-to-Have Skills:','Desirable Skills:',
 'Preferred Skills (Optional):',"It's a big plus if you:",'Extra credit if you:',
 'Điểm cộng nếu bạn có:','Ưu tiên (điểm cộng) nếu ứng viên có:','4/ Ưu tiên (Điểm cộng):',
 'Kiến thức nâng cao (lợi thế):']
NONREQ=[('Additional Information','information'),('CONTACT','information'),
 ('Hồ sơ bao gồm:','information'),('Chế độ lương và đãi ngộ:','benefits'),
 ('What do we offer?','benefits')]

@pytest.mark.parametrize('label',REQUIRED)
def test_required_heading_is_scope_not_ambiguous_atom(extract,label):
 assert section_name(label) in ('requirements','technical_skills')
 r=extract(label+'\nPython')
 assert len(r.requirement_clauses)==1
 assert r.requirement_clauses[0].expression.type=='ATOM'
 assert r.requirement_clauses[0].requiredness=='REQUIRED'
 assert r.mentions[0].surface=='Python'

@pytest.mark.parametrize('label',PREFERRED)
def test_preferred_heading_keeps_following_skill_optional(extract,label):
 assert section_name(label)=='preferred'
 r=extract('Requirements\nPython\n'+label+'\nDocker')
 assert len(r.requirement_clauses)==2
 assert [c.requiredness.value for c in r.requirement_clauses]==['REQUIRED','PREFERRED']
 assert all(c.expression.type=='ATOM' for c in r.requirement_clauses)

@pytest.mark.parametrize('label,kind',NONREQ)
def test_nonrequirement_heading_ends_prior_requirement_scope(extract,label,kind):
 assert section_name(label)==kind
 r=extract('Requirements\nPython\n'+label+'\nDocker')
 active=[c for c in r.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED')]
 assert len(active)==1
 assert all(c.expression.type!='AMBIGUOUS' for c in active)

@pytest.mark.parametrize('text',['Required skills: Python','Preferred skills: Docker','Education in Computer Science',
 'Experience with Python and SQL','Nice-to-have Kubernetes knowledge','Yêu cầu chung: thành thạo Python'])
def test_real_content_is_not_consumed_as_whole_heading(text):
 assert section_name(text) is None


def test_inline_skill_content_is_preserved(extract):
 r=extract('Requirements\nRequired skills: Python\nPreferred skills: Docker')
 assert {'Python','Docker'}<={m.surface for m in r.mentions}
