"""Partial source-confirmed labels from JD_PIPELINE_PRINCIPLES_REVIEW_20261026.

These assert only the named spans/relations, never full-JD correctness.
"""
import asyncio
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor

@pytest.fixture(scope='module')
def runtime():
    taxonomy=asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json')))
    return JDExtractor(taxonomy)

def run(runtime,text,context='REQUIREMENTS'):
    return runtime.extract(text_document(text),document_id='contract-test',input_context=context)

def nodes(node):
    yield node
    for child in node.children:yield from nodes(child)

@pytest.mark.parametrize('text,bad',[
    ('Thành thạo Node.js và các thư viện, framework liên quan (Express, NestJS,...).','các thư viện'),
    ('Khả năng học hỏi nhanh và không ngại va chạm với các công nghệ mới.','học hỏi nhanh'),
    ('Tốt nghiệp ĐH chuyên ngành có liên quan đến máy tính và khoa học máy tính.','có'),
])
def test_untyped_proposals_are_not_forced_technical_or_grammatical_entities(runtime,text,bad):
    result=run(runtime,text)
    assert not any(m.surface==bad and (m.entity_type=='TECHNICAL_SKILL' or bad=='có') for m in result.mentions)
    assert any(bad in str(r.details) for r in result.review_items), 'Unclassified proposal must remain auditable'

def test_owner_retains_named_arguments(runtime):
    result=run(runtime,'Có khả năng thiết kế web đẹp mắt, chuẩn UX/UI, hiểu biết cơ bản về HTML/CSS là một lợi thế.')
    assert {'HTML','CSS','UX/UI'} <= {m.surface for m in result.mentions}
    for m in result.mentions:assert m.evidence.text==m.surface

def test_unheaded_explicit_applicant_requirement_is_active(runtime):
    result=run(runtime,'Tham gia phát triển hệ thống.\nTốt nghiệp Đại học chuyên ngành công nghệ thông tin;\nYêu cầu có 06 tháng kinh nghiệm trở lên;\nCó kinh nghiệm làm việc với PostgreSQL, SQL Server, MySQL.',context='AUTO')
    assert any(c.requiredness=='REQUIRED' and 'PostgreSQL' in c.evidence[0].text for c in result.requirement_clauses)

def test_preferred_tail_does_not_change_independent_required_head(runtime):
    result=run(runtime,'Có khả năng thiết kế web; hiểu biết cơ bản về HTML/CSS là một lợi thế.')
    assert any(c.requiredness=='PREFERRED' and 'HTML/CSS' in c.evidence[0].text for c in result.requirement_clauses)
    assert any(c.requiredness=='REQUIRED' and 'thiết kế web' in c.evidence[0].text for c in result.requirement_clauses)

@pytest.mark.parametrize('quantity',['3-4','2.5','5+'])
def test_duration_never_becomes_count(runtime,quantity):
    result=run(runtime,f'At least {quantity} years of experience with Python (Django, FastAPI, Flask, Node.js, React).')
    assert not any(n.type=='AT_LEAST_N' for c in result.requirement_clauses for n in nodes(c.expression))

def test_explicit_count_is_retained(runtime):
    result=run(runtime,'At least 2 of these tools (Python, Docker, Kubernetes).')
    assert any(n.type=='AT_LEAST_N' and n.min_count==2 for c in result.requirement_clauses for n in nodes(c.expression))

def test_duration_does_not_hide_local_parenthetical_or(runtime):
    result=run(runtime,'At least 3-4 years of experience with Python and (SQL or Docker).')
    assert any(n.type=='ANY_OF' for c in result.requirement_clauses for n in nodes(c.expression))
    assert not any(n.type=='AT_LEAST_N' for c in result.requirement_clauses for n in nodes(c.expression))

def test_nested_explicit_parentheses_keep_operator_scope(runtime):
    result=run(runtime,'Python and (SQL or (Docker and Kubernetes)).')
    expression=result.requirement_clauses[0].expression
    assert expression.type=='ALL_OF'
    choice=next(n for n in nodes(expression) if n.type=='ANY_OF')
    assert any(n.type=='ALL_OF' for n in choice.children)

def test_known_notation_and_unknown_named_sibling_survive(runtime):
    result=run(runtime,'Thành thạo Python, SQL, ASP.NET Core, C# và SomeNewFramework.')
    assert {'Python','SQL','ASP.NET Core','C#','SomeNewFramework'} <= {m.surface for m in result.mentions}
    assert all(m.concept_id for m in result.mentions if m.surface in {'Python','SQL','ASP.NET Core','C#'})

def test_benefits_do_not_turn_into_requirements(runtime):
    result=run(runtime,'Quyền lợi\nĐược đào tạo Python và SQL.\nGiới thiệu công ty\nCông ty có kinh nghiệm phát triển phần mềm.')
    assert not any(c.requiredness in ('REQUIRED','PREFERRED') for c in result.requirement_clauses)

def test_unknown_cue_does_not_truncate_vietnamese_noun(runtime):
    result=run(runtime,'Có hiểu biết về tin học văn phòng (MS Word, MS Excel, Outlook, Power Point ...).')
    assert not any(m.surface=='tin' and m.entity_type=='TECHNICAL_SKILL' for m in result.mentions)
    assert 'tin học văn phòng' in str([r.details for r in result.review_items]) or any('tin học văn phòng' in m.surface for m in result.mentions)

def test_understand_how_predicate_is_not_empty(runtime):
    result=run(runtime,'Hiểu cách kết nối và truy vấn dữ liệu từ các nguồn dữ liệu.')
    assert any(m.entity_type=='CAPABILITY' for m in result.mentions)
    assert any(n.type=='ATOM' for c in result.requirement_clauses for n in nodes(c.expression))

def test_existing_industry_knowledge_policy_handles_preposition(runtime):
    result=run(runtime,'Kiến thức trong lĩnh vực chứng khoán tài chính là một điểm cộng.')
    assert not any(c.requiredness in ('REQUIRED','PREFERRED') for c in result.requirement_clauses)
    assert any('chứng khoán' in str(r.details) for r in result.review_items)

def test_degree_in_separates_qualification_and_major_choices(runtime):
    result=run(runtime,'Bachelor’s or Master’s degree in Computer Science, Electrical Engineering, or a related field.')
    assert result.requirement_clauses[0].expression.type=='ALL_OF'
    mmap={m.id:m for m in result.mentions};amap={a.id:a for a in result.requirement_atoms}
    for c in result.requirement_clauses:
        for n in nodes(c.expression):
            if n.type not in ('ANY_OF','OPEN_ANY_OF'):continue
            kinds={mmap[mid].entity_type for child in n.children if child.atom_id in amap for mid in amap[child.atom_id].mention_ids}
            assert not {'DEGREE','MAJOR'}<=kinds

def test_action_object_is_not_an_unknown_professional_title(runtime):
    result=run(runtime,'Having experience working with rental and leasing systems for instances, GPUs, writing engine managers... is a plus')
    assert not any(m.surface=='writing engine managers' and m.entity_type in ('ROLE','TECHNICAL_SKILL') for m in result.mentions)
    control=run(runtime,'Experience as Engineering Manager.')
    assert any(m.entity_type=='ROLE' and 'Manager' in m.surface for m in control.mentions)

def test_proposal_repeating_resolved_span_does_not_add_mandatory_review(runtime):
    result=run(runtime,'Có kiến thức cơ bản về kiểm thử phần mềm và quy trình phát triển phần mềm. Biết viết test case, test plan là lợi thế.')
    assert {'test case','test plan'} <= {m.surface for m in result.mentions}
    reviews=[r for r in result.review_items if r.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:')]
    assert all(not r.mandatory for r in reviews)

def test_reviewed_product_alias_has_context_and_does_not_become_profession(runtime):
    candidate=JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.1.json'))))
    result=run(candidate,'Thành thạo các phần mềm thiết kế: Figma, Photoshop (PTS), Illustrator.')
    assert any(m.surface=='Illustrator' and m.canonical_name=='Adobe Illustrator' and m.normalization_method=='ALIAS' for m in result.mentions)
    negative=run(candidate,'Hiring an illustrator.')
    assert not any(m.surface.casefold()=='illustrator' and m.entity_type=='TECHNICAL_SKILL' for m in negative.mentions)

def test_taxonomy_candidate_preserves_previous_concepts():
    import json
    from data_pipeline.taxonomy_release_validation import validate_artifact
    before=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json').read_text(encoding='utf8'))
    after=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.1.json').read_text(encoding='utf8'))
    validate_artifact(after)
    previous={c['concept_id']:c for c in before['concepts']}
    changed=[c['canonical'] for c in after['concepts'] if c!=previous[c['concept_id']]]
    assert changed==['Adobe Illustrator']
    assert after['alias_count']==before['alias_count']+1

def test_jd_alias_guard_does_not_remove_cv_skill_evidence():
    from app.services.cv_extractor import CVExtractor
    taxonomy=asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.1.json')))
    result=CVExtractor(taxonomy).extract(text_document('Skills\nIllustrator'),document_id='cv-alias-control')
    assert any(m.surface=='Illustrator' and m.canonical_name=='Adobe Illustrator' for m in result.mentions)
    role=CVExtractor(taxonomy).extract(text_document('Experience\nIllustrator at Example Studio\n01/2020 - 12/2023\nCreated illustrations.'),document_id='cv-role-control')
    assert not any(m.surface=='Illustrator' and m.entity_type=='TECHNICAL_SKILL' for m in role.mentions)

def test_partial_overlap_does_not_hide_an_unclassified_argument():
    from types import SimpleNamespace
    from app.services.jd_extractor.admission import proposal_explanation
    text='chưa phân loại Python'
    mention=SimpleNamespace(id='python',concept_id='python',evidence=SimpleNamespace(start=text.index('Python'),end=len(text)))
    covered,residual,explained=proposal_explanation({'surface':text,'start':0,'end':len(text)},[mention])
    assert covered==['python'] and 'chưa phân loại' in residual and not explained
