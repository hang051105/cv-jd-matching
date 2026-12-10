import pytest
from app.domain.candidate import NarrativeEvidence
from app.services.explanation import ExplanationService
from .conftest import frozen


def source_case():
    matching,scores,jd,cv=frozen(authority='SEMANTIC',status='PARTIAL')
    m=cv.mentions.pop();cv.employments[0].skill_mention_ids=[]
    cv.narrative_evidence=[NarrativeEvidence(id=m.id,owner_id='e1',assertion=m.assertion,evidence=m.evidence)]
    return matching,scores,jd,cv


def test_explanation_accepts_validated_narrative_evidence_without_skill_mentions():
    matching,scores,jd,cv=source_case()
    result=ExplanationService().explain(matching,scores,jd=jd,cv=cv)
    assert result.evidence and not cv.mentions


def test_narrative_cannot_be_grounded_to_an_unrelated_owner():
    matching,scores,jd,cv=source_case()
    matching.requirement_matches[0].candidate_fact_ids=[]
    with pytest.raises(ValueError,match='owning fact'):
        ExplanationService().explain(matching,scores,jd=jd,cv=cv)
