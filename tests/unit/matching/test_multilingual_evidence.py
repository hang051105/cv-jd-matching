from datetime import date
from decimal import Decimal
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from app.services.processing.engine_pipeline import resolve_runtime_scores
from .conftest import mention, jd_of, cv_of


class Numeric:
    min_similarity = .35
    match_min_similarity = .65
    model_name = 'fixture'
    def compare(self, left, right):
        return .8


def test_automatic_cross_language_evidence_keeps_assertion_and_identity(taxonomy):
    target = mention('Communication',kind='SOFT_SKILL')
    candidate = mention('giao tiếp với khách hàng', method='UNRESOLVED', assertion='STATED')
    candidate.concept_id = None
    candidate.evidence.section = 'SKILLS'
    cv = cv_of(candidate)
    jd = jd_of(target,category='soft_skill')
    result = MatchingEngine(taxonomy, semantic=Numeric()).match(jd, cv, reference_date=date(2026,10,14))
    match = result.requirement_matches[0]
    assert match.normalization_method == 'SEMANTIC' and match.status == 'PARTIAL'
    assert candidate.concept_id is None and candidate.assertion == 'STATED'
    scores = resolve_runtime_scores(ScoringEngine().score(result, ScoringConfig(), config_version='1', jd_metadata=jd))
    assert Decimal(0) < scores.requirement_scores[0].score < Decimal('.25')
    assert scores.requirement_scores[0].inputs['semantic_policy'] == 'THRESHOLDED_COSINE_EVIDENCE_V3'


def test_negation_and_contacts_cannot_be_promoted_by_similarity(taxonomy):
    for assertion, section in [('NEGATED','SKILLS'),('STATED','CONTACT')]:
        candidate = mention('unseen', method='UNRESOLVED', assertion=assertion)
        candidate.concept_id = None
        candidate.evidence.section = section
        result = MatchingEngine(taxonomy, semantic=Numeric()).match(jd_of(mention('Python')), cv_of(candidate), reference_date=date(2026,10,14))
        assert result.requirement_matches[0].status == 'MISSING'


def test_numeric_provider_is_not_installed_as_categorical_role_provider(taxonomy):
    assert MatchingEngine(taxonomy, semantic=Numeric()).temporal.roles.semantic is None


def test_vietnamese_unknown_item_in_generic_cv_skills_can_match_english_soft_skill(taxonomy):
    candidate = mention('giao tiếp', kind='TECHNICAL_SKILL', method='UNRESOLVED', assertion='STATED')
    candidate.concept_id = None
    candidate.evidence.section = 'SKILLS'
    result = MatchingEngine(taxonomy, semantic=Numeric()).match(
        jd_of(mention('Communication', kind='SOFT_SKILL'),category='soft_skill'),
        cv_of(candidate),reference_date=date(2026,10,14))
    assert result.requirement_matches[0].normalization_method == 'SEMANTIC'
    assert candidate.entity_type == 'TECHNICAL_SKILL'  # original heuristic is preserved


def test_unavailable_general_semantic_is_not_fabricated_missing_evidence(taxonomy):
    class Missing(Numeric):
        def compare(self, left, right):
            return None
    candidate = mention('chưa chuẩn hóa', method='UNRESOLVED', assertion='STATED')
    candidate.concept_id = None
    candidate.evidence.section = 'SKILLS'
    jd = jd_of(mention('Communication',kind='SOFT_SKILL'),category='soft_skill')
    matched = MatchingEngine(taxonomy, semantic=Missing()).match(jd,cv_of(candidate),reference_date=date(2026,10,14))
    assert matched.requirement_matches[0].status == 'UNKNOWN'
    assert 'SEMANTIC_UNAVAILABLE' in next(iter(matched.audit.values())).warnings
    scores = resolve_runtime_scores(ScoringEngine().score(matched,ScoringConfig(),config_version='1',jd_metadata=jd))
    assert scores.final_score is None


def test_generic_programming_evidence_does_not_prove_python(taxonomy):
    candidate=mention('lập trình xử lý dữ liệu',method='UNRESOLVED',assertion='STATED')
    candidate.concept_id=None;candidate.evidence.section='SKILLS'
    matched=MatchingEngine(taxonomy,semantic=Numeric()).match(jd_of(mention('Python')),cv_of(candidate),reference_date=date(2026,10,14))
    assert matched.requirement_matches[0].status=='MISSING'


def test_typed_skills_item_does_not_cross_into_soft_skill(taxonomy):
    # 18/11/2026 JD042: 'Vue'/'events' under a 'Framework' sub-heading scored
    # 0.84/0.71 against 'Năng động'. A taxonomy surface or a typed sub-heading
    # fixes the type; only an untyped Skills item may cross skill types.
    for reason in ('CV_TAXONOMY', 'CV_TYPED_SECTION'):
        candidate = mention('events', kind='TECHNICAL_SKILL', method='UNRESOLVED', assertion='STATED')
        candidate.concept_id = None
        candidate.evidence.section = 'SKILLS'
        candidate.detection_reasons = [reason]
        result = MatchingEngine(taxonomy, semantic=Numeric()).match(
            jd_of(mention('Communication', kind='SOFT_SKILL'), category='soft_skill'),
            cv_of(candidate), reference_date=date(2026,10,14))
        assert result.requirement_matches[0].status == 'MISSING'


def test_source_structure_item_does_not_cross_into_soft_skill(taxonomy):
    # 20/11/2026 JD042 (v18): 'events' inside 'Vue 3 (component, props, events)'
    # now comes from list structure; it is typed by its list, not untyped.
    candidate = mention('events', kind='TECHNICAL_SKILL', method='UNRESOLVED', assertion='STATED')
    candidate.concept_id = None
    candidate.evidence.section = 'SKILLS'
    candidate.detection_reasons = ['CV_SOURCE_STRUCTURE']
    result = MatchingEngine(taxonomy, semantic=Numeric()).match(
        jd_of(mention('Communication', kind='SOFT_SKILL'), category='soft_skill'),
        cv_of(candidate), reference_date=date(2026,10,14))
    assert result.requirement_matches[0].status == 'MISSING'
