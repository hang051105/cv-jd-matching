"""Source-derived generic employment controls for conservative scope review."""
import pytest
from tests.unit.jd_extractor.test_jd_leading_duration_scope import extract
from tests.unit.jd_extractor.test_full_it_industry_knowledge import taxonomy_full11

@pytest.mark.parametrize('text',[
 'Có từ ít nhất 2 năm kinh nghiệm trở lên',
 'Ưu tiên có kinh nghiệm 01 năm .',
 'đã có kinh nghiệm làm việc trên 1 năm',
 'trên 1 năm kn',
 'Nam, có kinh nghiệm từ 1-2 năm trở lên.',
 'Nhiệt tình, trách nhiệm với công việc Từ 3 năm kinh nghiệm.',
 'Có 1 năm kinh nghiệm - Ưu tiên đọc hiểu, viết tốt tiếng Anh.',
 'Ưu tiên ứng viên có kinh nghiệm trên 1 năm - Chi tiết trao đổi khi phỏng vấn',
 'Yêu cầu kinh nghiệm: 0-2 năm',
 'Yêu cầu kinh nghiệm 3 năm Có thể gắn bó lâu dài với công ty Tinh thần làm việc trách nhiệm',
 'Nam Kinh nghiệm 6 tháng Chấp nhận sinh viên mới ra trường Tốt nghiệp trung cấp, cao đẳng Sức khỏe tốt',
 'Tiếng Anh đọc hiểu Kinh nghiệm ít nhất 03 năm',
 'Tốt nghiệp đại học và đã có kinh nghiệm trên 1 năm trở lên - Tận tâm với công việc.',
 'Kinh nghiệm từ 1 năm trở lên -Tốt nghiệp Cao đẳng trở lên',
 'Yêu cầu kinh nghiệm 3 năm Kỹ năng giao tiếp tốt',
 'Kinh nghiệm: 2 năm trở lên Chủ động trong công việc và có trách nhiệm',
 'Kinh nghiệm từ 3 năm trở lên Cẩn thận, siêng năng, nhiệt tình',
 'Có kinh nghiệm 1 năm trở lên Ham học hỏi Chịu khó, chịu được áp lực công việc',
 'Có tối thiểu 1 năm kinh nghiệm Thời gian làm việc: 8h-17h',
])
def test_generic_duration_is_not_blocked_by_modifiers_or_independent_prose(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 atoms=[a for a in jd.requirement_atoms if a.experience_constraint]
 assert atoms and all(a.unsupported_scope is None for a in atoms)

@pytest.mark.parametrize('text',[
 'At least 3 years of development experience.',
 'Prior experience of at least 2 years in QuantumTool.',
 'Kinh nghiệm tối thiểu 2 năm ở công ty phần mềm.',
 'At least 2 years experience - working with QuantumTool.',
 'QuantumTool 2 years of experience.',
 'At least 2 years experience in QuantumTool Có thể làm việc theo ca.',
])
def test_unknown_professional_scope_is_preserved(taxonomy_full11,text):
 jd=extract(taxonomy_full11,text)
 assert any(a.unsupported_scope or a.skill_duration for a in jd.requirement_atoms)

def test_clock_field_retains_metadata_source_and_never_becomes_a_skill(taxonomy_full11):
 text='Có tối thiểu 1 năm kinh nghiệm Thời gian làm việc: 8h-17h'
 jd=extract(taxonomy_full11,text)
 assert not any('8h' in m.surface for m in jd.mentions)
 evidence=[r.details['evidence'] for r in jd.review_items if r.message.startswith('NON_SCORING_METADATA:')]
 assert any(e['text']=='Thời gian làm việc: 8h-17h' and text[e['start']:e['end']]==e['text'] for e in evidence)
