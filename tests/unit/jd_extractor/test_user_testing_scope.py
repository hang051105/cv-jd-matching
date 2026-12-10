import asyncio
import pytest
from scripts.benchmark_extraction import taxonomy_from
from app.domain.document import ParsedDocument
from app.services.jd_extractor import JDExtractor

@pytest.fixture(scope='module')
def real_taxonomy():
    return asyncio.run(taxonomy_from('data/taxonomy_runtime/taxonomy_v3.9.0.json'))

def extract(t,text):
    return JDExtractor(t).extract(ParsedDocument(canonical_text='Yêu cầu\n'+text,parsing_method='TEXT'),document_id='scope-test')

def nodes(n):
    return [n,*[v for c in n.children for v in nodes(c)]]

def test_equivalence_in_technique_name_is_not_a_choice(real_taxonomy):
    r=extract(real_taxonomy,'Nắm vững kỹ thuật thiết kế test case: phân vùng tương đương, giá trị biên, bảng quyết định, chuyển trạng thái.')
    assert {'phân vùng tương đương','giá trị biên','bảng quyết định','chuyển trạng thái'} <= {m.surface for m in r.mentions}
    assert all(m.concept_id is None for m in r.mentions if m.surface!='test case')
    assert all(a.qualifier=='NORMAL' for a in r.requirement_atoms)
    assert not any(n.type=='OPEN_ANY_OF' for n in nodes(r.requirement_tree))

def test_postman_equivalence_does_not_make_sql_optional(real_taxonomy):
    r=extract(real_taxonomy,'Kiểm thử API (Postman hoặc tương đương), biết SQL cơ bản để đối chiếu dữ liệu PostgreSQL')
    tree=r.requirement_clauses[0].expression
    assert tree.type=='ALL_OF'
    opened=[n for n in nodes(tree) if n.type=='OPEN_ANY_OF'];assert len(opened)==1
    ids={n.atom_id for n in nodes(opened[0]) if n.atom_id}
    mids={mid for a in r.requirement_atoms if a.id in ids for mid in a.mention_ids}
    assert {m.canonical_name for m in r.mentions if m.id in mids}=={'Postman'}

def test_education_abbreviations_and_scoped_related_major(real_taxonomy):
    r=extract(real_taxonomy,'Tốt nghiệp CĐ/ĐH ngành CNTT hoặc liên quan.')
    assert {m.canonical_name for m in r.mentions}=={'Cao đẳng','Đại học','Công nghệ thông tin'}
    tree=r.requirement_clauses[0].expression
    assert tree.type=='ALL_OF';assert [c.type for c in tree.children]==['ANY_OF','OPEN_ANY_OF']
    for m in r.mentions:assert m.evidence.text==m.surface

def test_devtools_panels_do_not_become_networking(real_taxonomy):
    r=extract(real_taxonomy,'Biết dùng DevTools trình duyệt để xem network, console khi báo lỗi.')
    assert [m.surface for m in r.mentions]==['DevTools']
    assert r.mentions[0].concept_id is None  # Do not invent Chrome/Flutter identity.

def test_testing_platform_alternatives_preserve_minimum_experience(real_taxonomy):
    r=extract(real_taxonomy,'Tối thiểu 1 năm kinh nghiệm kiểm thử phần mềm web hoặc mobile.')
    tree=r.requirement_tree
    assert tree.type=='ALL_OF';assert any(n.type=='ANY_OF' for n in nodes(tree))
    # P-JD: Software Testing is a technical concept; keep its scoped duration
    # rather than silently scoring unrestricted employment experience.
    assert not any(a.experience_constraint for a in r.requirement_atoms)
    assert any(a.skill_duration and a.skill_duration.value==1 for a in r.requirement_atoms)
    assert any(i.message.startswith('SKILL_DURATION_BOUND:') and i.mandatory for i in r.review_items)
    assert {'web','mobile'} <= {m.surface for m in r.mentions}

def test_device_test_environments_are_not_lost(real_taxonomy):
    r=extract(real_taxonomy,'Đã kiểm thử ứng dụng iOS/Android trên simulator, emulator và thiết bị thật.')
    assert {'simulator','emulator','thiết bị thật'} <= {m.surface for m in r.mentions}
    assert r.requirement_clauses[0].expression.children[0].type=='ANY_OF'


def test_source_identifier_keeps_exact_taxonomy_match_before_semantic(real_taxonomy):
    r=extract(real_taxonomy,'Biết sử dụng Python để xử lý dữ liệu.')
    python=next(m for m in r.mentions if m.surface=='Python')
    assert python.concept_id and python.normalization_method=='EXACT'
