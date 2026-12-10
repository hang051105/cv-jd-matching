from datetime import date
from types import SimpleNamespace
import pytest
from app.services.jobs.custom_review import stamp_custom, confirmed
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from app.services.processing.engine_pipeline import resolve_runtime_scores
from .conftest import mention, jd_of, cv_of, Semantic


def custom_jd():
    target = mention('Event Streaming', kind='CAPABILITY', method='UNRESOLVED')
    target.concept_id = None
    jd = jd_of(target, qualifier='GENERIC_CAPABILITY')
    return jd


def score(taxonomy, jd, cv, semantic=None):
    matching = MatchingEngine(taxonomy, semantic=semantic).match(jd, cv, reference_date=date(2026, 10, 3))
    result = ScoringEngine().score(matching, ScoringConfig(), config_version='1', jd_metadata=jd)
    return matching, resolve_runtime_scores(result)


def test_unreviewed_custom_stays_null(taxonomy):
    _, result = score(taxonomy, custom_jd(), cv_of())
    assert result.requirement_scores[0].score is None


@pytest.mark.parametrize('evidence,expected', [
    ('Reviewed AI outputs for quality', '1.0'),
    ('Đã rà soát đầu ra của AI', '1.0'),
    ('Reviewed source code for the team', '0'),
    ('Used AI to review source code', '0'),
    ('Reviewed financial reports', '0'),
])
def test_output_review_requires_the_explicit_action_object(taxonomy,evidence,expected):
    from decimal import Decimal
    jd=custom_jd();target=jd.mentions[0]
    target.surface='review'
    target.detection_metadata={'source_owned_action':'OUTPUT_REVIEW_V1','source_action_object':'chất lượng đầu ra của AI'}
    atom=jd.requirement_atoms[0];atom.resolution_status='RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd,SimpleNamespace(id='reviewer'))
    candidate=mention(evidence,kind='CAPABILITY',assertion='USED',method='UNRESOLVED')
    candidate.concept_id=None;candidate.evidence.section='PROJECTS'
    _,result=score(taxonomy,jd,cv_of(candidate))
    assert result.requirement_scores[0].score==Decimal(expected)


@pytest.mark.parametrize('assertion,expected', [('STATED', '0.85'), ('USED', '1.0'), ('LEARNING', '0.4'), ('ASPIRATIONAL', '0.4')])
def test_custom_exact_reuses_evidence_factors(taxonomy, assertion, expected):
    from decimal import Decimal
    jd = custom_jd()
    jd.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    m = mention('event streaming', kind='CAPABILITY', assertion=assertion, method='UNRESOLVED')
    m.concept_id = None
    m.evidence.section = 'PROJECTS' if assertion == 'USED' else 'SKILLS'
    matching, result = score(taxonomy, jd, cv_of(m))
    assert result.requirement_scores[0].score == Decimal(expected)
    assert matching.requirement_matches[0].normalization_method == 'EXACT'
    assert jd.mentions[0].concept_id is None


@pytest.mark.parametrize('noise', ['NEGATED', 'CONTACT', 'unowned_used'])
def test_custom_does_not_bypass_invalid_evidence(taxonomy, noise):
    jd = custom_jd(); jd.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    m = mention('Event Streaming', kind='CAPABILITY', assertion='NEGATED' if noise == 'NEGATED' else 'USED' if noise == 'unowned_used' else 'STATED', method='UNRESOLVED')
    m.concept_id = None; m.evidence.section = 'CONTACT' if noise == 'CONTACT' else 'SKILLS'
    _, result = score(taxonomy, jd, cv_of(m, link_used=False))
    assert result.requirement_scores[0].score == 0


def test_custom_semantic_reuses_provider_and_unrelated_zero(taxonomy):
    jd = custom_jd(); jd.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    m = mention('Xây dựng nền tảng xử lý luồng sự kiện', kind='CAPABILITY', assertion='STATED', method='UNRESOLVED')
    m.concept_id = None; m.evidence.section = 'SKILLS'
    provider = Semantic('RELATED')
    matching, matched = score(taxonomy, jd, cv_of(m), provider)
    assert provider.calls and matching.requirement_matches[0].normalization_method == 'SEMANTIC'
    from decimal import Decimal
    assert matched.requirement_scores[0].score == Decimal('0.25') * Decimal('0.85')
    _, unmatched = score(taxonomy, jd, cv_of(m), Semantic('UNRELATED'))
    assert unmatched.requirement_scores[0].score == 0


def test_confirmation_invalidated_by_relation_change():
    jd = custom_jd(); atom = jd.requirement_atoms[0]; atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    assert confirmed(jd, atom)
    from app.domain.requirement import Requiredness
    changed = jd.model_copy(deep=True); changed.requirement_clauses[0].requiredness = Requiredness.PREFERRED
    stamp_custom(changed, SimpleNamespace(id='other'), jd)
    assert changed.requirement_atoms[0].resolution_status == 'UNRESOLVED'


def test_publish_requires_explicit_custom_review():
    from app.services.jobs.review_validation import validate_interpretation
    from app.core.exceptions import WorkflowError
    jd = custom_jd()
    with pytest.raises(WorkflowError):
        validate_interpretation(jd, 'jd', 'Event Streaming', ready=True)
    jd.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    validate_interpretation(jd, 'jd', 'Event Streaming', ready=True)


def test_category_change_invalidates_confirmation():
    from app.domain.common import Category
    jd = custom_jd(); atom = jd.requirement_atoms[0]
    atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    changed = jd.model_copy(deep=True)
    changed.requirement_atoms[0].category = Category.SOFT_SKILL
    stamp_custom(changed, SimpleNamespace(id='recruiter'), jd)
    assert not confirmed(changed, changed.requirement_atoms[0])
    assert changed.requirement_atoms[0].resolution_status == 'UNRESOLVED'


def test_custom_cannot_be_confirmed_as_experience():
    from app.domain.common import Category
    from app.core.exceptions import WorkflowError
    jd = custom_jd(); atom = jd.requirement_atoms[0]
    atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'; atom.category = Category.EXPERIENCE
    with pytest.raises(WorkflowError, match='category'):
        stamp_custom(jd, SimpleNamespace(id='recruiter'))


def test_custom_objective_uses_aspirational_factor(taxonomy):
    from decimal import Decimal
    jd = custom_jd(); jd.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    m = mention('event streaming', kind='CAPABILITY', assertion='ASPIRATIONAL', method='UNRESOLVED')
    m.concept_id = None; m.evidence.section = 'CAREER_OBJECTIVE'
    _, result = score(taxonomy, jd, cv_of(m))
    assert result.requirement_scores[0].score == Decimal('.4')


@pytest.mark.parametrize('category,kind,constraint',[('experience','ROLE','experience'),('certification','CERTIFICATION','numeric')])
def test_selected_published_concept_can_keep_its_numeric_constraint(category,kind,constraint):
    from app.domain.requirement import NumericConstraint,ExperienceConstraint
    target=mention('approved',kind=kind)
    jd=jd_of(target,category=category)
    atom=jd.requirement_atoms[0];atom.selected_concept_id=target.concept_id;atom.resolution_status='RESOLVED'
    if constraint=='experience':atom.experience_constraint=ExperienceConstraint(duration=NumericConstraint(comparator='GTE',value=1,unit='years'),role_mention_id=target.id)
    else:atom.numeric_constraint=NumericConstraint(comparator='GTE',value=650,unit='score')
    stamp_custom(jd,SimpleNamespace(id='reviewer'))
    assert confirmed(jd,atom)
    assert atom.experience_constraint or atom.numeric_constraint
