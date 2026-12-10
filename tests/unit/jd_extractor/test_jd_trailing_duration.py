"""Duration prose must not swallow a skill or become a fake technical skill."""
import pytest
from tests.campaign_fixtures import source_input
from app.services.jd_extractor import JDExtractor
from scripts.evaluation_integrity import text_document
from tests.unit.jd_extractor.test_full_it_industry_knowledge import taxonomy_full11

def extract(taxonomy,text):
 return JDExtractor(taxonomy).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS')

@pytest.mark.parametrize('text,years',[
 ('Có kinh nghiệm làm việc ít nhất 1 năm.',1),
 ('Kinh nghiệm làm việc tối thiểu 2 năm.',2),
 ('Có 2 năm kinh nghiệm làm việc.',2),
])
def test_generic_work_duration_is_experience_not_an_unknown_skill(taxonomy_full11,text,years):
 jd=extract(taxonomy_full11,text)
 assert not any(m.entity_type=='TECHNICAL_SKILL' for m in jd.mentions)
 assert len(jd.requirement_atoms)==1
 atom=jd.requirement_atoms[0]
 assert atom.category=='experience' and atom.experience_constraint.duration.value==years
 assert atom.experience_constraint.role_mention_id is None

@pytest.mark.parametrize('term,minimum',[('lập trình',1),('Python',2),('QuantumTool',2)])
def test_named_skill_keeps_its_trailing_duration_without_swallowing_quantity(taxonomy_full11,term,minimum):
 text=f'Có kinh nghiệm {term} {minimum} năm trở lên.'
 jd=extract(taxonomy_full11,text)
 assert any(m.surface==term for m in jd.mentions)
 atom=next(a for a in jd.requirement_atoms if a.skill_duration)
 assert atom.skill_duration.value==minimum and atom.skill_duration.comparator=='GTE'
 assert not atom.skill_duration.comparator_inferred
 assert not any(a.experience_constraint for a in jd.requirement_atoms)

def test_explicit_prefix_and_adjacent_skill_are_preserved(taxonomy_full11):
 jd=extract(taxonomy_full11,'Có kinh nghiệm Python ít nhất 2 năm. SQL required.')
 assert any(m.surface=='Python' for m in jd.mentions) and any(m.surface=='SQL' for m in jd.mentions)
 assert any(a.skill_duration and a.skill_duration.value==2 for a in jd.requirement_atoms)

def test_interview_placeholder_is_retained_metadata_without_hiding_python(taxonomy_full11):
 text='Và những yêu cầu khác sẽ được trao đổi trong lúc phỏng vấn.'
 jd=extract(taxonomy_full11,text+'\nPython required.')
 assert any(r.message.startswith('NON_SCORING_METADATA:') and r.details['evidence']['text']==text for r in jd.review_items)
 assert len(jd.requirement_atoms)==1 and any(m.surface=='Python' for m in jd.mentions)

@pytest.mark.parametrize('text',['Kỹ năng phỏng vấn ứng viên và Python.','Các yêu cầu khác: Python.'])
def test_real_interview_capability_and_named_requirement_are_not_placeholder(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 assert jd.requirement_clauses and any(m.surface=='Python' for m in jd.mentions)
 assert not any(r.message.startswith('NON_SCORING_METADATA:') for r in jd.review_items)

@pytest.mark.parametrize('identifier',['tinix-b72b39fe3766d1739916ecdd','tinix-91ba092b40a5a8704cf0e77a'])
def test_real_inline_checkmarks_are_independent_source_bullets(taxonomy_full11,identifier):
 row=source_input('test_jd_trailing_duration',identifier)
 jd=extract(taxonomy_full11,row['text'])
 assert row['text'].count('✓')>=2
 assert len(jd.requirement_clauses)>=row['text'].count('✓')
 assert all(not any('✓' in e.text for e in c.evidence) for c in jd.requirement_clauses)

@pytest.mark.parametrize('marker',['✓','✔'])
def test_checkmarks_preserve_dot_names_and_source_offsets(taxonomy_full11,marker):
 text=f'{marker} Python required. {marker} .NET required.'
 jd=extract(taxonomy_full11,text)
 assert len(jd.requirement_clauses)==2
 assert any(m.surface=='.NET' for m in jd.mentions)
 for c in jd.requirement_clauses:
  for e in c.evidence:assert text[e.start:e.end]==e.text and marker not in e.text

def test_checkmark_inside_a_product_identifier_is_not_a_bullet(taxonomy_full11):
 text='Knowledge of ACME✓Tool.'
 jd=extract(taxonomy_full11,text)
 assert len(jd.requirement_clauses)==1
 assert any('ACME✓Tool' in e.text for c in jd.requirement_clauses for e in c.evidence)
