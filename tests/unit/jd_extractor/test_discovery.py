from types import SimpleNamespace
import pytest
from app.services.workflow.taxonomy_proposals import candidates


@pytest.mark.parametrize('text,kind', [
    ('đọc hiểu và làm việc được với stack khác ngoài stack sở trường.', 'CAPABILITY'),
    ('Đã từng hoặc thực sự muốn dẫn dắt, đào tạo và xây dựng đội ngũ', 'SOFT_SKILL'),
    ('thích chia sẻ kiến thức và nhìn thấy người khác trưởng thành.', 'SOFT_SKILL'),
    ('Giàu tham vọng, nhiều ý tưởng, tư duy làm chủ (ownership)', 'SOFT_SKILL'),
    ('Điểm cộng lớn: có side project, sản phẩm cá nhân, từng tham gia startup/hackathon hoặc đang ấp ủ ý tưởng khởi nghiệp của riêng mình.', 'CAPABILITY'),
    ('Có chứng chỉ Quantum Cloud Architect.', 'CERTIFICATION'),
    ('thành thạo Zig', 'TECHNICAL_SKILL'),
])
def test_unseen_requirements_are_extracted_without_invented_concepts(extract, text, kind):
    source = 'Yêu cầu\n' + text
    result = extract(source)
    found = [m for m in result.mentions if m.entity_type == kind]
    assert found and result.requirement_atoms
    assert all(m.concept_id is None and m.normalization_method == 'UNRESOLVED' for m in found)
    assert all(source[m.evidence.start:m.evidence.end] == m.surface for m in found)
    assert list(candidates(result)) or any(
        item.message.startswith('UNRESOLVED_CONCEPT:') and item.source_id in {m.id for m in found}
        for item in result.review_items)


def test_unknown_prose_is_preserved_in_source_review_not_vocabulary_inbox(extract):
    result = extract('Yêu cầu\nMột điều kiện đặc thù chưa phân loại\nQuyền lợi\nĐào tạo và chia sẻ kiến thức')
    pending = list(candidates(result))
    assert not pending
    gaps = [i.details['evidence']['text'] for i in result.review_items if i.message.startswith('UNEXPLAINED_SPAN:')]
    assert gaps == ['Một điều kiện đặc thù chưa phân loại']
    assert not any('Đào tạo' in gap for gap in gaps)


def test_desire_does_not_become_proven_experience(extract):
    result = extract('Yêu cầu\nĐã từng hoặc thực sự muốn dẫn dắt, đào tạo và xây dựng đội ngũ')
    assert result.requirement_clauses[0].expression.type == 'AMBIGUOUS'


@pytest.mark.parametrize('heading,terms,kind', [
    ('Kỹ năng chuyên môn', ['zig', 'gleam'], 'TECHNICAL_SKILL'),
    ('Kỹ năng mềm', ['điều phối liên phòng ban'], 'SOFT_SKILL'),
    ('Chứng chỉ', ['Quantum Operations Associate'], 'CERTIFICATION'),
])
def test_unseen_typed_lists(extract, heading, terms, kind):
    result = extract(heading+'\n'+', '.join(terms))
    assert [(m.surface,m.entity_type) for m in result.mentions] == [(term,kind) for term in terms]


def test_short_canonical_git_is_not_an_unknown_alias(extract):
    result = extract('Yêu cầu\nThành thạo Git')
    git = next(m for m in result.mentions if m.surface == 'Git')
    assert git.concept_id == 'TECHNICAL_SKILL:Git'
    assert not list(candidates(result))


def test_vietnamese_word_is_not_c_language(extract):
    result = extract('Yêu cầu\nSử dụng thành thạo các công cụ AI trong công việc')
    assert not any(m.canonical_name == 'C' or m.surface == 'c' for m in result.mentions)
    assert any(m.canonical_name == 'C' for m in extract('Yêu cầu\nThành thạo C').mentions)


def test_cloud_providers_are_not_double_counted(extract):
    result = extract('Yêu cầu\nCó kinh nghiệm với Docker/Kubernetes, cloud (AWS/GCP/Azure)')
    labels = {m.id: m.canonical_name for m in result.mentions}
    assert 'Cloud Computing' not in [labels[mid] for a in result.requirement_atoms for mid in a.mention_ids]
    node = result.requirement_clauses[0].expression
    assert node.type == 'ALL_OF'
    assert [c.type for c in node.children] == ['ANY_OF', 'ANY_OF']


def test_performance_and_single_soft_skill_are_preserved(extract):
    result = extract('Yêu cầu\nhiểu biết về bảo mật ứng dụng và tối ưu hiệu năng.\nthích chia sẻ kiến thức và nhìn thấy người khác trưởng thành.')
    assert any(m.surface == 'tối ưu hiệu năng' for m in result.mentions)
    assert result.requirement_clauses[-1].expression.type == 'ATOM'


def test_automation_requirements_have_typed_atoms_and_preferred_tools(extract):
    source = ('Yêu cầu ứng viên\nCó tư duy Business Analyst, logic hệ thống và Automation.\n'
        'Có khả năng viết và tối ưu Prompt theo yêu cầu nghiệp vụ.\n'
        'Sử dụng tốt Excel/Google Sheets; có tư duy xử lý và tổ chức dữ liệu.\n'
        'Biết sử dụng n8n/Make/Zapier/Apps Script hoặc công cụ automation tương đương là lợi thế.\n'
        'Không bắt buộc phải là Developer chuyên sâu, nhưng cần có khả năng biến yêu cầu nghiệp vụ thành giải pháp/tool có thể sử dụng thực tế.')
    result = extract(source)
    assert all(c.expression.type != 'AMBIGUOUS' or c.expression.children for c in result.requirement_clauses)
    surfaces = {m.surface for m in result.mentions}
    assert {'viết và tối ưu Prompt theo yêu cầu nghiệp vụ', 'tư duy xử lý và tổ chức dữ liệu', 'n8n', 'Make', 'Zapier', 'Apps Script'} <= surfaces
    assert any(c.requiredness == 'PREFERRED' and 'n8n' in c.evidence[0].text for c in result.requirement_clauses)


def test_side_projects_are_project_capabilities(extract):
    result = extract('Yêu cầu\nĐiểm cộng: có side project, sản phẩm cá nhân hoặc từng tham gia startup/hackathon')
    assert result.requirement_atoms and all(a.category == 'technical' for a in result.requirement_atoms)


def test_leadership_training_and_team_building_stay_soft_skills(extract):
    result = extract('Yêu cầu\nĐã từng hoặc thực sự muốn dẫn dắt, đào tạo và xây dựng đội ngũ')
    assert {a.category for a in result.requirement_atoms} == {'soft_skill'}


def test_education_label_does_not_create_training_skill(extract):
    result = extract('Yêu cầu\nChuyên ngành đào tạo: Tốt nghiệp Đại học chuyên ngành IT hoặc tương đương.')
    assert not any(m.surface.lower() == 'đào tạo' for m in result.mentions)
    assert {a.category for a in result.requirement_atoms} == {'education'}
    assert result.requirement_clauses[0].expression.type == 'ALL_OF'


def test_actual_training_skill_is_retained(extract):
    result = extract('Yêu cầu\nCó khả năng đào tạo và dẫn dắt đội ngũ')
    assert any(m.surface == 'đào tạo' and m.entity_type == 'SOFT_SKILL' for m in result.mentions)


def test_job_title_scopes_years_and_industry_requirements(taxonomy):
    from app.domain.document import ParsedDocument, DocumentBlock
    from app.services.jd_extractor import JDExtractor
    source = 'Yêu cầu\nTừ 3 đến 8 năm kinh nghiệm trong lĩnh vực Tài chính\nƯu tiên lĩnh vực Bảo hiểm hoặc Du lịch'
    suffix = '\nThông tin\nVị trí: Fullstack'
    doc = ParsedDocument(canonical_text=source+suffix, parsing_method='TEXT', blocks=[DocumentBlock(
        id='job_title_metadata', text=suffix, start=len(source), end=len(source+suffix), section='job_title')])
    result = JDExtractor(taxonomy).extract(doc, document_id='jd')
    role = next(m for m in result.mentions if m.entity_type == 'ROLE')
    assert role.surface == 'Fullstack'
    # User decision 20/11/2026: the source scopes the years to the industry only
    # ('trong lĩnh vực Tài chính'); the metadata job title is not added to that
    # scope. A job title is the default scope only for unscoped years.
    duration = next(a for a in result.requirement_atoms if a.experience_constraint)
    industry = next(m for m in result.mentions if m.id == duration.experience_constraint.industry_mention_id)
    assert industry.surface == 'Tài chính'
    assert duration.experience_constraint.role_mention_id is None
    assert role.id not in duration.mention_ids
    assert len([a for a in result.requirement_atoms if role.id in a.mention_ids]) == 1
    assert all('Vị trí:' not in c.evidence[0].text for c in result.requirement_clauses)


def test_job_title_scopes_unscoped_years(taxonomy):
    # Companion to the industry case above: years with no stated scope use the
    # metadata job title (user decision 20/11/2026).
    from app.domain.document import ParsedDocument, DocumentBlock
    from app.services.jd_extractor import JDExtractor
    source = 'Yêu cầu\nTối thiểu 3 năm kinh nghiệm'
    suffix = '\nThông tin\nVị trí: Fullstack'
    doc = ParsedDocument(canonical_text=source+suffix, parsing_method='TEXT', blocks=[DocumentBlock(
        id='job_title_metadata', text=suffix, start=len(source), end=len(source+suffix), section='job_title')])
    result = JDExtractor(taxonomy).extract(doc, document_id='jd')
    role = next(m for m in result.mentions if m.entity_type == 'ROLE')
    duration = next(a for a in result.requirement_atoms if a.experience_constraint)
    assert role.surface == 'Fullstack'
    assert duration.experience_constraint.role_mention_id == role.id


def test_explicit_experience_role_overrides_job_title(taxonomy):
    from app.domain.document import ParsedDocument, DocumentBlock
    from app.services.jd_extractor import JDExtractor
    source = 'Yêu cầu\n3 năm kinh nghiệm Business Analyst'
    suffix = '\nThông tin\nVị trí: Fullstack'
    doc = ParsedDocument(canonical_text=source+suffix, parsing_method='TEXT', blocks=[DocumentBlock(
        id='job_title_metadata', text=suffix, start=len(source), end=len(source+suffix), section='job_title')])
    result = JDExtractor(taxonomy).extract(doc, document_id='jd')
    duration = next(a for a in result.requirement_atoms if a.experience_constraint)
    role = next(m for m in result.mentions if m.id == duration.experience_constraint.role_mention_id)
    assert role.surface == 'Business Analyst'


def test_unknown_major_does_not_include_the_word_nganh(extract):
    result = extract('Yêu cầu\nChuyên ngành đào tạo: Tốt nghiệp Đại học chuyên ngành CNTT hoặc tương đương.')
    major = next(m for m in result.mentions if m.entity_type == 'MAJOR')
    assert major.surface == 'CNTT'
    assert not any(m.entity_type == 'SOFT_SKILL' for m in result.mentions)


def test_multiple_domains_are_not_consumed_into_an_unbound_duration(extract):
    result = extract('Yêu cầu\nTừ 3 đến 8 năm kinh nghiệm trong lĩnh vực Tài chính, Bảo hiểm')
    duration = next(a for a in result.requirement_atoms if a.experience_constraint)
    assert duration.experience_constraint.industry_mention_id is None
    domain_ids = {m.id for m in result.mentions if m.entity_type == 'INDUSTRY'}
    assert not domain_ids.intersection(duration.mention_ids)
    assert domain_ids <= {mid for a in result.requirement_atoms if not a.experience_constraint for mid in a.mention_ids}
    expression = result.requirement_clauses[0].expression
    assert expression.type == 'ALL_OF'
    assert expression.children[1].type == 'AMBIGUOUS'
    assert any(r.message.startswith('AMBIGUOUS_INTERPRETATION:') for r in result.review_items)


def test_conversational_language_is_not_a_separate_soft_skill(extract):
    result = extract('Yêu cầu\nTiếng Anh giao tiếp, đọc hiểu tốt.')
    assert {a.category for a in result.requirement_atoms} == {'language'}
    independent = extract('Yêu cầu\nTiếng Anh tốt và Communication')
    assert {a.category for a in independent.requirement_atoms} == {'language', 'soft_skill'}

@pytest.mark.parametrize('ending,qualifier,operator', [
    ('', 'NORMAL', 'ALL_OF'),
    (' hoặc ngành liên quan', 'RELATED_ALLOWED', 'OPEN_ANY_OF'),
    (' hoặc tương đương', 'EQUIVALENT_ALLOWED', 'OPEN_ANY_OF'),
])
def test_education_has_separate_specialization_group(extract, ending, qualifier, operator):
    result = extract('Yêu cầu\nTốt nghiệp Đại học chuyên ngành Công nghệ thông tin' + ending + '.')
    atoms = {a.id: a for a in result.requirement_atoms}
    mentions = {m.id: m for m in result.mentions}
    expression = result.requirement_clauses[0].expression
    assert expression.type == 'ALL_OF'
    degree, major_group = expression.children
    assert degree.type == 'ATOM'
    assert major_group.type == operator
    major = atoms[major_group.children[0].atom_id]
    assert major.qualifier == qualifier
    assert all(mentions[mid].entity_type == 'MAJOR' for mid in major.mention_ids)
