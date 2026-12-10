import pytest


@pytest.mark.parametrize('text,kind', [
    ('Python', 'ATOM'), ('Python và FastAPI', 'ALL_OF'), ('Power BI hoặc Tableau', 'ANY_OF'),
    ('Node.js / NestJS / hoặc công nghệ tương đương', 'OPEN_ANY_OF'),
    ('Node.js/NestJS/or equivalent technology', 'OPEN_ANY_OF'),
    ('SQL, R hoặc Python', 'ANY_OF'), ('Python and FastAPI or SQL', 'AMBIGUOUS'),
])
def test_expression_structure(extract, text, kind):
    result = extract('Requirements\n' + text)
    expression = result.requirement_clauses[0].expression
    assert expression.type == kind
    assert expression.source_text == text
    assert len(result.requirement_clauses) == 1
    if kind == 'AMBIGUOUS':
        assert any('AMBIGUOUS' in r.message and r.mandatory and not r.resolved for r in result.review_items)


@pytest.mark.parametrize('text,qualifier', [('Python', 'NORMAL'), ('Cơ sở dữ liệu như Oracle', 'NORMAL'),
                                         ('Python hoặc công nghệ tương đương', 'EQUIVALENT_ALLOWED'),
                                         ('Python và công nghệ liên quan', 'RELATED_ALLOWED')])
def test_qualifiers(extract, text, qualifier):
    assert extract('Requirements\n' + text).requirement_atoms[0].qualifier == qualifier


@pytest.mark.parametrize('text', ['như Oracle', 'such as Oracle', 'for example Oracle', 'e.g. Oracle', 'công cụ (Oracle)'])
def test_list_introductions_do_not_create_unscorable_example_labels(text):
    from app.services.jd_extractor.constraints import qualifier
    start=text.index('Oracle')
    assert qualifier(text,start,'TECHNICAL_SKILL',start+6,'Oracle') == 'NORMAL'


@pytest.mark.parametrize('term', ['CI/CD', 'TCP/IP', 'I/O', 'PL/SQL', 'A/B testing', 'SAP S/4HANA', 'Google Cloud Pub/Sub', 'C++', 'C#', '.NET', 'Node.js'])
def test_lexical_technical_tokens(extract, term):
    result = extract('Requirements\n' + term)
    assert [m.surface for m in result.mentions] == [term]
    assert result.requirement_clauses[0].expression.type == 'ATOM'


@pytest.mark.parametrize('phrase,comparator,value,upper', [
    ('trên 2 năm', 'GT', 2, None), ('ít nhất 3 năm', 'GTE', 3, None), ('2 năm', 'GTE', 2, None),
    ('dưới 3 năm', 'LT', 3, None), ('tối đa 4 năm', 'LTE', 4, None), ('1–2 năm', 'BETWEEN', 1, 2),
    ('>2 years', 'GT', 2, None), ('>=2 years', 'GTE', 2, None), ('<=3 years', 'LTE', 3, None),
])
def test_numeric_comparators(extract, phrase, comparator, value, upper):
    result = extract('Requirements\n' + phrase + ' kinh nghiệm')
    constraint = result.requirement_atoms[0].experience_constraint.duration
    assert (constraint.comparator, constraint.value, constraint.upper_value) == (comparator, value, upper)
    assert constraint.unit == 'years'


def test_experience_relations_and_company_history(extract):
    result = extract('Requirements\nCó ít nhất 3 năm kinh nghiệm Business Analyst trong B2B SaaS')
    assert len(result.requirement_atoms) == 1
    exp = result.requirement_atoms[0].experience_constraint
    mentions = {m.id: m for m in result.mentions}
    assert mentions[exp.role_mention_id].canonical_name == 'Business Analyst'
    assert mentions[exp.industry_mention_id].canonical_name == 'B2B SaaS'
    assert exp.duration.comparator == 'GTE'
    history = extract('Giới thiệu công ty\nCông ty có hơn 10 năm kinh nghiệm với Python')
    assert not any(a.experience_constraint for a in history.requirement_atoms)
    assert history.requirement_tree is None


def test_degree_major_and_language_relation(extract):
    education = extract('Requirements\nTốt nghiệp Đại học ngành Công nghệ thông tin')
    assert {m.entity_type.value for m in education.mentions} == {'DEGREE', 'MAJOR'}
    assert education.requirement_clauses[0].expression.type == 'ALL_OF'
    language = extract('Requirements\nTiếng Anh tốt IELTS > 5.5 preferred')
    assert len(language.requirement_atoms) == 1
    atom = language.requirement_atoms[0]
    assert len(atom.mention_ids) == 2
    assert atom.category == 'language'
    assert atom.numeric_constraint.comparator == 'GT'
    assert atom.numeric_constraint.value == 5.5
    assert language.requirement_clauses[0].requiredness == 'PREFERRED'
    assert next(m for m in language.mentions if m.surface == 'IELTS').entity_type == 'CERTIFICATION'


def test_language_alternatives_no_conversion(extract):
    result = extract('Requirements\nTOEIC 600 OR IELTS 5.5')
    assert result.requirement_clauses[0].expression.type == 'ANY_OF'
    assert [a.numeric_constraint.value for a in result.requirement_atoms] == [600, 5.5]
    assert all(a.numeric_constraint.comparator == 'EQ' for a in result.requirement_atoms)


def test_malformed_or_unknown_requirement_requires_review(extract):
    result = extract('Requirements\nA condition with no recognized entity')
    assert result.requirement_clauses[0].expression.type == 'AMBIGUOUS'
    assert result.requirement_clauses[0].evidence[0].text == 'A condition with no recognized entity'


def test_school_text_does_not_create_major(extract):
    result = extract('Requirements\nTốt nghiệp trường Đại học Công nghệ thông tin')
    assert not any(m.entity_type == 'MAJOR' for m in result.mentions)

