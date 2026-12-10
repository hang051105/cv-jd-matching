from decimal import Decimal
from typing import Annotated

from pydantic import Field
from app.domain.common import DomainModel, Identifier, UnitInterval
from app.services.scoring.models import ScoringDraft


class RankingEntry(DomainModel):
    """Caller supplies current submissions only, for one JobVersion."""
    matching_result_id: Identifier
    application_id: Identifier
    submission_id: Identifier
    candidate_id: Identifier
    job_version_id: Identifier
    scores: ScoringDraft
    overall_confidence: UnitInterval | None = None  # never a ranking input key


class RankedEntry(DomainModel):
    matching_result_id: Identifier
    application_id: Identifier
    submission_id: Identifier
    candidate_id: Identifier
    job_version_id: Identifier
    active_scoring_config_version: Identifier
    rank: Annotated[int, Field(ge=1)]
    final_score: Annotated[Decimal, Field(ge=0, le=100)]
