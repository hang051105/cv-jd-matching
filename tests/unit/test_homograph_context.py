import pytest
from tests.unit.test_skill_list_context import taxonomy,extract
from app.services.extraction_context_policy import context_error

@pytest.mark.parametrize('text,surface,kind,canonical',[
 ('Flexible working hours','Flexible','SOFT_SKILL','Adaptability'),
 ('Flexible work environment','Flexible','SOFT_SKILL','Adaptability'),
 ('flexible and adaptable architecture','adaptable','SOFT_SKILL','Adaptability'),
 ('creative solutions','creative','SOFT_SKILL','Creativity'),
 ('a new business initiative','initiative','SOFT_SKILL','Initiative'),
 ('a unified analytical platform','analytical','SOFT_SKILL','Analytical Thinking'),
 ('wireless communication','communication','SOFT_SKILL','Communication'),
 ('Access to training budgets','Access','TECHNICAL_SKILL','Microsoft Access'),
 ('less busy periods','less','TECHNICAL_SKILL','Less'),
 ('Supporting Site Go-Lives','Go','TECHNICAL_SKILL','Go'),
 ('R&D organization','R','TECHNICAL_SKILL','R'),
 ('Expected Spring 2025','Spring','TECHNICAL_SKILL','Spring'),
 ('IP UNIVERSITY DELHI','IP','TECHNICAL_SKILL','Internet Protocol'),
 ('June 2008 to March 2016','June 2008 to March 2016','TECHNICAL_SKILL',None),
 ('the team on LinkedIn','the team on LinkedIn','TECHNICAL_SKILL',None),
 ('by','by','TECHNICAL_SKILL',None),
])
def test_context_error_has_reason(text,surface,kind,canonical):
 a=text.index(surface);assert context_error(text,a,a+len(surface),kind,canonical)

@pytest.mark.parametrize('text,surface,kind,canonical',[
 ('Skills: Microsoft Access','Access','TECHNICAL_SKILL','Microsoft Access'),
 ('Experience in LESS and SCSS','LESS','TECHNICAL_SKILL','Less'),
 ('Go programming language','Go','TECHNICAL_SKILL','Go'),
 ('R programming for statistics','R','TECHNICAL_SKILL','R'),
 ('r java nosql','r','TECHNICAL_SKILL','R'),
 ('c# typescript . net-core less sql-server','less','TECHNICAL_SKILL','Less'),
 ('3D Surface','3D Surface','TECHNICAL_SKILL',None),
 ('Spring Boot applications','Spring','TECHNICAL_SKILL','Spring'),
 ('TCP/IP networking','IP','TECHNICAL_SKILL','Internet Protocol'),
 ('flexible person','flexible','SOFT_SKILL','Adaptability'),
 ('creative mindset','creative','SOFT_SKILL','Creativity'),
 ('personal initiative','initiative','SOFT_SKILL','Initiative'),
 ('analytical thinking','analytical','SOFT_SKILL','Analytical Thinking'),
 ('strong communication skills','communication','SOFT_SKILL','Communication'),
 ('recruitment and sourcing experience','recruitment','TECHNICAL_SKILL','Recruitment'),
 ('Skills: ZetaForge','ZetaForge','TECHNICAL_SKILL',None),
])
def test_valid_uses_survive(text,surface,kind,canonical):
 a=text.index(surface);assert context_error(text,a,a+len(surface),kind,canonical) is None

@pytest.mark.parametrize('cv',[False,True])
def test_all_extraction_paths_reject_homographs_and_keep_real_tools(taxonomy,cv):
 text=('Skills\n' if cv else 'Requirements\n')+'Access to training budgets\nExpected Spring 2025\nSupporting Site Go-Lives\nR&D organization\nMicrosoft Access, Spring Boot, Go, R, Python, ZetaForge'
 mentions=extract(taxonomy,text,cv)
 assert not any(m.surface=='Access' and m.evidence.start<text.index('Microsoft Access') for m in mentions)
 assert not any(m.surface=='Spring' and m.evidence.start<text.index('Microsoft Access') for m in mentions)
 assert any(m.canonical_name=='Python' for m in mentions)
 assert any(m.surface=='ZetaForge' for m in mentions)
