import pytest
from pydantic import ValidationError

from app.domain.scoring import CategoryWeights, ScoringConfig, ScoreBreakdown


def test_defaults_and_approved_concept_caps():
    assert ScoringConfig().model_dump() == {
        "category_weights": {"technical": .35, "experience": .30, "education": .15,
                             "soft_skill": .10, "language": .05, "certification": .05},
        "importance_weights": {"high": 3., "normal": 2., "low": 1.},
        "evidence_weights": {"used": 1., "stated_technical": .85, "stated_soft_skill": 1.,
                             "learning": .40, "aspirational": .40},
        "concept_weights": {"exact": 1., "alias": 1., "group_specific": .75,
                            "direct_related_specific": .50, "same_group_specific": .25,
                            "semantic_specific_max": .25, "group_equivalent": 1., "semantic_equivalent": .85},
        # ROLE_CREDIT_TIERS_V1 (user decision 20/11/2026).
        "role_weights": {"exact": 1., "narrower": .70, "related": .50, "broader": .40, "same_group": .25,
                         "semantic": .25, "allowed_related": .85, "allowed_semantic": .50},
        "certification_weights": {"exact_obtained": 1., "related_obtained": .80,
                                  "exact_preparing": .60, "related_preparing": .25},
        "education_weights": {"degree": .40, "major": .60, "studying_unknown_year": .40},
        "special_rules": {"strict_gt_boundary_score": .95, "experience_role_duration_weight": .8, "experience_industry_weight": .2},
    }


def test_category_weights_sum_and_custom_zero_categories():
    assert sum(CategoryWeights().model_dump().values()) == pytest.approx(1)
    weights = CategoryWeights(technical=1, experience=0, education=0,
                              soft_skill=0, language=0, certification=0)
    assert weights.technical == 1


@pytest.mark.parametrize("payload", [
    {"category_weights": {"technical": .4}},
    {"category_weights": {"technical": -.1, "experience": .75}},
    {"category_weights": {key: 0 for key in ["technical", "experience", "education", "soft_skill", "language", "certification"]}},
    {"category_weights": {"technical": float("nan")}},
    {"category_weights": {"technical": float("inf")}},
    {"category_weights": {"unknown": .1}},
    {"importance_weights": {"high": -1}},
    {"evidence_weights": {"used": 1.1}},
    {"concept_weights": {"semantic_specific_max": -.1}},
    {"role_weights": {"related": float("inf")}},
    {"certification_weights": {"exact_preparing": -1}},
    {"education_weights": {"degree": .8}},
    {"special_rules": {"strict_gt_boundary_score": 1.1}},
])
def test_invalid_weights_rejected(payload):
    with pytest.raises(ValidationError):
        ScoringConfig.model_validate(payload)


def test_defaults_are_not_shared_and_round_trip():
    first, second = ScoringConfig(), ScoringConfig()
    first.evidence_weights.learning = .2
    assert second.evidence_weights.learning == .4
    assert ScoringConfig.model_validate_json(first.model_dump_json()) == first


@pytest.mark.parametrize("score", [-.1, 100.1, float("nan"), float("inf")])
def test_final_score_range(score):
    with pytest.raises(ValidationError):
        ScoreBreakdown(required_score=0, preferred_score=0, final_score=score)
