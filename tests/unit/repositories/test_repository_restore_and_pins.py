import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from beanie import PydanticObjectId
from pymongo import ReturnDocument

from app.models.application import Application
from app.models.candidate import Candidate
from app.models.job import JobVersion
from app.models.matching_result import MatchingResult
from app.models.taxonomy import TaxonomyVersion, TaxonomyVersionStatus
from app.repositories.application_repository import ApplicationRepository
from app.repositories.candidate_repository import CandidateRepository
from app.repositories.job_repository import JobRepository, JobVersionRepository
from app.repositories.matching_repository import AmbiguousMatchingResultsError, MatchingResultRepository
from app.repositories.taxonomy_repository import TaxonomyNotPublishedError


def test_get_active_rejects_corruption_across_matcher_and_config_versions(monkeypatch):
    submission, version = PydanticObjectId(), PydanticObjectId()
    common = dict(submission_id=submission, job_version_id=version, is_active=True)
    rows = [SimpleNamespace(**common, matcher_version="m1", active_scoring_config_version=1),
            SimpleNamespace(**common, matcher_version="m2", active_scoring_config_version=2)]
    cursor = Mock()
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=rows)
    find = Mock(return_value=cursor)
    monkeypatch.setattr(MatchingResult, "find", find)
    with pytest.raises(AmbiguousMatchingResultsError):
        asyncio.run(MatchingResultRepository().get_active_matching_result(submission, version))
    find.assert_called_once_with({"submission_id": submission, "job_version_id": version, "is_active": True}, session=None)
    cursor.limit.assert_called_once_with(2)


@pytest.mark.parametrize("status", [None, TaxonomyVersionStatus.DRAFT, TaxonomyVersionStatus.VALIDATED, TaxonomyVersionStatus.DEPRECATED])
def test_job_version_cannot_pin_unpublished_taxonomy(offline_documents, monkeypatch, status):
    taxonomy = None if status is None else TaxonomyVersion(version="t1", fingerprint="hash", concept_count=0, status=status)
    monkeypatch.setattr(TaxonomyVersion, "find_one", AsyncMock(return_value=taxonomy))
    write = AsyncMock()
    monkeypatch.setattr(JobVersion, "insert", write)
    version = JobVersion(job_id=PydanticObjectId(), version_number=1, source_type="TEXT", raw_jd_text="Python",
                         taxonomy_version="t1", extractor_version="jd1")
    with pytest.raises(TaxonomyNotPublishedError):
        asyncio.run(JobVersionRepository().insert(version))
    write.assert_not_awaited()


def test_candidate_restore_only_clears_deletion_and_preserves_identity(offline_documents, monkeypatch):
    oid = PydanticObjectId()
    restored = Candidate(id=oid, full_name="Original", email="A.B+CV@example.test", phone="old", address="old")
    collection = Mock()
    collection.find_one_and_update = AsyncMock(return_value=restored.model_dump(by_alias=True))
    monkeypatch.setattr(Candidate, "get_motor_collection", classmethod(lambda cls: collection))
    result = asyncio.run(CandidateRepository().restore_for_reapply(" A.B+CV@EXAMPLE.TEST "))
    assert result.id == oid and result.phone == "old"
    args, kwargs = collection.find_one_and_update.call_args
    assert args[0] == {"normalized_email": "a.b+cv@example.test", "deleted_at": {"$ne": None}}
    assert set(args[1]) == {"$set"}
    assert set(args[1]["$set"]) == {"deleted_at", "updated_at"}
    assert args[1]["$set"]["deleted_at"] is None
    assert kwargs["return_document"] == ReturnDocument.AFTER
    collection.insert_one.assert_not_called()


def test_application_restore_preserves_pointer_and_checks_company(offline_documents, monkeypatch):
    company, job, candidate, submission = [PydanticObjectId() for _ in range(4)]
    restored = Application(id=PydanticObjectId(), job_id=job, candidate_id=candidate, current_submission_id=submission)
    check_job = AsyncMock(return_value=SimpleNamespace(id=job))
    monkeypatch.setattr(JobRepository, "get_job_by_id", check_job)
    collection = Mock()
    collection.find_one_and_update = AsyncMock(return_value=restored.model_dump(by_alias=True))
    monkeypatch.setattr(Application, "get_motor_collection", classmethod(lambda cls: collection))
    result = asyncio.run(ApplicationRepository().restore_for_reapply(job, candidate, company))
    assert result.id == restored.id and result.current_submission_id == submission
    check_job.assert_awaited_once_with(job, company, session=None)
    args, _ = collection.find_one_and_update.call_args
    assert args[0] == {"job_id": job, "candidate_id": candidate, "deleted_at": {"$ne": None}}
    assert set(args[1]["$set"]) == {"deleted_at", "updated_at"}
    collection.insert_one.assert_not_called()


def test_missing_or_deleted_job_blocks_application_restore(monkeypatch):
    monkeypatch.setattr(JobRepository, "get_job_by_id", AsyncMock(return_value=None))
    get_collection = Mock(side_effect=AssertionError("No application write permitted"))
    monkeypatch.setattr(Application, "get_motor_collection", get_collection)
    assert asyncio.run(ApplicationRepository().restore_for_reapply(PydanticObjectId(), PydanticObjectId(), PydanticObjectId())) is None
    get_collection.assert_not_called()
