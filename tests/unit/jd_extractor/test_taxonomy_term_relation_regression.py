"""Reviewed alias subset: gaps must not be filled by semantic invention."""
import pytest

from app.services.taxonomy_normalization import normalize_taxonomy_text as normalize_term


@pytest.fixture(autouse=True)
def reviewed_terms(taxonomy):
    rows = [
        ('TECHNICAL_SKILL', 'Angular', []),
        ('TECHNICAL_SKILL', '.NET', ['NET']),
        ('TECHNICAL_SKILL', 'ASP.NET', []),
        ('TECHNICAL_SKILL', 'Database', ['CSDL']),
        ('TECHNICAL_SKILL', 'Oracle Database', ['ORACLE', 'OracleDB']),
        ('TECHNICAL_SKILL', 'Microsoft SQL Server', ['MS SQL Server', 'MSSQL']),
        ('SOFT_SKILL', 'Làm việc độc lập', []),
        ('SOFT_SKILL', 'Chịu áp lực công việc', ['chịu được áp lực công việc']),
        ('SOFT_SKILL', 'Tư duy phân tích', ['analytical', 'kĩ năng phân tích']),
        ('SOFT_SKILL', 'Tư duy logic', []),
        ('SOFT_SKILL', 'Giải quyết vấn đề', []),
        ('TECHNICAL_SKILL', 'Cause and Effect Diagram', []),
        ('TECHNICAL_SKILL', 'I/O Systems', []),
        ('TECHNICAL_SKILL', 'PL/SQL Package', []),
        ('TECHNICAL_SKILL', 'Chef', []),
        ('ROLE', 'Chef', []),
        ('ROLE', '.NET Developer', []),
    ]
    taxonomy.by_canonical.pop(('TECHNICAL_SKILL', normalize_term('Oracle')))
    for kind, name, aliases in rows:
        concept = dict(concept_id=f'{kind}:{name}', entity_type=kind, canonical=name, aliases=aliases, group=None)
        taxonomy.by_canonical[kind, normalize_term(name)] = concept
        for alias in aliases:
            taxonomy.by_alias[kind, normalize_term(alias)] = concept


def names(result):
    return {m.canonical_name for m in result.mentions if m.canonical_name}


def test_compound_names_are_not_split_into_unresolved_siblings(extract):
    source = 'Yêu cầu\nCó kiến thức về Cause and Effect Diagram, Python and I/O Systems.'
    result = extract(source)
    assert names(result) == {'Cause and Effect Diagram', 'Python', 'I/O Systems'}
    assert all(m.concept_id for m in result.mentions)
    assert len(result.requirement_atoms) == 3
    for mention in result.mentions:
        assert source[mention.evidence.start:mention.evidence.end] == mention.surface


@pytest.mark.parametrize('term', ['I/O Systems', 'PL/SQL Package'])
def test_full_reviewed_name_can_extend_a_protected_slash_term(extract, term):
    result = extract('Yêu cầu\nSử dụng ' + term + '.')
    assert names(result) == {term}
    assert len(result.mentions) == 1


@pytest.mark.parametrize('sentence,kind,canonical', [
    ('Có kinh nghiệm sử dụng Chef.', 'TECHNICAL_SKILL', 'Chef'),
    ('Có kinh nghiệm làm việc ở vị trí Chef.', 'ROLE', 'Chef'),
    ('Có kinh nghiệm làm việc ở vị trí .NET Developer.', 'ROLE', '.NET Developer'),
])
def test_explicit_tool_or_role_context_preserves_reviewed_identity(extract, sentence, kind, canonical):
    result = extract('Yêu cầu\n' + sentence)
    assert [(m.entity_type, m.canonical_name) for m in result.mentions] == [(kind, canonical)]


def test_dotnet_case_and_original_offsets(extract):
    source = 'Yêu cầu\nKinh nghiệm lập trình ứng dụng với Angular, .Net.'
    result = extract(source)
    assert names(result) == {'Angular', '.NET'}
    mention = next(m for m in result.mentions if m.canonical_name == '.NET')
    assert mention.surface == '.Net'
    assert mention.normalization_method == 'EXACT'
    assert source[mention.evidence.start:mention.evidence.end] == '.Net'


@pytest.mark.parametrize('surface,canonical,method', [
    ('.NET', '.NET', 'EXACT'), ('.net', '.NET', 'EXACT'),
    ('.NET Core', '.NET', 'EXACT'), ('NET', '.NET', 'ALIAS'),
    ('ASP.NET', 'ASP.NET', 'EXACT'), ('asp.net', 'ASP.NET', 'EXACT'),
    ('C#', 'C#', 'EXACT'), ('c#', 'C#', 'EXACT'),
    ('C++', 'C++', 'EXACT'), ('c++', 'C++', 'EXACT'),
    ('Node.js', 'Node.js', 'EXACT'), ('node.JS', 'Node.js', 'EXACT'),
])
def test_punctuation_terms_preserve_taxonomy_identity(extract, surface, canonical, method):
    result = extract('Yêu cầu\n' + surface)
    assert len(result.mentions) == 1
    mention = result.mentions[0]
    assert (mention.canonical_name, mention.normalization_method) == (canonical, method)


def test_adjacent_punctuation_terms_and_longest_match(extract):
    result = extract('Yêu cầu\nC#/.NET, ASP.NET, Node.js')
    assert names(result) == {'C#', '.NET', 'ASP.NET', 'Node.js'}
    assert not any(m.surface == 'NET' for m in result.mentions)


@pytest.mark.parametrize('separator', [' ', '\n'])
def test_one_of_database_examples_keep_list_scope(extract, separator):
    result = extract('Yêu cầu\nKinh nghiệm làm việc với một trong các hệ thống CSDL như:'
                     + separator + 'Oracle, MS SQL Server, PostgreSQL ...')
    assert len(result.requirement_clauses) == 1
    expression = result.requirement_clauses[0].expression
    assert expression.type == 'ANY_OF'
    assert len(expression.children) == 3
    assert names(result) == {'Database', 'Oracle Database', 'Microsoft SQL Server', 'PostgreSQL'}
    by_mention = {m.id: m for m in result.mentions}
    atom_names = {by_mention[mid].canonical_name for a in result.requirement_atoms for mid in a.mention_ids}
    assert atom_names == {'Oracle Database', 'Microsoft SQL Server', 'PostgreSQL'}
    assert all(a.qualifier == 'NORMAL' for a in result.requirement_atoms)


@pytest.mark.parametrize('text', [
    'một trong Angular, Docker, PostgreSQL',
    'một trong các công nghệ Angular, Docker và PostgreSQL',
    'one of Angular, Docker, PostgreSQL',
    'Oracle hoặc PostgreSQL', 'Oracle hay PostgreSQL',
])
def test_explicit_or_cues(extract, text):
    result = extract('Yêu cầu\n' + text)
    assert result.requirement_clauses[0].expression.type == 'ANY_OF'


def test_middle_choice_scope_requires_review(extract):
    result = extract('Yêu cầu\nGit và một trong Angular, Docker')
    assert result.requirement_clauses[0].expression.type == 'AMBIGUOUS'


def test_heading_starts_new_clause_after_choice_intro(extract):
    result = extract('Yêu cầu\nmột trong các công nghệ như:\nƯu tiên: Docker và PostgreSQL')
    assert len(result.requirement_clauses) == 2
    assert result.requirement_clauses[1].requiredness == 'PREFERRED'


def test_pressure_source_is_taxonomy_gap(extract):
    result = extract('Yêu cầu\nKhả năng làm việc độc lập và chịu áp lực trong môi trường nhịp độ cao.')
    assert names(result) == {'Làm việc độc lập'}
    assert 'chịu áp lực' not in names(result)


def test_pressure_approved_alias_is_recognized(extract):
    result = extract('Yêu cầu\nKhả năng làm việc độc lập và chịu được áp lực công việc.')
    assert names(result) == {'Làm việc độc lập', 'Chịu áp lực công việc'}
    mention = next(m for m in result.mentions if m.canonical_name == 'Chịu áp lực công việc')
    assert mention.normalization_method == 'ALIAS'


def test_analysis_orthographic_variant_uses_reviewed_alias(extract):
    result = extract('Yêu cầu\nKỹ năng phân tích, phản biện, tư duy logic và giải quyết vấn đề tốt.')
    assert names(result) == {'Tư duy phân tích', 'Tư duy logic', 'Giải quyết vấn đề'}


def test_analysis_approved_alias_is_recognized(extract):
    result = extract('Yêu cầu\nKĩ năng phân tích, tư duy logic và giải quyết vấn đề tốt.')
    assert names(result) == {'Tư duy phân tích', 'Tư duy logic', 'Giải quyết vấn đề'}
    assert next(m for m in result.mentions if m.canonical_name == 'Tư duy phân tích').normalization_method == 'ALIAS'


def test_unapproved_dotnet_alias_is_not_invented(extract):
    assert '.NET' not in names(extract('Yêu cầu\ndotnet'))


@pytest.mark.parametrize('text', ['x.NET', 'ASP.NETSomething', 'Node.jsx'])
def test_punctuation_terms_do_not_match_inside_other_names(extract, text):
    assert not names(extract('Yêu cầu\n' + text))


def test_and_or_keeps_existing_review_policy(extract):
    assert extract('Yêu cầu\nAngular and/or Docker').requirement_clauses[0].expression.type == 'AMBIGUOUS'
