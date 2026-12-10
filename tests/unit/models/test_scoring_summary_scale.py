"""Persistence contract only; no database connection or migration."""
import pytest
from beanie import PydanticObjectId
from pydantic import ValidationError

from app.domain.scoring import ScoreBreakdown
from app.models.matching_result import MatchingResult, ScoringSnapshot

pytestmark = pytest.mark.usefixtures('offline_documents')


def payload(value):
    oid = PydanticObjectId('0123456789abcdef01234567')
    return dict(application_id=oid, submission_id=oid, job_version_id=oid, cv_extraction_id=oid,
        required_score=value, preferred_score=value, final_score=65, taxonomy_version='t1',
        language_conversion_version='l1', jd_extractor_version='jd1', cv_extractor_version='cv1',
        matcher_version='m1', active_scoring_config_version=1, jd_text_hash='jd', cv_text_hash='cv')


@pytest.mark.parametrize('value', [None, 0, 75, 100])
def test_document_and_history_accept_percentage_or_na(value):
    result = MatchingResult(**payload(value))
    assert MatchingResult.model_validate_json(result.model_dump_json()) == result
    snapshot = ScoringSnapshot(scoring_config_version=1,
        scores=ScoreBreakdown(required_score=value, preferred_score=value, final_score=65))
    assert ScoringSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot


@pytest.mark.parametrize('value', [-1, 101])
def test_document_rejects_out_of_range_summary(value):
    with pytest.raises(ValidationError):
        MatchingResult(**payload(value))
