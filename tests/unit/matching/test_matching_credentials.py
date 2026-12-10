import pytest

from app.domain.candidate import EducationFact, CertificationFact, LanguageFact
from app.domain.requirement import NumericConstraint
from .conftest import mention, cv_of, jd_of, Semantic


def educated(degree, major='Tài chính', assertion='OBTAINED'):
    d, m = mention(degree, 'DEGREE', assertion=assertion), mention(major, 'MAJOR', assertion=assertion, offset=50)
    cv = cv_of(d, m)
    cv.educations.append(EducationFact(id='edu', degree_mention_id=d.id, major_mention_id=m.id,
        assertion=assertion, evidence=[d.evidence, m.evidence]))
    return cv


@pytest.mark.parametrize('candidate,status', [('Đại học', 'SATISFIED'), ('Thạc sĩ', 'SATISFIED'), ('Cao đẳng', 'MISSING')])
def test_degree_ordinal(run, candidate, status):
    result = run(jd_of(mention('Đại học', 'DEGREE'), category='education'), educated(candidate))
    assert result.requirement_matches[0].status == status
    if candidate != 'Đại học':
        assert result.requirement_matches[0].normalization_method is None
        assert result.audit['clause:clause'].authorities[candidate] == 'ORDINAL'


def test_major_independent_from_degree(run):
    cv = educated('Cao đẳng')
    assert run(jd_of(mention('Đại học', 'DEGREE'), category='education'), cv).requirement_matches[0].status == 'MISSING'
    assert run(jd_of(mention('Tài chính', 'MAJOR'), category='education'), cv).requirement_matches[0].status == 'SATISFIED'


@pytest.mark.parametrize('major,semantic,method', [('Tài chính', None, 'EXACT'), ('Kế toán', None, 'GROUP'), ('Công nghệ thông tin', Semantic('RELATED'), 'SEMANTIC')])
def test_major_authorities(run, major, semantic, method):
    result = run(jd_of(mention('Tài chính', 'MAJOR'), category='education'), educated('Đại học', major), semantic=semantic)
    assert result.requirement_matches[0].status == ('SATISFIED' if method == 'EXACT' else 'PARTIAL')
    assert result.requirement_matches[0].normalization_method == method


def test_related_major_requires_explicit_related_qualifier(run):
    cv = educated('Đại học', 'Kế toán')
    assert run(jd_of(mention('Tài chính', 'MAJOR'), category='education', qualifier='RELATED_ALLOWED'), cv).requirement_matches[0].status == 'SATISFIED'


def test_major_hierarchy_is_directional(taxonomy, run):
    taxonomy.by_id['MAJOR:Kế toán']['relations'] = [{'type': 'SPECIALIZATION_OF', 'target_concept_id': 'MAJOR:Tài chính'}]
    result = run(jd_of(mention('Tài chính', 'MAJOR'), category='education'), educated('Đại học', 'Kế toán'))
    assert result.requirement_matches[0].status == 'SATISFIED'
    assert result.audit['clause:clause'].taxonomy_relation_direction == 'NARROWER'
    reverse = run(jd_of(mention('Kế toán', 'MAJOR'), category='education'), educated('Đại học', 'Tài chính'))
    assert reverse.requirement_matches[0].status == 'PARTIAL'


def test_studying_is_not_completed(run):
    cv = educated('Đại học', assertion='STUDYING')
    # Decision 13/11/2026: studying with an undeterminable year and a resolved major
    # earns configured partial credit; it is never a completed degree.
    assert run(jd_of(mention('Đại học', 'DEGREE'), category='education'), cv).requirement_matches[0].status == 'PARTIAL'
    assert cv.educations[0].assertion == 'STUDYING'


def certified(name='ISTQB', assertion='OBTAINED', score=None):
    m = mention(name, 'CERTIFICATION', assertion=assertion)
    cv = cv_of(m)
    cv.certifications.append(CertificationFact(id='cert', certification_mention_id=m.id, status=assertion, score=score, evidence=[m.evidence]))
    return cv


@pytest.mark.parametrize('name,assertion,status', [('ISTQB', 'OBTAINED', 'SATISFIED'), ('ISTQB', 'PREPARING', 'PARTIAL'),
    ('ISTQB', 'UNKNOWN', 'UNKNOWN'), ('Other QA Certificate', 'PREPARING', 'PARTIAL'), ('Other QA Certificate', 'OBTAINED', 'UNKNOWN')])
def test_certification_assertions(run, name, assertion, status):
    cv = certified(name, assertion)
    result = run(jd_of(mention('ISTQB', 'CERTIFICATION'), category='certification'), cv)
    assert result.requirement_matches[0].status == status
    assert cv.certifications[0].status == assertion


def language_jd(comparator='GTE', value=6):
    return jd_of(mention('IELTS', 'CERTIFICATION'), category='language', numeric=NumericConstraint(comparator=comparator, value=value))


def table():
    # Synthetic fixture only; these ranges are NOT an approved production conversion.
    return dict(version='synthetic-language-v1', source='unit test fixture', status='PUBLISHED', mappings=[
        dict(test_name='IELTS', min_score=6, max_score=6.5, min_inclusive=True, max_inclusive=True, cefr_level='B2'),
        dict(test_name='TOEIC', min_score=800, max_score=850, min_inclusive=True, max_inclusive=True, cefr_level='B2')])


@pytest.mark.parametrize('comparator,value,status', [('GTE', 6, 'SATISFIED'), ('GT', 6, 'MISSING'), ('LT', 7, 'SATISFIED'), ('EQ', 6, 'SATISFIED')])
def test_same_test_numeric_comparison(run, comparator, value, status):
    result = run(language_jd(comparator, value), certified('IELTS', score=6))
    assert result.requirement_matches[0].status == status
    assert result.audit['clause:clause'].language_comparisons[0]['method'] == 'SAME_TEST'


def test_cross_test_versioned_cefr(run):
    result = run(language_jd(), certified('TOEIC', score=800), language_table=table())
    assert result.requirement_matches[0].status == 'SATISFIED'
    assert result.language_conversion_version == 'synthetic-language-v1'
    detail = result.audit['clause:clause'].language_comparisons[0]
    assert detail['candidate_cefr'] == detail['required_cefr'] == 'B2'


def test_missing_or_conflicting_conversion_unknown(run):
    cv = certified('TOEIC', score=800)
    assert run(language_jd(), cv).requirement_matches[0].status == 'UNKNOWN'
    ambiguous = table()
    ambiguous['mappings'].append(dict(test_name='TOEIC', min_score=800, max_score=900, cefr_level='C1'))
    assert run(language_jd(), cv, language_table=ambiguous).requirement_matches[0].status == 'UNKNOWN'


def test_generic_english_cannot_invent_numeric_ielts(run):
    m = mention('English', 'LANGUAGE', assertion='STATED')
    cv = cv_of(m)
    cv.languages.append(LanguageFact(id='english', language_mention_id=m.id, proficiency_text='good', assertion='STATED', evidence=[m.evidence]))
    assert run(language_jd(), cv).requirement_matches[0].status == 'UNKNOWN'


def test_unpublished_conversion_rejected(run):
    invalid = table()
    invalid['status'] = 'DRAFT'
    with pytest.raises(ValueError, match='PUBLISHED'):
        run(language_jd(), certified('TOEIC', score=800), language_table=invalid)


def test_preparing_numeric_test_not_treated_as_obtained(run):
    assert run(language_jd(), certified('IELTS', assertion='PREPARING', score=6.5)).requirement_matches[0].status == 'UNKNOWN'


def test_jd_fs_language_any_of(run):
    jd = jd_of([mention('TOEIC', 'CERTIFICATION'), mention('IELTS', 'CERTIFICATION')], category='language', expression='ANY_OF')
    jd.requirement_atoms[0].numeric_constraint = NumericConstraint(comparator='GTE', value=600)
    jd.requirement_atoms[1].numeric_constraint = NumericConstraint(comparator='GTE', value=5.5)
    result = run(jd, certified('TOEIC', score=650))
    assert result.requirement_matches[0].status == 'SATISFIED'
    assert len(result.requirement_matches[0].children) == 2
