"""Editorial repair unblocks valid JDs without bypassing genuine review gates."""
import asyncio
from pathlib import Path
import pytest
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from scripts.remaining_jd_audit import primary_gate

@pytest.fixture(scope='module')
def engine():return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json'))))

@pytest.mark.parametrize('label',['Educational Background:','Required skills & experiences','TECHNICAL SKILLS & EXPERIENCE:',
 'General qualifications','Qualifications and Skills:','Yêu cầu chung:','Năng lực/Kỹ năng:'])
def test_real_requirement_beneath_editorial_heading_can_pass(engine,label):
 text=label+'\nPython'
 r=engine.extract(text_document(text),document_id='editorial',input_context='AUTO')
 assert primary_gate(r,text)=='PASS'
 assert len(r.requirement_atoms)==1 and len(r.requirement_clauses)==1
 assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in r.mentions)

@pytest.mark.parametrize('tail',['Nice-to-Have Qualifications:\nDocker','Điểm cộng nếu bạn có:\nDocker',
 'Additional Information\nPlease apply by email.','What do we offer?\nWe provide insurance.'])
def test_editorial_tail_does_not_block_valid_jd(engine,tail):
 text='Requirements\nPython\n'+tail
 r=engine.extract(text_document(text),document_id='editorial',input_context='AUTO')
 assert primary_gate(r,text)=='PASS'
 assert all(c.expression.type!='AMBIGUOUS' for c in r.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED'))


def test_unknown_real_requirement_still_blocks(engine):
 text='Required skills & experiences\nPython and AlienTool'
 r=engine.extract(text_document(text),document_id='editorial',input_context='AUTO')
 assert primary_gate(r,text)!='PASS'
 assert any(m.surface=='AlienTool' for m in r.mentions)

@pytest.mark.parametrize('text,value,upper',[
 ('At least 1 year of commercial experience with NodeJS',1,None),
 ('At least 3 years of commercial experience with Python',3,None),
 ('1-3 years of commercial experience with Python',1,3),
 ('At most 2 years of commercial experience with Python',2,None),
])
def test_commercial_modifier_keeps_duration_bound_to_named_skill(engine,text,value,upper):
 r=engine.extract(text_document(text),document_id='commercial',input_context='REQUIREMENTS')
 assert primary_gate(r,text)=='PASS'
 assert len(r.requirement_atoms)==1
 atom=r.requirement_atoms[0]
 assert atom.skill_duration and atom.skill_duration.value==value and atom.skill_duration.upper_value==upper
 assert atom.experience_constraint is None and atom.unsupported_scope is None
 if text.startswith('At most'):assert atom.skill_duration.comparator=='LTE'


def test_repeated_known_argument_in_coordinated_abilities_is_preserved(engine):
 text='Requirements\nPython\nIt is a big plus if you:\nAbility to build a new Storybook or write a Storybook.'
 r=engine.extract(text_document(text),document_id='ability',input_context='AUTO')
 named=[m for m in r.mentions if m.surface=='Storybook' and m.concept_id]
 assert len(named)==2
 assert all('CAPABILITY_ARGUMENT' in m.detection_reasons for m in named)
 assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in named)
 caps=[m for m in r.mentions if m.entity_type=='CAPABILITY']
 assert len(caps)==2
 assert not any(mid in {m.id for m in named} for a in r.requirement_atoms for mid in a.mention_ids)
