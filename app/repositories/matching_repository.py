from app.domain.scoring import ScoreBreakdown
from app.models.application import Application
from app.models.base import utc_now
from app.models.matching_result import MatchingResult, ScoringSnapshot
from beanie import PydanticObjectId
from pymongo.errors import DuplicateKeyError

from .base import InsertRepository, object_id
from .job_repository import JobVersionRepository


class AmbiguousMatchingResultsError(RuntimeError):
    """Corrupt data has more than one active result for the same logical pair."""


class MatchingActivationError(RuntimeError):
    def __init__(self, message: str, *, staged_result_id=None):
        self.staged_result_id = staged_result_id
        super().__init__(f"{message}; staged_result_id={staged_result_id}")


class MatchingActivationConflict(MatchingActivationError):
    """Another write changed the expected active result; never choose a replacement."""


def current_results_pipeline(job_id, job_version_id) -> list[dict]:
    """Select by current pointers, never by highest score or latest timestamp."""
    return [
        {"$match": {"job_id": object_id(job_id), "deleted_at": None, "current_submission_id": {"$ne": None}}},
        {"$lookup": {"from": "application_submissions", "localField": "current_submission_id", "foreignField": "_id", "as": "submission"}},
        {"$unwind": "$submission"},
        {"$match": {"$expr": {"$eq": ["$submission.application_id", "$_id"]}}},
        {"$lookup": {
            "from": "matching_results",
            "let": {"application": "$_id", "submission": "$current_submission_id", "extraction": "$submission.cv_extraction_id"},
            "pipeline": [{"$match": {
                "job_version_id": object_id(job_version_id),
                "is_active": True,
                # Do not hide corrupt duplicates behind config/matcher/reference filters.
                "$expr": {"$eq": ["$submission_id", "$$submission"]},
            }}], "as": "results",
        }},
        {"$unwind": "$results"},
        {"$project": {"_id": 0, "result": "$results", "application_id": "$_id",
                      "extraction_id": "$submission.cv_extraction_id"}},
    ]


def ensure_unambiguous(results: list[MatchingResult]) -> list[MatchingResult]:
    seen = set()
    for result in results:
        if not result.is_active:
            continue
        pair = (result.submission_id, result.job_version_id)
        if pair in seen:
            raise AmbiguousMatchingResultsError("Multiple active results for submission_id + job_version_id")
        seen.add(pair)
    return results


class MatchingResultRepository(InsertRepository[MatchingResult]):
    def __init__(self):
        super().__init__(MatchingResult)

    async def save_matching_result(self, result: MatchingResult, *, session=None) -> MatchingResult:
        """Insert first result/history. A rematch must call activate_new_matching_result."""
        if result.is_active:
            if session is not None:
                raise ValueError("Use activation methods without an external transaction")
            return await self.activate_new_matching_result(result, expected_active_id=None)
        return await self.insert(result, session=session)

    async def get_active_matching_result(self, submission_id, job_version_id, *, session=None) -> MatchingResult | None:
        rows = await self.model.find({"submission_id": object_id(submission_id),
            "job_version_id": object_id(job_version_id), "is_active": True}, session=session).limit(2).to_list()
        ensure_unambiguous(rows)
        return rows[0] if rows else None

    async def list_matching_history(self, submission_id, job_version_id, *, offset=0, limit=50) -> list[MatchingResult]:
        """Return both active and inactive records without overwriting or selecting a winner."""
        return await self._list({"submission_id": object_id(submission_id), "job_version_id": object_id(job_version_id)},
                                offset=offset, limit=limit)

    async def activate_new_matching_result(self, result: MatchingResult, *, expected_active_id) -> MatchingResult:
        """Standalone-safe, fail-explicit activation; not a multi-document transaction.

        Stage inactive, retire exactly the expected old result, then promote the
        new one under the partial unique index. An interruption can leave zero
        active results, never silently return another run. Errors include the
        staged ID for inspection and explicit resume_staged_activation.
        """
        validated = MatchingResult.model_validate(result.model_dump(by_alias=True))
        if validated.id is not None or not validated.is_active:
            raise ValueError("Supply a new unsaved result with is_active=True")
        current = await self.get_active_matching_result(validated.submission_id, validated.job_version_id)
        expected = object_id(expected_active_id) if expected_active_id is not None else None
        if (current.id if current else None) != expected:
            raise MatchingActivationConflict("Active result differs from expected_active_id")
        validated.is_active = False
        validated.id = PydanticObjectId()
        try:
            staged = await super().insert(validated)
        except Exception as exc:
            raise MatchingActivationError("Staging failed or its acknowledgement is uncertain; old active result was not retired",
                                           staged_result_id=validated.id) from exc
        return await self.resume_staged_activation(staged.id, expected_active_id=expected)

    async def resume_staged_activation(self, staged_result_id, *, expected_active_id) -> MatchingResult:
        """Explicit recovery of a known stored ID; never find a 'latest' candidate."""
        staged = await self._get({"_id": object_id(staged_result_id)})
        if staged is None:
            raise ValueError("Staged matching result does not exist")
        current = await self.get_active_matching_result(staged.submission_id, staged.job_version_id)
        if current is not None and current.id == staged.id:
            return current  # Exact-ID retry after an uncertain acknowledgement.
        expected = object_id(expected_active_id) if expected_active_id is not None else None
        if (current.id if current else None) != expected:
            raise MatchingActivationConflict("Active result differs from expected_active_id", staged_result_id=staged.id)
        collection = self.model.get_motor_collection()
        try:
            if current is not None:
                retired = await collection.update_one(
                    {"_id": current.id, "is_active": True, "updated_at": current.updated_at,
                     "scoring_history": {"$size": len(current.scoring_history)}},
                    {"$set": {"is_active": False, "updated_at": utc_now()}},
                )
                if retired.modified_count != 1:
                    raise MatchingActivationConflict("Expected active result changed during activation", staged_result_id=staged.id)
            promoted = await collection.update_one(
                {"_id": staged.id, "is_active": False},
                {"$set": {"is_active": True, "updated_at": utc_now()}},
            )
            if promoted.modified_count != 1:
                raise MatchingActivationConflict("Staged result changed during activation", staged_result_id=staged.id)
        except MatchingActivationError:
            raise
        except DuplicateKeyError as exc:
            raise MatchingActivationConflict("Another result became active", staged_result_id=staged.id) from exc
        except Exception as exc:
            raise MatchingActivationError("Activation interrupted; inspect the exact staged ID before retrying", staged_result_id=staged.id) from exc
        activated = await self.get_active_matching_result(staged.submission_id, staged.job_version_id)
        if activated is None or activated.id != staged.id:
            raise MatchingActivationConflict("Result changed after activation", staged_result_id=staged.id)
        return activated

    async def get_active_matching_results_for_job(self, job_id, company_id) -> list[MatchingResult]:
        version = await JobVersionRepository().get_active_job_version(job_id, company_id)
        if version is None:
            return []
        rows = await Application.get_motor_collection().aggregate(
            current_results_pipeline(job_id, version.id)
        ).to_list(length=None)
        results = ensure_unambiguous([MatchingResult.model_validate(row["result"]) for row in rows])
        for row, result in zip(rows, results):
            if result.application_id != row["application_id"] or result.cv_extraction_id != row["extraction_id"]:
                raise ValueError("Active matching result has inconsistent application/extraction references")
        return results

    async def record_scores(self, result_id, expected_config_version: int, scores: ScoreBreakdown,
                            new_config_version: int, *, strengths: list[str], gaps: list[str], session=None,
                            scoring_snapshot=None, explanation_snapshot=None) -> bool:
        """Persist externally calculated scores; atomically retain the old state.

        Internal service operation. Does not compute scores, matching, or rank.
        A caller must retry/reload if this compare-and-set returns False.
        """
        result = await self._get({"_id": object_id(result_id), "is_active": True,
                                  "active_scoring_config_version": expected_config_version}, session=session)
        if result is None:
            return False
        if result.scoring_snapshot is not None and (scoring_snapshot is None or explanation_snapshot is None):
            raise ValueError('Exact result requires new exact scoring and explanation snapshots')
        current = await self.get_active_matching_result(result.submission_id, result.job_version_id, session=session)
        if current is None or current.id != result.id:
            return False
        previous = ScoreBreakdown(
            requirement_scores=result.requirement_scores, category_scores=result.category_scores,
            required_score=result.required_score, preferred_score=result.preferred_score, final_score=result.final_score,
        )
        snapshot = ScoringSnapshot(scoring_config_version=result.active_scoring_config_version,
                                   scores=previous, rank=result.rank, strengths=result.strengths, gaps=result.gaps,
                                   scoring_snapshot=result.scoring_snapshot, explanation_snapshot=result.explanation_snapshot,
                                   scorer_version=(result.scoring_snapshot or {}).get('scorer_version'))
        # Validate the complete replacement values without replacing the document.
        updated = MatchingResult.model_validate(result.model_dump(by_alias=True) | scores.model_dump() | {
            "active_scoring_config_version": new_config_version, "strengths": strengths, "gaps": gaps, "rank": None,
            "scoring_snapshot": scoring_snapshot, "explanation_snapshot": explanation_snapshot,
        })
        values = {key: getattr(updated, key) for key in ("required_score", "preferred_score", "final_score",
                  "active_scoring_config_version", "strengths", "gaps", "rank", "scoring_snapshot", "explanation_snapshot")}
        values.update({"requirement_scores": [item.model_dump() for item in updated.requirement_scores],
                       "category_scores": [item.model_dump() for item in updated.category_scores], "updated_at": utc_now()})
        response = await MatchingResult.get_motor_collection().update_one(
            {"_id": result.id, "is_active": True, "active_scoring_config_version": expected_config_version,
             "updated_at": result.updated_at, "scoring_history": {"$size": len(result.scoring_history)}},
            {"$set": values, "$push": {"scoring_history": snapshot.model_dump()}}, session=session,
        )
        return response.modified_count == 1
