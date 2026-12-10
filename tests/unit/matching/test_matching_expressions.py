from .conftest import mention, cv_of, jd_of, Semantic


def test_any_of_valid_alternative(run):
    jd = jd_of([mention('Power BI'), mention('Tableau')], expression='ANY_OF')
    result = run(jd, cv_of(mention('Tableau', assertion='STATED')))
    root = result.requirement_matches[0]
    assert root.status == 'SATISFIED' and len(root.children) == 2
    assert root.children[1].status == 'SATISFIED'


def test_all_of_children_preserved_without_numeric_mean(run):
    result = run(jd_of([mention('Python'), mention('Java')], expression='ALL_OF'), cv_of(mention('Python', assertion='USED')))
    assert result.requirement_matches[0].status == 'MISSING'
    assert [c.status for c in result.requirement_matches[0].children] == ['SATISFIED', 'MISSING']
    assert 'EXPRESSION_AGGREGATE_STATUS_UNSPECIFIED' not in result.audit['clause:clause'].warnings


def test_open_any_of_does_not_upgrade_classification_group(run):
    cv = cv_of(mention('FastAPI', assertion='USED'))
    normal = run(jd_of(mention('Node.js')), cv)
    opened = run(jd_of([mention('Node.js'), mention('NestJS')], expression='OPEN_ANY_OF'), cv)
    assert normal.requirement_matches[0].status == 'PARTIAL'
    assert opened.requirement_matches[0].status == 'PARTIAL'
    assert all(child.status == 'PARTIAL' for child in opened.requirement_matches[0].children)
    assert opened.audit['clause:clause/0'].primary_equivalent is False
    assert opened.audit['clause:clause'].expression_type == 'OPEN_ANY_OF'


def test_open_any_of_exact_and_semantic_equivalence(run):
    jd = jd_of([mention('Node.js'), mention('NestJS')], expression='OPEN_ANY_OF')
    assert run(jd, cv_of(mention('Node.js', assertion='USED'))).requirement_matches[0].status == 'SATISFIED'
    assert run(jd, cv_of(mention('Python', assertion='USED')), semantic=Semantic('EQUIVALENT')).requirement_matches[0].status == 'SATISFIED'
    merely_related = run(jd, cv_of(mention('Python', assertion='USED')), semantic=Semantic('RELATED'))
    assert all(c.status == 'PARTIAL' for c in merely_related.requirement_matches[0].children)


def test_equivalence_cannot_override_learning(run):
    result = run(jd_of(mention('Node.js'), qualifier='EQUIVALENT_ALLOWED'), cv_of(mention('FastAPI', assertion='LEARNING')))
    assert result.requirement_matches[0].status == 'PARTIAL'


def test_ambiguous_is_not_guessed(run):
    result = run(jd_of([mention('SQL'), mention('R'), mention('Python')], expression='AMBIGUOUS'), cv_of(mention('Python', assertion='USED')))
    assert result.requirement_matches[0].status == 'UNKNOWN'
    assert not result.requirement_matches[0].children
    assert result.audit['clause:clause'].warnings == ['AMBIGUOUS_REQUIREMENT_NOT_RESOLVED']
