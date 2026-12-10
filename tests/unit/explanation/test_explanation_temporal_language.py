from decimal import Decimal

import pytest

from app.domain.candidate import EmploymentFact
from app.domain.entity import EntityMention
from app.domain.evidence import Evidence
from app.domain.matching import ExperienceBreakdown
from app.domain.requirement import ExperienceConstraint, NumericConstraint
from app.domain.scoring import ScoringConfig
from app.services.temporal_engine.models import TemporalResult, EmploymentTemporal, TemporalInterval, RoleRelevance
from .conftest import frozen, explain


def experience_bundle():
    bundle = frozen(category='experience', status='PARTIAL')
    matching, scores, jd, cv = bundle
    jd.mentions[0].surface = jd.mentions[0].canonical_name = 'Backend'
    constraint = ExperienceConstraint(duration=NumericConstraint(comparator='GTE', value=3, unit='years'), role_mention_id='jm')
    jd.requirement_atoms[0].experience_constraint = constraint
    audit = matching.audit['atom:a']
    audit.atom = jd.requirement_atoms[0].model_copy(deep=True)
    audit.primary_candidate_mention_id = None
    cv.employments[0].role_mention_id = 'cm'
    ev = cv.employments[0].evidence
    audit.temporal = TemporalResult(reference_date=matching.reference_date, taxonomy_version='t1',
        requirement=constraint, role_weights=ScoringConfig().role_weights,
        employments=[EmploymentTemporal(employment_id='e1', role_mention_id='cm', industry_mention_id=None,
            start_date=None, end_date=None, interval=TemporalInterval(basis='MONTH', start=24000, end=24024, raw_months=24),
            employment_contribution=1, role_relevance=RoleRelevance(factor=1, authority='EXACT_ALIAS', reason='frozen'),
            industry_eligible=True, effective_contribution=1, weighted_months=24, disposition='INCLUDED', reason='frozen', evidence=ev)],
        segments=[], complete=True, known_months=24, known_days=None, relevant_months=24, relevant_days=None, warnings=[])
    matching.requirement_matches[0].experience_breakdown = ExperienceBreakdown(employment_ids=['e1'], relevant_years=2, evidence=ev)
    return bundle


def test_exact_role_experience_uses_existing_union_total():
    bundle = experience_bundle()
    assert explain(bundle).requirement_explanations[0].text == 'Ứng viên có 2.0 năm Backend. Yêu cầu JD: tối thiểu 3.0 năm.'
    assert bundle[0].audit['atom:a'].temporal.relevant_months == 24


def test_partial_role_preserves_breakdown_without_summing_and_questions():
    bundle = experience_bundle()
    role = bundle[0].audit['atom:a'].temporal.employments[0].role_relevance
    role.authority, role.factor = 'TAXONOMY', Decimal('.7')
    result = explain(bundle)
    assert result.requirement_explanations[0].text is None
    assert result.requirement_explanations[0].metadata['temporal']['relevant_months'] == '24'
    assert result.interview_questions[0].template_key == 'PARTIAL_ROLE'


def test_cross_employment_only_from_explicit_upstream_diagnostic():
    bundle = experience_bundle()
    matching, _, jd, cv = bundle
    ev = Evidence(document_id='jd', text='B2B SaaS', start=20, end=28)
    jd.mentions.append(EntityMention(id='industry', entity_type='INDUSTRY', surface='B2B SaaS', evidence=ev, normalization_method='EXACT'))
    jd.requirement_atoms[0].experience_constraint.industry_mention_id = 'industry'
    audit = matching.audit['atom:a']
    audit.atom = jd.requirement_atoms[0].model_copy(deep=True)
    audit.temporal.requirement = audit.atom.experience_constraint.model_copy(deep=True)
    cv_ev = Evidence(document_id='cv', text='SaaS', start=30, end=34)
    cv.employments.append(EmploymentFact(id='e2', employment_type='FULL_TIME', evidence=[cv_ev]))
    matching.requirement_matches[0].candidate_fact_ids.append('e2')
    matching.requirement_matches[0].evidence.append(cv_ev)
    assert explain(bundle).requirement_explanations[0].text is None
    audit.warnings.append('CROSS_EMPLOYMENT_ROLE_INDUSTRY')
    assert explain(bundle).requirement_explanations[0].text == (
        'Ứng viên có kinh nghiệm Backend và có kinh nghiệm trong ngành B2B SaaS, '
        'nhưng hai minh chứng thuộc hai vị trí làm việc khác nhau.')


def test_temporal_evidence_cannot_be_moved_to_another_employment():
    bundle = experience_bundle()
    bundle[0].audit['atom:a'].temporal.employments[0].employment_id = 'unknown'
    with pytest.raises(ValueError, match='Temporal employment'):
        explain(bundle)


def language_bundle():
    bundle = frozen(category='language', assertion='OBTAINED', origin=None)
    matching, scores, _, _ = bundle
    matching.language_conversion_version = scores.language_conversion_version = 'language-v1'
    matching.audit['atom:a'].language_comparisons = [dict(candidate_mention_id='cm', source_test='TOEIC',
        source_score=800, candidate_cefr='B2', required_test='IELTS', required_score=6,
        required_cefr='B2', conversion_version='language-v1')]
    return bundle


def test_language_conversion_frozen_wording_and_version_without_absence_guess():
    result = explain(language_bundle())
    item = result.requirement_explanations[0]
    assert item.text == ('Theo bảng quy đổi ngoại ngữ của hệ thống: TOEIC 800 → CEFR B2. '
        'Yêu cầu IELTS 6.0 tương ứng CEFR B2.')
    assert item.diagnostics == ['REQUIRED_TEST_ABSENCE_NOT_RECORDED']
    assert result.versions['language_conversion_version'] == 'language-v1'


def test_language_multiple_comparisons_use_primary_identity():
    bundle = language_bundle()
    bundle[0].audit['atom:a'].language_comparisons.insert(0, {'candidate_mention_id': 'other', 'source_test': 'TOEFL'})
    assert 'TOEIC 800' in explain(bundle).requirement_explanations[0].text


def test_language_ambiguous_legacy_metadata_does_not_choose_latest():
    bundle = language_bundle()
    detail = bundle[0].audit['atom:a'].language_comparisons[0]
    detail.pop('candidate_mention_id')
    bundle[0].audit['atom:a'].language_comparisons.append(dict(detail))
    item = explain(bundle).requirement_explanations[0]
    assert item.text is None
    assert item.diagnostics == ['PRIMARY_LANGUAGE_COMPARISON_UNRESOLVED']


def test_language_conversion_version_mismatch_rejected():
    bundle = language_bundle()
    bundle[0].audit['atom:a'].language_comparisons[0]['conversion_version'] = 'other'
    with pytest.raises(ValueError, match='conversion version'):
        explain(bundle)


def test_same_test_without_conversion_is_diagnostic_not_fake_cefr():
    bundle = language_bundle()
    bundle[0].audit['atom:a'].language_comparisons[0].pop('candidate_cefr')
    assert explain(bundle).requirement_explanations[0].diagnostics == ['LANGUAGE_CONVERSION_WORDING_METADATA_MISSING']


def test_unknown_language_retains_conversion_metadata_without_prose():
    from app.domain.matching import MatchingStatus
    bundle = language_bundle()
    bundle[0].requirement_matches[0].status = MatchingStatus.UNKNOWN
    bundle[1].requirement_scores[0].inputs['matching_status'] = 'UNKNOWN'
    item = explain(bundle).requirement_explanations[0]
    assert item.text == 'Chưa đủ căn cứ xác định mức đáp ứng Python.'
    assert item.metadata['language_comparisons'][0]['conversion_version'] == 'language-v1'

