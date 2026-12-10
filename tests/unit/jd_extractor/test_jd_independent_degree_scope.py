"""Independent degree clauses must not become experience objects."""
import pytest
from tests.unit.jd_extractor.test_jd_leading_duration_scope import extract
from tests.unit.jd_extractor.test_full_it_industry_knowledge import taxonomy_full11

@pytest.mark.parametrize('text',[
 "Bachelor's degree in Computer Science. 3+ years of experience.",
 'Nam, Tốt nghiệp đại học - Có kinh nghiệm 2 năm trở lên',
 'Tốt nghiệp đại học; Có từ 2 năm kinh nghiệm.',
 'At least 2 years experience. A Bachelor degree is required.',
])
def test_separate_education_and_generic_experience_keep_independent_scope(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 atoms=[a for a in jd.requirement_atoms if a.experience_constraint]
 assert atoms and all(a.unsupported_scope is None for a in atoms)

@pytest.mark.parametrize('text',[
 "Bachelor's degree in Computer Science. Prior experience of at least 2 years in QuantumTool.",
 'Prior experience of at least 2 years in QuantumTool. A Bachelor degree is required.',
 'Tốt nghiệp đại học - Kinh nghiệm tối thiểu 2 năm ở công ty phần mềm.',
])
def test_education_boundary_does_not_erase_named_experience_scope(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 assert any(a.unsupported_scope or a.skill_duration for a in jd.requirement_atoms)
