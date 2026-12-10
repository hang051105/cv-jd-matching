import pytest
from pydantic import ValidationError

from app.domain.matching import MatchingResult, MatchingStatus, MatchingVersions, RequirementMatch
from app.domain.scoring import ScoreBreakdown


def make_result(evidence):
    return MatchingResult(
        application_id="app", submission_id="submission-v1", job_version_id="jd-2", cv_extraction_id="cv-v1",
        requirement_matches=[RequirementMatch(requirement_id="python", status="PARTIAL", confidence=.3, evidence=[evidence])],
        scores=ScoreBreakdown(required_score=.8, preferred_score=.6, final_score=75),
        overall_confidence=.4,
        versions=MatchingVersions(taxonomy_version="2", language_conversion_version="v1", jd_extractor_version="2",
                                  cv_extractor_version="2", matcher_version="2", active_scoring_config_version="1",
                                  jd_text_hash="jd-hash", cv_text_hash="cv-hash"),
    )


def test_internal_status_vocabulary():
    assert {status.value for status in MatchingStatus} == {"SATISFIED", "PARTIAL", "MISSING", "UNKNOWN"}
    with pytest.raises(ValidationError):
        RequirementMatch(requirement_id="r", status="CONTRADICTED")


def test_result_serialization_and_versions(evidence):
    result = make_result(evidence)
    assert MatchingResult.model_validate_json(result.model_dump_json()) == result
    assert result.versions.taxonomy_version == "2"
    assert result.rank is None


def test_confidence_is_only_data_and_does_not_recalculate_score(evidence):
    result = make_result(evidence)
    changed = MatchingResult.model_validate(result.model_dump() | {"overall_confidence": .99})
    assert changed.scores == result.scores
    assert changed.rank == result.rank
    assert "confidence" not in ScoreBreakdown.model_fields


@pytest.mark.parametrize("changes", [{"rank": 0}, {"overall_confidence": 1.1}, {"label": "FIT"}])
def test_invalid_result_fields(evidence, changes):
    with pytest.raises(ValidationError):
        MatchingResult.model_validate(make_result(evidence).model_dump() | changes)
