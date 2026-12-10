import pytest

from .conftest import mention, cv_of, jd_of, Semantic


def test_skill_evidence_does_not_include_unrelated_job_lines(run):
    from app.domain.evidence import Evidence
    cv=cv_of(mention('React', assertion='USED'))
    cv.projects[0].evidence.append(Evidence(document_id='cv',start=100,end=101,text='⭐'))
    result=run(jd_of(mention('React')),cv)
    assert all(e.text != '⭐' for e in result.requirement_matches[0].evidence)


@pytest.mark.parametrize('assertion,expected', [('USED', 'SATISFIED'), ('STATED', 'SATISFIED'),
    ('LEARNING', 'PARTIAL'), ('ASPIRATIONAL', 'PARTIAL'), ('NEGATED', 'MISSING'), ('UNKNOWN', 'UNKNOWN')])
def test_assertion_policy(run, assertion, expected):
    result = run(jd_of(mention('React')), cv_of(mention('React', assertion=assertion)))
    assert result.requirement_matches[0].status == expected
    assert result.audit['clause:clause'].assertions['React'] == assertion


def test_alias_is_direct_authority(run):
    result = run(jd_of(mention('PostgreSQL')), cv_of(mention('Postgres', assertion='USED', method='ALIAS', concept='TECHNICAL_SKILL:PostgreSQL')))
    assert result.requirement_matches[0].status == 'SATISFIED'
    assert result.requirement_matches[0].normalization_method == 'ALIAS'


def test_used_primary_and_negated_support_are_retained(run):
    cv = cv_of(mention('React', identifier='stated', assertion='STATED', offset=10),
        mention('React', identifier='negated', assertion='NEGATED', offset=20),
        mention('React', identifier='used', assertion='USED', offset=30))
    jd = jd_of(mention('React'))
    result = run(jd, cv)
    assert result.requirement_matches[0].status == 'SATISFIED'
    assert result.requirement_matches[0].candidate_mention_ids == ['used', 'stated', 'negated']
    assert result.audit['clause:clause'].primary_candidate_mention_id == 'used'
    cv.mentions.reverse()
    assert run(jd, cv) == result


def test_unlinked_used_is_not_trustworthy_usage(run):
    result = run(jd_of(mention('React')), cv_of(mention('React', assertion='USED'), link_used=False))
    assert result.requirement_matches[0].status == 'UNKNOWN'


def test_group_specific_is_partial_and_semantic_not_called(run):
    semantic = Semantic('EQUIVALENT')
    result = run(jd_of(mention('PostgreSQL')), cv_of(mention('MySQL', assertion='STATED')), semantic=semantic)
    assert result.requirement_matches[0].status == 'PARTIAL'
    assert result.requirement_matches[0].normalization_method == 'GROUP'
    assert not semantic.calls


def test_exact_across_all_candidates_precedes_fallback(run):
    semantic = Semantic('EQUIVALENT')
    result = run(jd_of(mention('React')), cv_of(mention('Python', assertion='STATED'), mention('React', assertion='STATED')), semantic=semantic)
    assert result.requirement_matches[0].normalization_method == 'EXACT' and not semantic.calls


@pytest.mark.parametrize('answer', ['RELATED', 'EQUIVALENT'])
def test_semantic_specific_cannot_fully_satisfy(run, answer):
    semantic = Semantic(answer)
    result = run(jd_of(mention('React')), cv_of(mention('Python', assertion='USED')), semantic=semantic)
    assert result.requirement_matches[0].status == 'PARTIAL'
    assert result.requirement_matches[0].normalization_method == 'SEMANTIC'
    assert semantic.calls


@pytest.mark.parametrize('assertion', ['STATED', 'USED'])
def test_soft_skill_direct(run, assertion):
    result = run(jd_of(mention('Communication', 'SOFT_SKILL'), category='soft_skill'),
        cv_of(mention('Communication', 'SOFT_SKILL', assertion=assertion)))
    assert result.requirement_matches[0].status == 'SATISFIED'


def test_soft_group_is_not_evidence_of_another_trait(run):
    # User decision 20/11/2026: soft skills sharing only a classification group
    # are different traits (Teamwork is not Communication); reviewed relations still count.
    result = run(jd_of(mention('Communication', 'SOFT_SKILL'), category='soft_skill'),
        cv_of(mention('Teamwork', 'SOFT_SKILL', assertion='STATED')))
    assert result.requirement_matches[0].status == 'MISSING'


def test_cross_type_not_matched(run):
    semantic = Semantic('EQUIVALENT')
    result = run(jd_of(mention('Tài chính', 'MAJOR'), category='education'), cv_of(mention('Tài chính', 'INDUSTRY', assertion='STATED')), semantic=semantic)
    assert result.requirement_matches[0].status == 'MISSING' and not semantic.calls


def test_unresolved_generic_qualifier_does_not_invent_specific_requirement(run):
    target = mention('khả năng truy vấn cơ sở dữ liệu', 'CAPABILITY', method='UNRESOLVED')
    result = run(jd_of(target, qualifier='GENERIC_CAPABILITY'), cv_of(mention('SQL', assertion='USED')))
    assert result.requirement_matches[0].status == 'UNKNOWN'


def test_related_allowed_is_preserved_without_invented_full_status(run):
    result = run(jd_of(mention('PostgreSQL'), qualifier='RELATED_ALLOWED'), cv_of(mention('MySQL', assertion='STATED')))
    assert result.requirement_matches[0].status == 'UNKNOWN'
    assert result.audit['clause:clause'].atom.qualifier == 'RELATED_ALLOWED'


def test_cv_fe_02_company_is_not_skill(run):
    cv = cv_of(mention('Vue.js', assertion='USED'), mention('JavaScript', assertion='USED'),
        mention('React', assertion='LEARNING'), mention('Angular', assertion='NEGATED'))
    # A company field never enters the concept matcher.
    cv.projects[0].name = 'Java Solutions demo'
    for term, status in [('React', 'PARTIAL'), ('Angular', 'MISSING'), ('Java', 'MISSING')]:
        assert run(jd_of(mention(term)), cv).requirement_matches[0].status == status


def test_cv_da_02_learning_stays_partial(run):
    assert run(jd_of(mention('Python')), cv_of(mention('Python', assertion='LEARNING'))).requirement_matches[0].status == 'PARTIAL'

def test_unrelated_unknown_cv_term_does_not_hide_missing_skill(run):
    result = run(jd_of(mention('React')), cv_of(mention('NewTool', method='UNRESOLVED', assertion='STATED')))
    assert result.requirement_matches[0].status == 'MISSING'
    assert result.audit['clause:clause'].required_concept_label == 'React'

def test_domain_requirement_uses_employment_fact_not_skill_list(run):
    from app.domain.candidate import EmploymentFact
    target = mention('Banking', 'INDUSTRY')
    candidate = mention('Banking', 'INDUSTRY', assertion='UNKNOWN')
    cv = cv_of(candidate)
    assert run(jd_of(target,category='experience'),cv).requirement_matches[0].status == 'MISSING'
    cv.employments.append(EmploymentFact(id='job',employment_type='UNKNOWN',industry_mention_id=candidate.id,evidence=[candidate.evidence]))
    result = run(jd_of(target,category='experience'),cv)
    assert result.requirement_matches[0].status == 'SATISFIED'
    assert result.requirement_matches[0].candidate_fact_ids == ['job']

