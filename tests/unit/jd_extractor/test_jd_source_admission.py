"""Partial source assertions; never whole-JD gold."""
import asyncio
from pathlib import Path
import pytest
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.fixture(scope='module')
def runtime():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json'))))

def run(runtime,text):
    r=runtime.extract(text_document(text),document_id='source-admission',input_context='REQUIREMENTS')
    assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in r.mentions)
    return r

def active(r):
    ids={mid for a in r.requirement_atoms for mid in a.mention_ids}
    return [m for m in r.mentions if m.id in ids]

@pytest.mark.parametrize('text,names',[
    ('Có khả năng làm được cả Frontend, Backend, web API...',{'Frontend','Backend','web API'}),
    ('Có khả năng làm việc với SQL Server.',{'SQL Server'}),
    ('Ability to use Python and SQL.',{'Python','SQL'}),
])
def test_usage_head_is_not_an_additional_capability(runtime,text,names):
    r=run(runtime,text)
    assert names <= {m.surface for m in active(r)}
    assert not any(m.entity_type=='CAPABILITY' for m in active(r))

def test_action_with_known_technical_object_uses_the_technical_criterion(runtime):
    r=run(runtime,'Ability to document and troubleshoot SQL errors.')
    assert not any(m.entity_type=='CAPABILITY' and 'troubleshoot' in m.surface for m in active(r))
    assert any(m.surface=='SQL' and m.concept_id for m in active(r))

@pytest.mark.parametrize('text,required,preferred',[
    ('Có kinh nghiệm trên nền tảng .NET -Có kiến thức tốt về C#, ASP.NET MVC … -Có khả năng làm việc với SQL Server -Thành thạo HTML, CSS, JavaScript',{'SQL Server','HTML','CSS','JavaScript'},set()),
    ('Có khả năng làm việc với cơ sở dữ liệu: MySQL, SQL - Ưu tiên biết thiết kế đồ họa, Autocad…',{'MySQL','SQL'},{'Autocad'}),
])
def test_flattened_bullets_preserve_independent_intent(runtime,text,required,preferred):
    r=run(runtime,text);mmap={m.id:m for m in r.mentions};amap={a.id:a for a in r.requirement_atoms}
    def ids(n):
        return [n.atom_id] if n.type=='ATOM' else [a for c in n.children for a in ids(c)]
    modes={}
    for c in r.requirement_clauses:
        modes.setdefault(c.requiredness,set()).update(mmap[mid].surface for aid in ids(c.expression) for mid in amap[aid].mention_ids)
    assert required <= modes.get('REQUIRED',set())
    assert preferred <= modes.get('PREFERRED',set())
    assert not any(m.entity_type=='CAPABILITY' and ('-Thành thạo' in m.surface or '- Ưu tiên' in m.surface) for m in r.mentions)

@pytest.mark.parametrize('text,industry',[
    ('Experience in the gaming industry is a plus.','gaming'),
    ('Experience in the logistics or transportation industry is a plus.','logistics'),
    ('Experience in the healthcare industry is preferred.','healthcare'),
])
def test_preference_tail_is_not_an_industry(runtime,text,industry):
    r=run(runtime,text)
    assert not any(m.entity_type=='INDUSTRY' and m.surface.casefold().startswith('is ') for m in r.mentions)
    assert any(industry in m.surface.casefold() for m in r.mentions)
    assert all(c.requiredness=='PREFERRED' for c in r.requirement_clauses)

def test_degree_of_owns_major(runtime):
    r=run(runtime,'Degree : Bachelor’s degree of Information Technology or equivalent.')
    assert any(m.entity_type=='DEGREE' and m.concept_id for m in r.mentions)
    assert any(m.entity_type=='MAJOR' and m.surface=='Information Technology' and m.concept_id for m in r.mentions)
    assert not any(m.entity_type=='INDUSTRY' for m in r.mentions)
    assert not any(i.mandatory and i.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:') for i in r.review_items)

def test_specialist_english_is_not_a_major(runtime):
    r=run(runtime,'Có kỹ năng tư duy logic, giải quyết vấn đề, đọc hiểu tiếng Anh chuyên ngành tốt.')
    assert any(m.entity_type=='LANGUAGE' for m in r.mentions)
    assert not any(m.entity_type=='MAJOR' for m in r.mentions)

@pytest.mark.parametrize('text,name',[
    ('Proficient with tools such as Oracle SQL Developer, Eclipse and Git.','Oracle SQL Developer'),
    ('Thành thạo các công cụ: Google Tag Manager, Python.','Google Tag Manager'),
])
def test_tool_list_does_not_manufacture_job_titles(runtime,text,name):
    r=run(runtime,text)
    assert any(m.surface==name and m.entity_type=='TECHNICAL_SKILL' for m in active(r))
    assert not any(m.surface==name and m.entity_type=='ROLE' for m in r.mentions)

def test_real_professional_title_is_kept(runtime):
    r=run(runtime,'2 years as Engineering Manager.')
    assert any(m.entity_type=='ROLE' and 'Manager' in m.surface for m in r.mentions)
    assert any(a.experience_constraint and a.experience_constraint.role_mention_id for a in r.requirement_atoms)

@pytest.mark.parametrize('text,bad',[
    ('Ngoại ngữ: Không yêu cầu, có tiếng Nhật là lợi thế.','Không yêu cầu'),
    ('Good experience with Java programming language: Object Oriented analysis, design and development.','Object Oriented analysis'),
])
def test_language_label_is_not_an_exemption_or_programming_object(runtime,text,bad):
    r=run(runtime,text)
    assert not any(m.entity_type=='LANGUAGE' and m.surface==bad for m in r.mentions)
    if 'tiếng Nhật' in text:
        assert any(m.entity_type=='LANGUAGE' and 'Nhật' in m.surface for m in r.mentions)
        assert any(c.requiredness=='PREFERRED' and 'tiếng Nhật' in c.evidence[0].text for c in r.requirement_clauses)
    else:
        assert any(m.surface=='Java' and m.concept_id for m in r.mentions)

@pytest.mark.parametrize('text',[
    'Hiểu biết cơ bản về HTML/CSS là một lợi thế.',
    'Thành thạo SQL để truy xuất dữ liệu.',
    "Bachelor's degree in Computer Science or related field.",
])
def test_understood_cues_and_qualifiers_do_not_require_duplicate_review(runtime,text):
    r=run(runtime,text)
    assert r.requirement_atoms
    assert not any(i.mandatory and i.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:') for i in r.review_items)

def test_unknown_argument_is_not_hidden_by_known_name(runtime):
    r=run(runtime,'Thành thạo SQL và kỹ thuật chưa phân loại là một lợi thế.')
    assert any(i.mandatory and not i.resolved and i.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:') for i in r.review_items) or any(not m.concept_id for m in active(r))
    assert any(m.surface=='SQL' and m.concept_id for m in r.mentions)

def test_development_team_is_partner_context(runtime):
    r=run(runtime,'Ability to collaborate with Back-End Web Development teams.')
    assert any(m.canonical_name=='Hợp tác' for m in active(r))
    assert all(a.category=='soft_skill' for a in r.requirement_atoms)

def test_notation_and_new_tool_sibling_survive(runtime):
    r=run(runtime,'Ability to use Python, SQL, Node.js, C#, C++ and SomeNewFramework.')
    assert {'Python','SQL','Node.js','C#','C++','SomeNewFramework'} <= {m.surface for m in active(r)}
    assert any(m.surface=='SomeNewFramework' and not m.concept_id for m in r.mentions)

@pytest.mark.parametrize('text',[
    'Có kiến thức tốt về C#, ASP.NET MVC …',
    'Hiểu biết cơ bản về HTML/CSS là một lợi thế.',
])
def test_explained_name_and_punctuation_do_not_create_mandatory_discovery_review(runtime,text):
    r=run(runtime,text)
    assert r.requirement_atoms
    assert not any(i.mandatory and i.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:') for i in r.review_items)

def test_student_preference_is_metadata_but_neighbor_skill_is_required(runtime):
    r=run(runtime,'Ưu tiên các bạn sinh viên mới ra trường - Có kiến thức về LAN.')
    assert not any(c.requiredness in ('REQUIRED','PREFERRED') and 'sinh viên' in c.evidence[0].text for c in r.requirement_clauses)
    assert any(c.requiredness=='REQUIRED' and 'LAN' in c.evidence[0].text for c in r.requirement_clauses)

def test_recovering_one_bullet_does_not_erase_other_layout_or_known_objects(runtime):
    text='Thành thạo Python. - Có kinh nghiệm SQL. - Ưu tiên biết Docker. - Thành thạo C#.'
    r=run(runtime,text)
    assert {'Python','SQL','Docker','C#'} <= {m.surface for m in active(r)}
    assert any(c.requiredness=='PREFERRED' and 'Docker' in c.evidence[0].text for c in r.requirement_clauses)
    assert any(c.requiredness=='REQUIRED' and 'C#' in c.evidence[0].text for c in r.requirement_clauses)

def test_related_field_of_a_later_experience_requirement_is_not_covered_by_degree():
    from types import SimpleNamespace
    from app.services.jd_extractor.admission import proposal_explanation
    from app.services.jd_extractor.source_frames import build_source_frame
    text="Bachelor's degree in Computer Science, experience with a related field."
    a=text.index('Computer Science');b=a+len('Computer Science')
    major=SimpleNamespace(id='cs',concept_id='cs',entity_type='MAJOR',evidence=SimpleNamespace(start=a,end=b))
    start=text.index('related');end=start+len('related')
    _,residual,explained=proposal_explanation(dict(start=start,end=end,surface=text[start:end]),[major],build_source_frame(text,0,'requirements'))
    assert not explained and residual=='related'

def test_named_certificate_level_is_not_a_bullet_or_professional_title(runtime):
    text=('Có các chứng chỉ của các nhà cung cấp dịch vụ cloud như '
          'AWS Certified Solutions Architect - Associate, AWS Certified Security - Specialty, '
          'AWS Certified Solutions Architect - Professional là một lợi thế.')
    r=run(runtime,text)
    assert not any(m.entity_type=='ROLE' and 'Architect' in m.surface for m in r.mentions)
    for name in ['AWS Certified Solutions Architect - Associate','AWS Certified Solutions Architect - Professional']:
        assert any(m.entity_type=='CERTIFICATION' and m.surface==name and m.concept_id for m in r.mentions)
    assert not any(c.evidence[0].text.startswith(('Associate','Professional','Specialty')) for c in r.requirement_clauses)

def test_specialist_language_does_not_erase_a_later_degree_major(runtime):
    r=run(runtime,'Đọc hiểu tiếng Anh chuyên ngành tốt, tốt nghiệp Đại học ngành Công nghệ thông tin.')
    assert any(m.entity_type=='DEGREE' and m.concept_id for m in r.mentions)
    assert any(m.entity_type=='MAJOR' and m.surface=='Công nghệ thông tin' and m.concept_id for m in r.mentions)
    assert not any(m.entity_type=='MAJOR' and m.surface=='tốt' for m in r.mentions)


@pytest.mark.parametrize('source', [
    'Có kinh nghiệm Python hoặc Java, Có kỹ năng giao tiếp tốt.',
    'Có kinh nghiệm Python hoặc Java Có kỹ năng giao tiếp tốt.',
    'Experience with Python or Java, Knowledge of SQL.',
])
def test_flattened_independent_predicate_does_not_join_previous_or(runtime, source):
    result = run(runtime, source)
    clauses = [c for c in result.requirement_clauses if c.requiredness == 'REQUIRED']
    assert len(clauses) == 2
    assert clauses[0].expression.type == 'ANY_OF'
    assert clauses[1].expression.type == 'ATOM'
    assert all(source[e.start:e.end] == e.text for c in clauses for e in c.evidence)


def test_flattened_predicate_keeps_duration_on_its_own_skill(runtime):
    source = 'Có 3 năm kinh nghiệm Python, Có kiến thức về SQL, Thành thạo Docker.'
    result = run(runtime, source)
    mentions = {m.id: m for m in result.mentions}
    clauses = [c for c in result.requirement_clauses if c.requiredness == 'REQUIRED']
    assert len(clauses) == 3
    for atom in result.requirement_atoms:
        names = {mentions[mid].surface for mid in atom.mention_ids}
        if 'Python' in names:
            assert atom.skill_duration is not None and atom.skill_duration.value == 3
        else:
            assert atom.skill_duration is None


def test_flattened_local_language_preference_does_not_weaken_skills(runtime):
    source = 'Thành thạo Python, SQL Có kinh nghiệm Docker Có Tiếng Anh là một lợi thế'
    result = run(runtime, source)
    required = [c for c in result.requirement_clauses if c.requiredness == 'REQUIRED']
    preferred = [c for c in result.requirement_clauses if c.requiredness == 'PREFERRED']
    assert len(required) == 2 and len(preferred) == 1
    assert all('lợi thế' not in e.text for c in required for e in c.evidence)
    assert 'Tiếng Anh' in preferred[0].evidence[0].text


@pytest.mark.parametrize('source', [
    'Có kiến thức về Python, SQL, Docker.',
    'Có kinh nghiệm Python hoặc Java (Có kiến thức về SQL là lợi thế).',
    'Nếu có kinh nghiệm Python, Có kiến thức SQL thì được ưu tiên.',
    'Ưu tiên có Python, Có kiến thức SQL.',
    'Một trong các điều kiện: Có kinh nghiệm Python, Có kiến thức SQL.',
    'Có kinh nghiệm Python hoặc Có kiến thức SQL.',
    'Không yêu cầu Python, Có kiến thức SQL.',
])
def test_flattened_boundary_keeps_lists_and_shared_operators(source):
    from app.services.jd_extractor.structure import segment
    spans = segment(text_document(source), input_context='REQUIREMENTS')
    assert len(spans) == 1
    assert source[spans[0].start:spans[0].end] == source


@pytest.mark.parametrize('source', [
    '· Có kiến thức về HTML, CSS, bootstrap…',
    '- Có kinh nghiệm là một lợi thế.',
    '3. Thành thạo tiếng Trung.',
    'Một trong các điều kiện: Có kinh nghiệm Python, Có kiến thức SQL.',
    'Có kiến thức về Python hoặc Có kinh nghiệm SQL.',
    'Có kiến thức về Python (Có kinh nghiệm Docker), SQL.',
    'Có kiến thức về Python, "Có kinh nghiệm SQL" là ví dụ.',
])
def test_flattened_predicate_does_not_create_marker_or_nested_clause(source):
    from app.services.jd_extractor.structure import segment
    spans = segment(text_document(source), input_context='REQUIREMENTS')
    assert len(spans) == 1
    content = source[spans[0].start:spans[0].end]
    assert content and any(char.isalnum() for char in content)


def test_flattened_predicates_keep_preferred_section_and_branch():
    from app.services.jd_extractor.structure import segment
    text = 'Ưu tiên\nFor Automation Tester\nCó kinh nghiệm Python hoặc Java, Có kiến thức SQL.'
    spans = segment(text_document(text), input_context='REQUIREMENTS')
    assert len(spans) == 2
    assert all(s.section == 'preferred' and s.scope == 'automation' for s in spans)
    assert all(text[s.start:s.end] for s in spans)


# Clause from the frozen Vietjobs dev input; this is a local scope contract,
# not a claim that the complete JD has independent gold labels.
def test_vietjobs_flattened_ba_choice_does_not_own_other_requirements(runtime):
    source = ('Từ 3 năm kinh nghiệm ở vị trí BA hoặc tương đương, Có kiến thức về UML, '
              'biết vẽ sơ đồ usecase, sơ đồ hoạt động, Biết cách vẽ mockup, '
              'Có kiến thức cơ bản về thiết kế CSDL, Biết cách sử dụng 1 số phần mềm quản lý bất kỳ, '
              'Hiểu về các quy tắc UI - UX, Có khái niệm về thiết kế sản phẩm cho App, Web, '
              'Có khả năng giao tiếp tốt với đối tác, Có kinh nghiệm làm việc nhóm.')
    result = run(runtime, source)
    clauses = [c for c in result.requirement_clauses if c.requiredness == 'REQUIRED']
    assert len(clauses) == 9
    assert clauses[0].expression.type == 'ATOM'
    assert 'UML' not in clauses[0].evidence[0].text
    assert not any(c.expression.type == 'ANY_OF' for c in clauses)
    assert any('UI - UX' in e.text for c in clauses for e in c.evidence)
    assert any('giao tiếp tốt với đối tác' in e.text for c in clauses for e in c.evidence)
    atoms = {a.id: a for a in result.requirement_atoms}
    experience = atoms[clauses[0].expression.atom_id]
    assert experience.experience_constraint.duration.value == 3
    assert all(a.skill_duration is None for a in result.requirement_atoms)


@pytest.mark.parametrize('source', [
    'Có kinh nghiệm Python Có kiến thức SQL là lợi thế Kỹ năng giao tiếp tốt Có kinh nghiệm Docker',
    'Có kinh nghiệm Python Ưu tiên tiếng Anh Có kiến thức SQL',
    'Experience with Python, Knowledge of SQL is a plus communication skills, Experience with Docker',
    'Experience with Python, optional English, Knowledge of SQL',
])
def test_flattened_predicate_keeps_unbounded_internal_preference(source):
    from app.services.jd_extractor.structure import independent_predicate_boundaries
    # Without a source boundary after the preference, splitting can reassign
    # requiredness to its unresolved prefix. Leave that scope to its owner.
    assert list(independent_predicate_boundaries(source)) == []


@pytest.mark.parametrize('source', [
    'Có kinh nghiệm Python Quyền lợi Được đóng BHXH, du lịch hằng năm.',
    'Kỹ năng giao tiếp tốt Quyền lợi Hỗ trợ ăn trưa và thưởng tháng 13.',
    'Có kiến thức SQL Thời gian, địa điểm làm việc Từ thứ Hai đến thứ Sáu.',
])
def test_flattened_bare_editorial_stop_excludes_benefits_and_metadata(runtime, source):
    result = run(runtime, source)
    active = [c for c in result.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')]
    assert active
    assert all(not any(token in e.text for token in ('BHXH', 'Hỗ trợ ăn trưa', 'Từ thứ Hai'))
               for c in active for e in c.evidence)


@pytest.mark.parametrize('source', [
    'Có kiến thức về quyền lợi người lao động và SQL.',
    'Có khả năng giải thích Quyền lợi cho khách hàng.',
    'Có kiến thức Python (Quyền lợi Hỗ trợ học tập).',
])
def test_bare_editorial_stop_keeps_requirement_objects_and_parentheses(source):
    from app.services.jd_extractor.structure import source_layout_lines
    assert not any(heading in ('benefits', 'information') for _, _, heading in source_layout_lines(source))


@pytest.mark.parametrize('source,expected', [
    ('Có kinh nghiệm Python Có kiến thức SQL là lợi thế Kỹ năng giao tiếp tốt Có kinh nghiệm Docker',
     [('Có kinh nghiệm Python', 'REQUIRED'), ('Có kiến thức SQL là lợi thế', 'PREFERRED'),
      ('Kỹ năng giao tiếp tốt', 'REQUIRED'), ('Có kinh nghiệm Docker', 'REQUIRED')]),
    ('Ưu tiên ứng viên có kinh nghiệm Python Tốt nghiệp Đại học ngành CNTT',
     [('Ưu tiên ứng viên có kinh nghiệm Python', 'PREFERRED'), ('Tốt nghiệp Đại học ngành CNTT', 'REQUIRED')]),
    ('Có kinh nghiệm Java Có kiến thức SQL là lợi thế Thành thạo Docker',
     [('Có kinh nghiệm Java', 'REQUIRED'), ('Có kiến thức SQL là lợi thế', 'PREFERRED'), ('Thành thạo Docker', 'REQUIRED')]),
])
def test_explicit_local_preference_has_its_own_source_scope(source,expected):
    from app.services.jd_extractor.structure import segment,requiredness
    spans=segment(text_document(source),input_context='REQUIREMENTS')
    assert [(source[s.start:s.end].strip(' ,'), requiredness(source[s.start:s.end],s.section).value) for s in spans]==expected


@pytest.mark.parametrize('unknown', ['System Engineer', 'Nebula Operations Engineer'])
def test_unknown_role_does_not_contaminate_known_duration_alternatives(runtime, unknown):
    source='Từ 2 năm kinh nghiệm tại các vị trí: '+unknown+'/SRE hoặc DevOps Engineer.'
    r=run(runtime,source);mentions={m.id:m for m in r.mentions}
    atoms=[a for a in r.requirement_atoms if a.experience_constraint]
    assert len(atoms)==3
    for atom in atoms:
        role=mentions[atom.experience_constraint.role_mention_id]
        assert atom.experience_constraint.duration.value==2
        if role.concept_id:assert atom.unsupported_scope is None
        else:
            # 16/11/2026 ROLE_TITLE_LITERAL_V1: a clean unknown title is scored by its own words.
            assert atom.unsupported_scope is None and 'ROLE_TITLE_LITERAL' in role.detection_reasons



def test_unknown_technology_cannot_own_years_across_a_new_applicant_predicate(runtime):
    from scripts.remaining_jd_audit import primary_gate
    source=('Yêu thích làm game Có ít nhất 3 năm kinh nghiệm trong phát triển trò chơi '
            'Có khả năng làm việc với mọi khía cạnh trong phát triển ứng dụng bao gồm UI, animation.')
    r=run(runtime,source)
    assert not any(m.entity_type=='TECHNICAL_SKILL' and 'Có khả năng' in m.surface for m in r.mentions)
    assert primary_gate(r,source)!='PASS'
    assert any('3 năm' in e.text for c in r.requirement_clauses for e in c.evidence)


def test_local_preference_split_keeps_years_on_the_required_technical_owner(runtime):
    source='Có 3 năm kinh nghiệm Python Có kiến thức SQL là lợi thế Thành thạo Docker'
    r=run(runtime,source);mentions={m.id:m for m in r.mentions}
    durations=[a for a in r.requirement_atoms if a.skill_duration]
    assert len(durations)==1 and durations[0].skill_duration.value==3
    assert {mentions[mid].canonical_name for mid in durations[0].mention_ids}=={'Python'}
    preferred=[c for c in r.requirement_clauses if c.requiredness=='PREFERRED']
    assert len(preferred)==1 and 'SQL' in preferred[0].evidence[0].text
    assert all('Docker' not in c.evidence[0].text for c in preferred)



def test_new_named_object_is_retained_before_a_following_predicate(runtime):
    source='Có kinh nghiệm Styled Component Có kinh nghiệm HTTP'
    r=run(runtime,source)
    assert any(m.surface=='Styled Component' and m.concept_id is None for m in r.mentions)
    assert not any(m.entity_type=='TECHNICAL_SKILL' and 'Có kinh nghiệm' in m.surface for m in r.mentions)
    assert any(m.canonical_name=='HTTP' for m in r.mentions)


@pytest.mark.parametrize('source',[
    'có chứng chỉ là một lợi thế',
    'Có chứng chỉ is a plus.',
])
def test_preference_grammar_is_not_a_certificate_name(runtime,source):
    r=run(runtime,source)
    assert not any(m.entity_type=='CERTIFICATION' for m in r.mentions)


@pytest.mark.parametrize('vendor,label', [('Salesforce','Developer'),('Acme','Engineer')])
def test_certified_credential_and_repeated_levels_are_not_occupations(runtime,vendor,label):
    source=f'The {vendor} Certified Platform {label} 1, {label} 2 is a plus.'
    r=run(runtime,source)
    assert not any(m.entity_type=='ROLE' for m in r.mentions)
    assert {f'{vendor} Certified Platform {label} 1',f'{label} 2'} <= {m.surface for m in r.mentions if m.entity_type=='CERTIFICATION'}


@pytest.mark.parametrize('source',[
    '-Nêu rõ quá trình học tập, đào tạo và kinh nghiệm làm việc',
    '-Bằng cấp, chứng chỉ liên quan: Bản sao có chứng thực',
    'Competitive & attractive salary (up to 20M).',
])
def test_paperwork_and_salary_are_not_active_requirements(runtime,source):
    r=run(runtime,source)
    assert all(c.requiredness not in ('REQUIRED','PREFERRED') for c in r.requirement_clauses)


@pytest.mark.parametrize('source',[
    'Có khả năng đào tạo nhân viên và trình bày yêu cầu khách hàng.',
    'Có kinh nghiệm phân tích lương với Python.',
    'Có chứng chỉ PMP là một lợi thế.',
])
def test_real_competencies_and_named_credentials_remain_active(runtime,source):
    r=run(runtime,source)
    assert any(c.requiredness in ('REQUIRED','PREFERRED') for c in r.requirement_clauses)


@pytest.mark.parametrize('source',[
    'Có ít nhất 2 năm kinh nghiệm & thành thạo ngôn ngữ lập trình Python.',
    'At least 2 years of experience and proficient in Python.',
])
def test_generic_career_years_and_proficiency_have_separate_owners(runtime,source):
    r=run(runtime,source)
    assert any(a.experience_constraint and a.experience_constraint.duration.value==2 for a in r.requirement_atoms)
    assert not any(a.skill_duration for a in r.requirement_atoms)
    assert any(m.canonical_name=='Python' and m.id in a.mention_ids for m in r.mentions for a in r.requirement_atoms)


def test_closed_framework_choice_keeps_years_on_each_alternative(runtime):
    source='Có ít nhất 1 năm với một trong các framework: FastAPI, Flask, Django.'
    r=run(runtime,source)
    assert len(r.requirement_atoms)==3
    assert all(a.skill_duration and a.skill_duration.value==1 and not a.unsupported_scope for a in r.requirement_atoms)
    assert r.requirement_clauses[0].expression.type=='ANY_OF'


def test_framework_examples_are_not_silently_closed(runtime):
    from scripts.remaining_jd_audit import primary_gate
    source='Có ít nhất 1 năm với một trong các framework Python như: FastAPI, Flask, Django...'
    r=run(runtime,source)
    assert primary_gate(r,source)!='PASS'
    assert any(v.mandatory and not v.resolved for v in r.review_items)



def test_known_credential_acronym_does_not_gain_a_duplicate_unknown_expansion(runtime):
    source=('Relevant certifications such as Offensive Security Certified Professional (OSCP), '
            'Offensive Security Web Expert (OSWE), or Certified Ethical Hacker (CEH) are a plus.')
    r=run(runtime,source)
    assert not any(m.surface=='Offensive Security Certified Professional' for m in r.mentions)
    assert any(m.surface=='OSCP' and m.concept_id for m in r.mentions)
    assert len(r.requirement_atoms)==3
    assert r.requirement_clauses[0].expression.type=='ANY_OF'



def test_education_and_new_quantified_experience_line_have_independent_scopes(runtime):
    source="Bachelor's degree in Computer Science\n1+ years experience in Salesforce."
    r=run(runtime,source)
    assert all(not ('degree' in e.text and 'experience' in e.text) for c in r.requirement_clauses for e in c.evidence)
    assert any(a.skill_duration and a.skill_duration.value==1 for a in r.requirement_atoms)


def test_explicit_wrapped_education_or_experience_is_not_split():
    from app.services.jd_extractor.structure import segment
    source="Bachelor's degree or\n1+ years experience in Salesforce."
    assert len(segment(text_document(source),input_context='REQUIREMENTS'))==1


@pytest.mark.parametrize('source',[
    'Thành thạo ngôn ngữ lập trình Python.',
    'Thành thạo ngôn ngữ SQL.',
])
def test_known_language_object_does_not_require_review_of_its_grammatical_class(runtime,source):
    from scripts.remaining_jd_audit import primary_gate
    r=run(runtime,source)
    assert primary_gate(r,source)=='PASS'


def test_grammatical_class_proof_does_not_hide_an_unknown_object():
    from types import SimpleNamespace
    from app.services.jd_extractor.admission import proposal_explanation
    source='ngôn ngữ lập trình Python và nội dung mới'
    a=source.index('Python')
    mention=SimpleNamespace(id='python',concept_id='python',entity_type='TECHNICAL_SKILL',surface='Python',
                            evidence=SimpleNamespace(start=a,end=a+6))
    _,residual,explained=proposal_explanation(dict(start=0,end=len(source),surface=source),[mention])
    assert not explained and 'nội dung mới' in residual


@pytest.mark.parametrize('source',[
    'A commitment to quality and a thorough approach to work.',
    'Strong commitment to continuous learning.',
])
def test_explicit_nontechnical_quality_has_source_owned_soft_skill(runtime,source):
    from scripts.remaining_jd_audit import primary_gate
    r=run(runtime,source)
    assert any(m.entity_type=='SOFT_SKILL' and m.concept_id is None for m in r.mentions)
    assert not any(m.entity_type=='TECHNICAL_SKILL' for m in r.mentions)
    assert any(a.category=='soft_skill' for a in r.requirement_atoms)
    assert primary_gate(r,source)!='PASS'  # Detection is not taxonomy approval.


@pytest.mark.parametrize('source',[
    'A commitment to work 40 hours per week.',
    'Competitive salary and professional development.',
    'No commitment to quality is required.',
])
def test_quality_grammar_does_not_promote_work_arrangements_or_negated_prose(source):
    from app.services.jd_extractor.open_world import slots
    assert slots(source)==[]
