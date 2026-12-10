"""Source-backed local contracts, not whole-JD gold."""
import asyncio
from pathlib import Path
import pytest
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json'))))

def extract(engine,text):
    r=engine.extract(text_document(text),document_id='continuation',input_context='REQUIREMENTS')
    assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in r.mentions)
    return r

def leaves(node):
    return {node.atom_id} if node.type=='ATOM' else set().union(*(leaves(c) for c in node.children))

@pytest.mark.parametrize('frame',["Bachelor's Degree or above in", "Bachelor's Degree or higher in", "Bachelor's degree of", "Bachelor's degree in"])
def test_degree_and_major_are_conjunctive(engine,frame):
    r=extract(engine,frame+' Computer Science, Information Technology.')
    mentions={m.id:m for m in r.mentions};atoms={a.id:a for a in r.requirement_atoms}
    tree=r.requirement_clauses[0].expression
    assert tree.type=='ALL_OF'
    groups=[{mentions[mid].entity_type for aid in leaves(c) for mid in atoms[aid].mention_ids} for c in tree.children]
    assert {'DEGREE'} in groups and {'MAJOR'} in groups
    assert len(r.requirement_atoms)==3

@pytest.mark.parametrize('text',["Bachelor's degree in Computer Science.","Bachelor's Degree or above in Computer Science.","Bachelor's degree of Computer Science."])
def test_terminal_major_alias_keeps_context(engine,text):
    r=extract(engine,text)
    assert any(m.entity_type=='MAJOR' and m.canonical_name=='Khoa học máy tính' and m.concept_id for m in r.mentions)

@pytest.mark.parametrize('text',['Có kinh nghiệm từ 1–3 năm sử dụng Apache Superset để xây dựng dashboard.','Có kinh nghiệm từ 1-3 năm sử dụng Apache Superset.','1–3 năm sử dụng Apache Superset.'])
def test_usage_duration_retains_upper_limit(engine,text):
    r=extract(engine,text)
    target=next(m for m in r.mentions if m.surface=='Apache Superset')
    atom=next(a for a in r.requirement_atoms if target.id in a.mention_ids)
    assert atom.skill_duration is not None
    d=atom.skill_duration
    assert (d.comparator,d.value,d.upper_value,d.unit)==('BETWEEN',1,3,'years')
    assert atom.unsupported_scope is None
    assert not any(a.category=='experience' for a in r.requirement_atoms)
    assert not any(i.mandatory and i.message.startswith(('UNSUPPORTED_QUANTITY_SCOPE:','SKILL_DURATION_BOUND:')) for i in r.review_items)

@pytest.mark.parametrize('text',['3 năm quản lý dự án sử dụng Apache Superset.','3 năm kinh nghiệm BA, sử dụng Apache Superset.','3 năm kinh nghiệm kế toán và sử dụng Apache Superset.'])
def test_usage_does_not_steal_another_objects_duration(engine,text):
    r=extract(engine,text)
    target=next(m for m in r.mentions if m.surface=='Apache Superset')
    assert all(a.skill_duration is None for a in r.requirement_atoms if target.id in a.mention_ids)

def test_later_industry_is_not_a_major(engine):
    r=extract(engine,"Bachelor's degree in Computer Science. Experience in the gaming industry is a plus.")
    assert any(m.entity_type=='MAJOR' for m in r.mentions)
    assert any(m.entity_type=='INDUSTRY' and 'gaming' in m.surface for m in r.mentions)
    assert any(c.requiredness=='PREFERRED' and 'gaming' in c.evidence[0].text for c in r.requirement_clauses)

def test_equivalent_experience_policy_is_kept(engine):
    r=extract(engine,"Bachelor's degree or equivalent experience.")
    active=leaves(r.requirement_clauses[0].expression)
    atoms=[a for a in r.requirement_atoms if a.id in active]
    assert r.requirement_clauses[0].expression.type=='ANY_OF'
    assert {a.category for a in atoms}=={'education','experience'}
    assert any(a.category=='experience' and a.resolution_status=='RESOLVED' for a in atoms)

@pytest.mark.parametrize('frame',["Bachelor's degree or above in", "Bachelor's degree in"])
def test_explicit_major_conjunction_is_not_weakened_to_a_choice(engine,frame):
    r=extract(engine,frame+' Computer Science and Information Technology.')
    tree=r.requirement_clauses[0].expression
    assert tree.type=='ALL_OF'
    def nodes(n):return [n]+[x for c in n.children for x in nodes(c)]
    assert not any(n.type in ('ANY_OF','OPEN_ANY_OF') for n in nodes(tree))

def test_recognized_major_never_erases_an_unknown_alternative(engine):
    r=extract(engine,"Bachelor's degree with a technical major in engineering or computer science.")
    assert any(m.surface=='engineering' and m.entity_type=='MAJOR' and m.concept_id is None for m in r.mentions)
    assert any(m.entity_type=='MAJOR' and m.canonical_name=='Khoa học máy tính' and m.concept_id for m in r.mentions)
    assert any(a.category=='education' and a.mention_ids and any(m.id in a.mention_ids and m.surface=='engineering' for m in r.mentions) for a in r.requirement_atoms)

@pytest.mark.parametrize('text',[
    'Tốt nghiệp Đại học chuyên ngành CNTT hoặc chuyên ngành tương đương.',
    'Tốt nghiệp chuyên ngành Điện tử viễn thông hoặc Công nghệ thông tin.',
    'Tốt nghiệp chuyên ngành CNTT hoặc các ngành liên quan.',
    "Bachelor's degree with a major in Computer Science or related field.",
])
def test_major_sibling_recovery_does_not_manufacture_grammar(engine,text):
    r=extract(engine,text)
    assert any(m.entity_type=='MAJOR' and m.concept_id for m in r.mentions)
    assert not any(m.entity_type=='MAJOR' and m.concept_id is None for m in r.mentions)
