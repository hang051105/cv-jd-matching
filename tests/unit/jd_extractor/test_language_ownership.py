import pytest


@pytest.mark.parametrize('source', [
    'Tiếng Anh giao tiếp tốt', 'Khả năng giao tiếp bằng tiếng Anh tốt',
    'Khả năng giao tiếp tốt bằng tiếng Anh', 'English communication skills',
    'Communication fluently in English', 'Tiếng Anh để giao tiếp tốt'])
def test_language_phrase_owns_communication_qualifier(extract, source):
    result = extract('Yêu cầu\n'+source)
    assert [m.entity_type for m in result.mentions] == ['LANGUAGE']
    assert [a.category for a in result.requirement_atoms] == ['language']
    assert result.requirement_clauses[0].expression.type == 'ATOM'
    assert source in result.requirement_clauses[0].evidence[0].text
    assert not any('CROSS_CATEGORY' in r.message for r in result.review_items)


@pytest.mark.parametrize('source', [
    'Kỹ năng giao tiếp tốt và sử dụng tiếng Anh thành thạo',
    'Communication and English', 'English và giao tiếp tốt'])
def test_independent_conjuncts_keep_both_categories(extract, source):
    result = extract('Yêu cầu\n'+source)
    assert {a.category for a in result.requirement_atoms} == {'language', 'soft_skill'}
    assert result.requirement_tree.type == 'ALL_OF'
    assert not any('CROSS_CATEGORY' in r.message for r in result.review_items)


def test_technical_alternatives_stay_or(extract):
    result = extract('Yêu cầu\nPython hoặc Docker')
    assert result.requirement_clauses[0].expression.type == 'ANY_OF'


def test_certificate_or_supported_role_duration_remains_cross_category_or(extract):
    result = extract('Yêu cầu\nCó chứng chỉ ISTQB hoặc ít nhất 2 năm kinh nghiệm ở vị trí Business Analyst.')
    assert result.requirement_clauses[0].expression.type == 'ANY_OF'
    assert {a.category for a in result.requirement_atoms} == {'certification', 'experience'}
    assert not any('CROSS_CATEGORY' in r.message for r in result.review_items)


def test_experience_or_industry_is_not_rewritten_as_and():
    from app.domain.requirement import RequirementAtom, RequirementExpression
    from app.domain.entity import EntityMention
    from app.domain.evidence import Evidence
    from app.services.jd_extractor.expressions import group_experience_conditions
    ev = Evidence(document_id='jd',text='Role OR Industry',start=0,end=16)
    mentions = [EntityMention(id=kind,entity_type=kind,surface=kind,normalization_method='UNRESOLVED',evidence=ev) for kind in ('ROLE','INDUSTRY')]
    atoms = [RequirementAtom(id=m.id,category='experience',mention_ids=[m.id],evidence=[ev]) for m in mentions]
    expression = RequirementExpression(type='ANY_OF',children=[RequirementExpression(type='ATOM',atom_id=a.id) for a in atoms])
    assert group_experience_conditions(expression,atoms,mentions) == expression
