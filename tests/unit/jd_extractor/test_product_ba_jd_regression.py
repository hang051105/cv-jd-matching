def _leaf_atoms(result, clause):
    atoms = {atom.id: atom for atom in result.requirement_atoms}
    def walk(node):
        return [atoms[node.atom_id]] if node.type == 'ATOM' else [a for child in node.children for a in walk(child)]
    return walk(clause.expression)


def test_required_ba_experience_and_preferred_domain_are_separate(extract):
    result = extract('Yêu cầu ứng viên\nCó kinh nghiệm làm việc ở vị trí Business Analyst (BA) ít nhất 3 năm, '
                     'ưu tiên ít nhất 1 năm domain giáo dục, làm các sản phẩm Edtech cho khối K12.')
    assert [c.requiredness.value for c in result.requirement_clauses] == ['REQUIRED', 'PREFERRED']
    required, preferred = result.requirement_clauses
    assert [a.experience_constraint.duration.value for a in _leaf_atoms(result, required) if a.experience_constraint] == [3]
    assert [a.experience_constraint.duration.value for a in _leaf_atoms(result, preferred) if a.experience_constraint] == [1]


def test_method_examples_do_not_create_punctuation_requirement(extract):
    result = extract('Yêu cầu ứng viên\nThành thạo các phương pháp thu thập và phân tích yêu cầu nghiệp vụ '
                     '(phỏng vấn, khảo sát, workshop, ....).')
    assert not any(m.surface.strip(' .(),') == '' for m in result.mentions)
    assert any(m.surface == 'thu thập và phân tích yêu cầu nghiệp vụ' for m in result.mentions)
    assert not any(m.surface == '....)' for m in result.mentions)


def test_sdlc_parenthetical_is_not_counted_twice(extract):
    result = extract('Yêu cầu ứng viên\nCó kiến thức vững chắc về quy trình phát triển phần mềm (SDLC), '
                     'đặc biệt là mô hình Agile/Scrum.')
    assert not any(m.surface == 'quy trình phát triển phần mềm' for a in result.requirement_atoms
                   for m in result.mentions if m.id in a.mention_ids)


def test_education_list_keeps_all_named_majors(extract):
    result = extract('Yêu cầu ứng viên\nTốt nghiệp Đại học chuyên ngành Công nghệ thông tin, '
                     'Hệ thống thông tin, Giáo dục, Kinh tế, Quản trị kinh doanh hoặc các ngành liên quan.')
    majors = {m.surface for a in result.requirement_atoms for m in result.mentions
              if m.id in a.mention_ids and m.entity_type == 'MAJOR'}
    assert 'Giáo dục' in majors


def test_industry_only_term_in_major_list_stays_unresolved_major(taxonomy):
    from app.domain.document import ParsedDocument, ParsingMethod
    from app.services.jd_extractor import JDExtractor
    taxonomy.by_canonical.pop(('MAJOR', 'giáo dục'))
    source = 'Yêu cầu ứng viên\nTốt nghiệp Đại học chuyên ngành Công nghệ thông tin, Giáo dục hoặc Kinh tế.'
    result = JDExtractor(taxonomy).extract(
        ParsedDocument(canonical_text=source, parsing_method=ParsingMethod.TEXT), document_id='jd')
    major = next(m for m in result.mentions if m.surface == 'Giáo dục')
    assert major.entity_type == 'MAJOR'
    assert major.concept_id is None


def test_tool_groups_have_capability_and_examples(extract):
    source = ('Yêu cầu ứng viên\nSử dụng thành thạo các công cụ mô hình hóa (UML, BPMN, Flowchart) '
              'và công cụ thiết kế giao diện (Wireframe, Mockup) như Figma, Balsamiq, Sketch '
              'hoặc các công cụ tương tự.')
    result = extract(source)
    assert any(m.surface == 'công cụ mô hình hóa' for m in result.mentions)
    assert any(m.surface == 'công cụ thiết kế giao diện' for m in result.mentions)
    assert not any(m.surface == 'các công cụ tương tự' for m in result.mentions)
