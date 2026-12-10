from app.domain.document import DocumentBlock, ParsedDocument
from app.services.jd_extractor import JDExtractor


def _atoms(result, clause):
    atom_map = {atom.id: atom for atom in result.requirement_atoms}
    def ids(node):
        return [node.atom_id] if node.type == 'ATOM' else [aid for child in node.children for aid in ids(child)]
    return [atom_map[aid] for aid in ids(clause.expression)]


def test_viettel_education_choices_keep_degree_required(extract):
    result = extract('Yêu cầu ứng viên\nBằng cấp: Tốt nghiệp Đại học (loại Khá trở lên) chuyên ngành CNTT, Điện tử Viễn thông, Khoa học Máy tính, Toán Tin Ứng dụng, Kinh tế hoặc tương đương.')
    expression = result.requirement_clauses[0].expression
    assert expression.type == 'ALL_OF'
    assert expression.children[0].type == 'ATOM'
    assert expression.children[1].type == 'OPEN_ANY_OF'
    assert len(expression.children[1].children) == 2  # The synthetic taxonomy includes CNTT and Kinh tế.


def test_viettel_language_requirement_and_preferred_certificate(extract):
    result = extract('Yêu cầu ứng viên\nNgoại ngữ: Đọc hiểu tài liệu tiếng Anh tốt. Ưu tiên có chứng chỉ TOEIC 650+ (hoặc IELTS, TOEFL tương đương).')
    required, preferred = result.requirement_clauses
    assert required.requiredness == 'REQUIRED'
    assert any(atom.category == 'language' for atom in _atoms(result, required))
    assert preferred.requiredness == 'PREFERRED'
    assert any(atom.numeric_constraint and atom.numeric_constraint.comparator == 'GTE'
               and atom.numeric_constraint.value == 650 for atom in _atoms(result, preferred))


def test_viettel_experience_uses_title_not_generic_applicant(extract, taxonomy):
    source = 'Yêu cầu ứng viên\nCó tối thiểu 3 năm kinh nghiệm ở vị trí ứng tuyển.'
    suffix = '\nThông tin\nVị trí: Business Analyst'
    doc = ParsedDocument(canonical_text=source + suffix, parsing_method='TEXT', blocks=[DocumentBlock(
        id='job_title_metadata', text=suffix, start=len(source), end=len(source + suffix), section='job_title')])
    result = JDExtractor(taxonomy).extract(doc, document_id='jd')
    atom = next(atom for atom in result.requirement_atoms if atom.experience_constraint)
    role = next(mention for mention in result.mentions if mention.id == atom.experience_constraint.role_mention_id)
    assert role.canonical_name == 'Business Analyst'
    assert not any(mention.surface == 'ứng tuyển' for mention in result.mentions)


def test_viettel_capabilities_and_soft_skills(extract):
    result = extract('Yêu cầu ứng viên\nBiết cách xây dựng prototype của sản phẩm/ứng dụng.\n'
                     'Có khả năng giao tiếp, diễn đạt tốt\nTổ chức các cuộc họp.\n- **Kiến thức, kinh nghiệm**:')
    clauses = result.requirement_clauses
    assert clauses[0].expression.type == 'ATOM'
    assert any(mention.surface == 'xây dựng prototype' for mention in result.mentions)
    assert {atom.category.value for atom in _atoms(result, clauses[1])} == {'soft_skill'}
    assert any(mention.surface == 'diễn đạt tốt' for mention in result.mentions)
    assert clauses[2].expression.type == 'ATOM'
    assert {atom.category.value for atom in _atoms(result, clauses[2])} == {'soft_skill'}
    assert any(mention.surface == 'Tổ chức các cuộc họp' for mention in result.mentions)
    assert not any('Kiến thức, kinh nghiệm' in ev.text for clause in clauses for ev in clause.evidence)
