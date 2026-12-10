from decimal import Decimal
from typing import Any
from pydantic import Field
from app.domain.common import DomainModel, Identifier, UnitInterval
from app.domain.evidence import Evidence


class EvidenceReference(DomainModel):
    evidence_id: Identifier
    evidence: Evidence


class RequirementExplanation(DomainModel):
    requirement_id: Identifier
    path: str
    text: str | None = None
    template_key: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    candidate_fact_ids: list[str] = Field(default_factory=list)
    confidence: UnitInterval | None = None
    diagnostics: list[str] = Field(default_factory=list)  # internal, not UI labels
    metadata: dict[str, Any] = Field(default_factory=dict)


class SupportItem(DomainModel):
    requirement_id: Identifier
    path: str
    text: str
    template_key: str
    evidence_ids: list[str]
    requirement_score: Decimal | None = None


class SummaryCandidate(DomainModel):
    requirement_id: Identifier
    path: str
    score: Decimal | None
    requiredness: str | None
    evidence_ids: list[str]
    reason_metadata: dict[str, Any]


class ExplanationResult(DomainModel):
    requirement_explanations: list[RequirementExplanation]
    evidence: list[EvidenceReference]
    strengths: list[SupportItem] = Field(default_factory=list)
    gaps: list[SupportItem] = Field(default_factory=list)
    interview_questions: list[SupportItem] = Field(default_factory=list)
    summary_candidates: list[SummaryCandidate] = Field(default_factory=list)
    versions: dict[str, str | None]
    diagnostics: list[str] = Field(default_factory=list)

    def persistence_texts(self):
        """Projection for a later workflow; no writes or RequirementMatch mutation."""
        return {field: [item.text for item in getattr(self, field)]
            for field in ('strengths', 'gaps', 'interview_questions')}
