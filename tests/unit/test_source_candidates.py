import itertools
import pytest
from app.services.source_candidates import candidates,acronym_matches
from app.services.semantic.guards import equivalent_label

@pytest.mark.parametrize('head,sep',itertools.product(['Kỹ thuật: ','Phương pháp: ','Tools: ','Skills: '],[', ',' và ',' hoặc ','; ']))
def test_unseen_vocabulary_uses_structure_not_a_dictionary(head,sep):
    names=['phân tích chuỗi thời gian','đánh giá độ lệch','NebulaForge']
    text=head+sep.join(names)+'.'
    result=candidates(text)
    assert {text[x.start:x.end] for x in result}==set(names)

def test_acronyms_are_derived_from_any_approved_label():
    for acronym,label in [('CNTT','Công nghệ thông tin'),('HTTT','Hệ thống thông tin'),('CĐ','Cao đẳng'),('ĐH','Đại học'),('QLDA','Quản lý dự án')]:
        assert acronym_matches(acronym,label)
    assert not acronym_matches('IT','Công nghệ thông tin')

def test_unknown_product_is_not_replaced_by_a_nearby_technology():
    concept=dict(canonical='Python',entity_type='TECHNICAL_SKILL',aliases=[])
    assert not equivalent_label('NebulaForge',concept,translations=True)
    assert not equivalent_label('lập trình xử lý dữ liệu',concept) # matching is not translation

def test_descriptive_translation_is_allowed_without_alias():
    concept=dict(canonical='Access Control',entity_type='TECHNICAL_SKILL',aliases=[])
    assert equivalent_label('kiểm soát truy cập',concept,translations=True)

def test_compound_equivalence_name_is_preserved():
    text='Kỹ thuật: phân vùng tương đương, một phương pháp khác.'
    assert 'phân vùng tương đương' in {text[c.start:c.end] for c in candidates(text)}

@pytest.mark.parametrize('text,expected',[
    ('Tools: Photoshop (PTS), Figma', {'Photoshop (PTS)','Figma'}),
    ('Tools: Python (Django, Flask), SQL', {'Python (Django, Flask)','Django','Flask','SQL'}),
    ('Tools: Engine (module (Alpha, Beta)), SQL', {'Engine (module (Alpha, Beta))','module (Alpha, Beta)','Alpha','Beta','SQL'}),
])
def test_parenthetical_attachments_do_not_create_truncated_list_members(text,expected):
    assert {text[c.start:c.end] for c in candidates(text)}==expected
