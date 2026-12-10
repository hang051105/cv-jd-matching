from pathlib import Path


def test_user_fullstack_jd_structure_and_duration(extract):
    source = Path(__file__).with_name('fullstack_jd_regression.txt').read_text(encoding='utf-8-sig')
    result = extract(source)
    active = [c for c in result.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')]
    texts = [c.evidence[0].text for c in active]
    assert not any(t.startswith(('3. ', '3.1 ', '3.2 ', '3.3 ', '3.4 ', '4. ')) for t in texts)
    assert not any('Dự án Package' in t or 'Thứ 2' in t for t in texts)
    duration = next(a.experience_constraint.duration for a in result.requirement_atoms
                    if a.experience_constraint and a.experience_constraint.duration.value == 3)
    assert duration.comparator == 'GTE'
    assert any('; hoặc' in t for t in texts)


def test_explicit_one_of_lists_keep_nested_groups(extract):
    result = extract('Yêu cầu\nThành thạo tối thiểu 1 ngôn ngữ Back-end (Python, Node.js, .NET, Go...) và 1 Front-end framework (FastAPI, NestJS)')
    expression = result.requirement_clauses[0].expression
    assert expression.type == 'ALL_OF'
    assert [c.type for c in expression.children] == ['ANY_OF', 'ANY_OF']
    assert [len(c.children) for c in expression.children] == [4, 2]


def test_ai_technical_context_does_not_create_education_requirement(extract):
    result = extract('Yêu cầu\nSử dụng công cụ AI trong công việc')
    assert {a.category for a in result.requirement_atoms} == {'technical'}
    assert not any(m.entity_type == 'MAJOR' for m in result.mentions)
    education = extract('Yêu cầu\nTốt nghiệp chuyên ngành AI')
    assert any(m.entity_type == 'MAJOR' for m in education.mentions)


def test_semicolon_or_keeps_single_alternative(extract):
    result = extract('Yêu cầu\nPython; hoặc FastAPI')
    assert len(result.requirement_clauses) == 1
    assert result.requirement_clauses[0].expression.type == 'ANY_OF'


def test_unrecognized_prose_is_not_invented_as_mandatory_skills(extract):
    result = extract('Yêu cầu\nBạn là người ham tìm tòi những điều mới')
    assert result.requirement_clauses[0].expression.type == 'AMBIGUOUS'
    assert not result.requirement_atoms


def test_role_alternatives_do_not_become_technical_skills(extract):
    result = extract('Yêu cầu\nTừ 3 năm kinh nghiệm ở vai trò Fullstack (hoặc Front-end + Back-end).')
    assert len(result.requirement_atoms) == 1
    atom = result.requirement_atoms[0]
    assert atom.category == 'experience'
    assert atom.experience_constraint.duration.value == 3
    role = next(m for m in result.mentions if m.id == atom.experience_constraint.role_mention_id)
    assert role.surface == 'Fullstack (hoặc Front-end + Back-end)'
    assert role.concept_id is None


def test_repeated_conjunctive_skills_keep_evidence_once(extract):
    result = extract('Yêu cầu\nPython\nPython và FastAPI')
    python_atoms = [a for a in result.requirement_atoms if any(m.id in a.mention_ids and m.surface == 'Python' for m in result.mentions)]
    assert len(python_atoms) == 1
    assert len(python_atoms[0].evidence) == 2
    # An OR alternative must remain independently scoped.
    alternative = extract('Yêu cầu\nPython\nPython hoặc FastAPI')
    assert len(alternative.requirement_atoms) == 3


def test_related_major_does_not_mark_degree_as_related(extract):
    result = extract('Yêu cầu\nTốt nghiệp Đại học chuyên ngành Công nghệ thông tin hoặc ngành liên quan.')
    for atom in result.requirement_atoms:
        kind = next(m.entity_type for m in result.mentions if m.id in atom.mention_ids)
        assert atom.qualifier == ('RELATED_ALLOWED' if kind == 'MAJOR' else 'NORMAL')

def test_plain_lists_and_local_slash_alternatives(extract):
    assert extract('Yêu cầu\nPython, FastAPI, Redis').requirement_tree.type == 'ALL_OF'
    tree = extract('Yêu cầu\nPython/FastAPI, Redis').requirement_tree
    assert tree.type == 'ALL_OF'
    assert [c.type for c in tree.children] == ['ANY_OF', 'ATOM']

def test_extraction_matching_scoring_and_summary_end_to_end(extract, taxonomy):
    from datetime import date
    from app.domain.document import ParsedDocument
    from app.domain.scoring import ScoringConfig
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    from app.services.explanation import ExplanationService
    jd = extract('Yêu cầu\nPython, FastAPI\nTối thiểu 2 năm kinh nghiệm\nTốt nghiệp Đại học chuyên ngành Công nghệ thông tin')
    source = 'Experience\nBackend Developer\n01/2022 - 01/2025\nSử dụng Python và FastAPI\nEducation\nTốt nghiệp Đại học chuyên ngành Công nghệ thông tin'
    cv = CVExtractor(taxonomy).extract(ParsedDocument(raw_text=source, canonical_text=source, parsing_method='TEXT'), document_id='cv')
    config = ScoringConfig()
    matched = MatchingEngine(taxonomy).match(jd, cv, reference_date=date(2026, 10, 1), scoring_config=config)
    scored = resolve_runtime_scores(ScoringEngine().score(matched, config, config_version='test', jd_metadata=jd))
    categories = {row.category:row for row in scored.category_scores}
    assert all(categories[key].active and categories[key].score == 1 for key in ('technical', 'experience', 'education'))
    assert scored.final_score == 100
    assert 'PARTIAL_SCORING_COVERAGE' not in scored.diagnostics
    explained = ExplanationService().explain(matched, scored, jd=jd, cv=cv)
    assert explained.strengths and not explained.gaps
    assert all(item.evidence_ids for item in explained.strengths)
