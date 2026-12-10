import ast
from pathlib import Path

import pytest

from app.domain.candidate import CandidateProfile, CVExtractionResult
from app.services.cv_extractor import CVExtractor
from app.services.cv_extractor.consistency import validate_result
from app.services.cv_extractor.dates import parse_date
from app.services.cv_extractor.structure import lines
from .conftest import document


@pytest.mark.parametrize('text,term,assertion', [
    ('Experience\nDeveloper — A\nUsed Python', 'Python', 'USED'),
    ('Skills\nPython', 'Python', 'STATED'),
    ('Skills\nLearning Python', 'Python', 'LEARNING'),
    ('Career Objective\nWork with Python', 'Python', 'ASPIRATIONAL'),
    ('Skills\nNo experience with Python', 'Python', 'NEGATED'),
    ('Certifications\nISTQB', 'ISTQB', 'OBTAINED'),
    ('Certifications\nĐang học ISTQB', 'ISTQB', 'LEARNING'),
    ('Certifications\nMong muốn ISTQB', 'ISTQB', 'ASPIRATIONAL'),
    ('Certifications\nObtained ISTQB', 'ISTQB', 'OBTAINED'),
    ('Certifications\nĐang ôn thi ISTQB', 'ISTQB', 'PREPARING'),
    ('Education\nĐang học Cử nhân Công nghệ thông tin', 'Cử nhân', 'STUDYING'),
    ('Summary\nPython', 'Python', 'UNKNOWN'),
])
def test_assertions_are_not_normalization_confidence(extract, text, term, assertion):
    found = [m for m in extract(text).mentions if m.surface == term]
    assert len(found) == 1
    assert found[0].assertion == assertion
    assert found[0].normalization_score == 1.0


@pytest.mark.parametrize('raw,precision,components,present', [
    ('2023', 'YEAR', (2023, None, None), False),
    ('02/2023', 'MONTH', (2023, 2, None), False),
    ('2023-02', 'MONTH', (2023, 2, None), False),
    ('Feb 2023', 'MONTH', (2023, 2, None), False),
    ('2023-02-24', 'DAY', (2023, 2, 24), False),
    ('24/02/2023', 'DAY', (2023, 2, 24), False),
    ('03/04/2023', 'UNKNOWN', (None, None, None), False),
    ('2023-02-30', 'UNKNOWN', (None, None, None), False),
    ('13/2023', 'UNKNOWN', (None, None, None), False),
    ('Present', 'UNKNOWN', (None, None, None), True),
    ('Hiện tại', 'UNKNOWN', (None, None, None), True),
    ('sometime', 'UNKNOWN', (None, None, None), False),
])
def test_date_precision_no_fabricated_components(raw, precision, components, present):
    value = parse_date(raw)
    assert value.raw == raw and value.precision == precision
    assert (value.year, value.month, value.day) == components
    assert value.is_present == present


def test_profile_is_separate_from_form_and_contact_guard(extract):
    form = CandidateProfile(full_name='Form Name', email='form@example.com', phone='123', address='Form Address')
    before = form.model_dump()
    result = extract('Contact\nName: Nguyễn Văn A\nEmail: python@example.com\nPhone: 0901234567\nAddress: Java Street\nDOB: 1998-02-24\nGender: Nam\nhttps://github.com/Python\nSkills\nReact')
    assert result.profile.full_name == 'Nguyễn Văn A'
    assert result.profile.email == 'python@example.com'
    assert result.profile.phone == '0901234567'
    assert result.profile.address == 'Java Street'
    assert result.profile.date_of_birth.precision == 'DAY'
    assert result.profile.gender == 'Nam'
    assert result.profile.links == ['https://github.com/Python']
    assert [m.surface for m in result.mentions] == ['React']
    assert form.model_dump() == before


def test_local_education_school_guard_and_present(extract):
    result = extract('Education\nĐại học Tài chính\nCử nhân Công nghệ thông tin\n2024–Present\n\nSchool: College B\nGraduated Cử nhân Tài chính\n2020–2023')
    a, b = result.educations
    mentions = {m.id: m for m in result.mentions}
    assert a.school == 'Đại học Tài chính'
    assert a.assertion == 'STUDYING' and a.end_date.is_present
    assert mentions[a.major_mention_id].surface == 'Công nghệ thông tin'
    assert mentions[a.degree_mention_id].assertion == 'STUDYING'
    assert b.assertion == 'OBTAINED'
    assert mentions[b.major_mention_id].surface == 'Tài chính'
    assert len([m for m in result.mentions if m.entity_type == 'MAJOR']) == 2


def test_degree_subject_is_primary_over_secondary_specialization(extract):
    result = extract('Education\nGraduated Cử nhân Công nghệ thông tin\nChuyên ngành: Tài chính\n2018–2022')
    fact = result.educations[0]
    majors = {m.id:m for m in result.mentions}
    assert majors[fact.major_mention_id].surface == 'Công nghệ thông tin'


def test_date_first_education_does_not_detach_school(extract):
    result = extract('Education\n2024–Present\nĐại học Tài chính\nCử nhân Công nghệ thông tin')
    assert len(result.educations) == 1
    assert result.educations[0].school == 'Đại học Tài chính'
    assert result.educations[0].assertion == 'STUDYING'


def test_certificates_scores_and_language_relations(extract):
    result = extract('Languages\nEnglish — IELTS 6.5; TOEIC 750\nJapanese: Intermediate\nCertifications\nISTQB — 2025')
    mentions = {m.id: m for m in result.mentions}
    assert [(mentions[f.certification_mention_id].surface, f.score) for f in result.certifications] == [('IELTS', 6.5), ('TOEIC', 750), ('ISTQB', None)]
    english = [f for f in result.languages if mentions[f.language_mention_id].surface == 'English']
    assert [(mentions[f.certificate_mention_id].surface, f.score) for f in english] == [('IELTS', 6.5), ('TOEIC', 750)]
    assert result.languages[-1].proficiency_text == 'Intermediate'
    assert all(m.entity_type == 'CERTIFICATION' for m in result.mentions if m.surface in ('IELTS', 'TOEIC'))


def test_language_without_proficiency_and_test_without_language(extract):
    result = extract('Languages\nEnglish\nTOEIC 750')
    assert len(result.languages) == 1
    assert result.languages[0].proficiency_text is None
    assert result.languages[0].certificate_mention_id is None
    assert result.certifications[0].score == 750


def test_evidence_repetition_alias_and_determinism(taxonomy):
    text = 'Skills\nPython, Postgres, C++, C#, .NET, Node.js, CI/CD\nExperience\nDeveloper — A\nUsed Python\nProjects\nProject: Demo\nUsed Python'
    doc = document(text, ['LAYOUT_UNCERTAIN'])
    service = CVExtractor(taxonomy)
    result = service.extract(doc, document_id='cv')
    assert service.extract(doc, document_id='cv').model_dump() == result.model_dump()
    python = [m for m in result.mentions if m.surface == 'Python']
    assert [m.assertion for m in python] == ['STATED', 'USED', 'USED']
    assert len({m.id for m in python}) == 3
    for mention in result.mentions:
        ev = mention.evidence
        assert text[ev.start:ev.end] == ev.text == mention.surface
        assert ev.block_id is not None and ev.page is not None
    assert next(m for m in result.mentions if m.surface == 'Postgres').normalization_method == 'ALIAS'
    assert 'LAYOUT_UNCERTAIN' in result.warnings
    assert CVExtractionResult.model_validate_json(result.model_dump_json()) == result


def test_unresolved_does_not_create_concepts(extract, taxonomy):
    original = dict(taxonomy.by_id)
    result = extract('Skills\nUnlistedTech\nSummary\nTài chính')
    unknown = next(m for m in result.mentions if m.surface == 'UnlistedTech')
    assert unknown.concept_id is None and unknown.normalization_method == 'UNRESOLVED'
    assert 'AMBIGUOUS_ENTITY_TYPE' in result.warnings
    assert all(not r.mandatory for r in result.review_items)
    assert taxonomy.by_id == original


def test_sections_and_unknown_section_not_employment():
    doc = document('Unlabeled Python\nTóm tắt\nA\nMục tiêu nghề nghiệp\nB\nKỹ năng: C++\nKinh nghiệm làm việc\nD\nDự án\nE\nHọc vấn\nF\nChứng chỉ\nG\nNgoại ngữ\nH')
    assert [line.section for line in lines(doc)] == ['UNKNOWN', 'SUMMARY', 'CAREER_OBJECTIVE', 'SKILLS', 'WORK_EXPERIENCE', 'PROJECTS', 'EDUCATION', 'CERTIFICATIONS', 'LANGUAGES']


def test_unknown_section_does_not_invent_fact(extract):
    result = extract('Python\n2020–2023')
    assert not result.employments and not result.projects
    assert result.mentions[0].assertion == 'UNKNOWN'


@pytest.mark.parametrize('clause,expected', [
    ('Mong muốn phát triển React', 'ASPIRATIONAL'),
    ('Chưa có kinh nghiệm sử dụng React', 'NEGATED'),
    ('Learning to develop React', 'LEARNING'),
])
def test_governing_assertion_is_not_replaced_by_nested_usage_verb(extract, clause, expected):
    result = extract('Experience\nDeveloper — A\n' + clause)
    assert next(m for m in result.mentions if m.surface == 'React').assertion == expected


def test_skill_assertion_prose_does_not_emit_words_as_skills(extract):
    result = extract('Skills\nChưa có kinh nghiệm Angular\nĐang học React')
    assert [(m.surface, m.assertion) for m in result.mentions] == [('Angular', 'NEGATED'), ('React', 'LEARNING')]


def test_role_of_colleague_is_not_attached_as_candidates_position(extract):
    result = extract('Experience\nBackend Developer — A\nWorked with Business Analyst using Python')
    role = next(m for m in result.mentions if m.id == result.employments[0].role_mention_id)
    assert role.surface == 'Backend Developer'


def test_unresolved_capability_keeps_usage_and_fact_relation(extract):
    result = extract('Projects\nProject: Demo\nUsed khả năng truy vấn cơ sở dữ liệu')
    capability = next(m for m in result.mentions if m.entity_type == 'CAPABILITY')
    assert capability.concept_id is None and capability.normalization_method == 'UNRESOLVED'
    assert capability.assertion == 'USED'
    assert capability.id in result.projects[0].skill_mention_ids


def test_taxonomy_snapshot_remains_pinned(taxonomy):
    service = CVExtractor(taxonomy)
    taxonomy.version = 'other-version'
    taxonomy.by_canonical.clear()
    result = service.extract(document('Skills\nPython'), document_id='cv')
    assert result.taxonomy_version == 'test-published'
    assert result.mentions[0].normalization_method == 'EXACT'


def test_requires_loaded_taxonomy(taxonomy):
    taxonomy.version = None
    with pytest.raises(ValueError, match='PUBLISHED'):
        CVExtractor(taxonomy)


def test_date_first_employment_retains_structure(extract):
    result = extract('Experience\n2020–Present\nBackend Developer — Java Solutions\nUsed Python')
    assert len(result.employments) == 1
    fact = result.employments[0]
    assert fact.company == 'Java Solutions' and fact.position_raw == 'Backend Developer'
    assert fact.start_date.raw == '2020' and fact.end_date.is_present
    assert not any(m.surface == 'Java' for m in result.mentions)


def test_unknown_certificate_remains_auditable(extract):
    result = extract('Certifications\nPreparing for Unlisted Cloud Certificate\n2025')
    assert len(result.certifications) == 1
    mention = result.mentions[0]
    assert mention.surface == 'Unlisted Cloud Certificate'
    assert mention.normalization_method == 'UNRESOLVED' and mention.concept_id is None
    assert mention.assertion == 'PREPARING'
    assert result.certifications[0].status == 'PREPARING'


def test_unknown_degree_and_major_stay_local(extract):
    result = extract('Education\nSchool: Institute A\nDegree: Unlisted qualification\nMajor: Unlisted field\n2020–2024')
    fact = result.educations[0]
    by_id = {m.id: m for m in result.mentions}
    assert by_id[fact.degree_mention_id].surface == 'Unlisted qualification'
    assert by_id[fact.major_mention_id].surface == 'Unlisted field'
    assert all(m.normalization_method == 'UNRESOLVED' for m in result.mentions)


def test_consistency_rejects_wrong_type_and_duplicate_ids(extract):
    text = 'Experience\nBackend Developer — A\nUsed Python'
    result = extract(text)
    result.employments[0].role_mention_id = result.employments[0].skill_mention_ids[0]
    with pytest.raises(ValueError, match='wrong-type'):
        validate_result(result, document(text))
    result = extract(text)
    result.mentions.append(result.mentions[0])
    with pytest.raises(ValueError, match='Duplicate CV mention'):
        validate_result(result, document(text))
    result = extract(text)
    result.employments.append(result.employments[0])
    with pytest.raises(ValueError, match='Duplicate CV fact'):
        validate_result(result, document(text))


def test_consistency_rejects_swapped_test_scores(extract):
    text = 'Languages\nEnglish — IELTS 6.5; TOEIC 750'
    result = extract(text)
    result.certifications[0].score = 750
    with pytest.raises(ValueError, match='certificate evidence'):
        validate_result(result, document(text))


def test_consistency_rejects_cross_language_certificate(extract):
    text = 'Languages\nEnglish — IELTS 6.5; Japanese — TOEIC 750'
    result = extract(text)
    result.languages[0].certificate_mention_id = result.languages[1].certificate_mention_id
    result.languages[0].score = result.languages[1].score
    with pytest.raises(ValueError, match='language boundary'):
        validate_result(result, document(text))


def test_consistency_rejects_cross_job_reference(extract):
    text = 'Experience\nDeveloper — A\nUsed Python\nDeveloper — B\nUsed Java'
    result = extract(text)
    result.employments[0].skill_mention_ids = result.employments[1].skill_mention_ids
    with pytest.raises(ValueError, match='boundary'):
        validate_result(result, document(text))


def test_consistency_rejects_invalid_evidence(extract):
    result = extract('Skills\nPython')
    result.mentions[0].evidence.text = 'Golang'
    with pytest.raises(ValueError, match='canonical_text'):
        validate_result(result, document('Skills\nPython'))


def test_phase_boundary():
    root = Path(__file__).resolve().parents[3] / 'app' / 'services' / 'cv_extractor'
    assert (root / 'extractor.py').exists()
    forbidden = {'matching', 'scoring', 'temporal', 'fastapi', 'beanie', 'motor', 'pymongo', 'sentence_transformers'}
    for file in root.glob('*.py'):
        tree = ast.parse(file.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
            assert not any(set(name.split('.')) & forbidden for name in names)
    assert 'relevant_years' not in CVExtractionResult.model_fields
    assert 'total_years' not in CVExtractionResult.model_fields

def test_programming_language_label_and_foreign_language_remain_separate(extract):
    cv = extract('Giới thiệu\nLập trình viên Python.\nKỹ năng\nNgôn ngữ: Python\nNgôn ngữ: Tiếng Anh')
    assert any(m.surface == 'Python' and m.evidence.section == 'SUMMARY' for m in cv.mentions)
    assert any(m.surface == 'Python' and m.evidence.section == 'SKILLS' for m in cv.mentions)
    assert any(m.surface == 'Tiếng Anh' and m.evidence.section == 'LANGUAGES' for m in cv.mentions)

def test_pdf_skill_table_cells_do_not_open_foreign_language_section():
    from app.services.document_parser.service import DocumentParserService

    path = Path(__file__).resolve().parents[2] / 'fixtures/cv_pdfs/CV012_JD012.pdf'  # copy of benchmark CV012
    parsed = DocumentParserService().parse_file(path.read_bytes(), document_type='CV').document
    sections = lines(parsed, known_skill_terms={'html5', 'css3', 'javascript'})
    html, = [line for line in sections if line.text.startswith('HTML5, CSS3')]
    english, = [line for line in sections if 'Tiếng Anh: đọc hiểu' in line.text]
    assert html.section == 'SKILLS'
    assert english.section == 'LANGUAGES'
    assert parsed.canonical_text[html.start:html.end] == html.text
