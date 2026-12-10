import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from beanie import PydanticObjectId
from pydantic import ValidationError

from app.models.scoring_config import ScoringConfig
from app.repositories.base import InsertRepository, object_id, page_options
from app.repositories.matching_repository import AmbiguousMatchingResultsError, current_results_pipeline, ensure_unambiguous


def test_ids_cannot_be_query_operators():
    oid = PydanticObjectId()
    assert object_id(str(oid)) == oid
    with pytest.raises((ValueError, TypeError)):
        object_id({"$ne": None})


@pytest.mark.parametrize("offset,limit", [(-1, 10), (0, 0), (True, 10), (0, 1.5)])
def test_pagination_rejects_invalid_arguments(offset, limit):
    with pytest.raises(ValueError):
        page_options(offset, limit)


def test_active_query_links_current_submission_and_all_matching_context():
    job, version = PydanticObjectId(), PydanticObjectId()
    pipeline = current_results_pipeline(str(job), str(version))
    assert pipeline[0]["$match"] == {"job_id": job, "deleted_at": None, "current_submission_id": {"$ne": None}}
    lookup = pipeline[4]["$lookup"]
    assert lookup["let"]["submission"] == "$current_submission_id"
    query = lookup["pipeline"][0]["$match"]
    assert query["job_version_id"] == version
    assert query["is_active"] is True
    assert "active_scoring_config_version" not in query
    assert "matcher_version" not in query
    assert query["$expr"] == {"$eq": ["$submission_id", "$$submission"]}
    # There is deliberately no highest-score/latest-result selection or ranking.
    assert all("$sort" not in stage for stage in pipeline)


def test_history_allowed_but_multiple_active_runs_are_corruption():
    result = SimpleNamespace(submission_id=PydanticObjectId(), job_version_id=PydanticObjectId(), is_active=True)
    history = SimpleNamespace(submission_id=result.submission_id, job_version_id=result.job_version_id, is_active=False)
    assert ensure_unambiguous([result]) == [result]
    assert ensure_unambiguous([result, history, history]) == [result, history, history]
    with pytest.raises(AmbiguousMatchingResultsError):
        ensure_unambiguous([result, result])


def test_insert_revalidates_mutated_config_before_any_write(offline_documents, monkeypatch):
    oid = PydanticObjectId()
    config = ScoringConfig(job_id=oid, version=1, created_by=oid)
    config.category_weights.technical = .99
    write = AsyncMock()
    monkeypatch.setattr(ScoringConfig, "insert", write)
    with pytest.raises(ValidationError):
        asyncio.run(InsertRepository(ScoringConfig).insert(config))
    write.assert_not_awaited()


def test_history_repository_has_no_generic_overwrite_or_hard_delete():
    from app.repositories.application_repository import SubmissionRepository
    from app.repositories.cv_extraction_repository import CVExtractionRepository
    from app.repositories.job_repository import JobVersionRepository
    for repository in [SubmissionRepository(), CVExtractionRepository(), JobVersionRepository()]:
        for forbidden in ("save", "replace", "delete", "delete_all", "update"):
            assert not hasattr(repository, forbidden)
