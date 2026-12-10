"""Frozen DTOs: explanation tests never call matching or scoring engines."""
from datetime import date

from app.domain.candidate import CVExtractionResult, EmploymentFact, ProjectFact
from app.domain.entity import CandidateMention, EntityMention
from app.domain.evidence import Evidence
from app.domain.matching import RequirementMatch
from app.domain.requirement import RequirementAtom, JDExtractionResult
from app.domain.scoring import ScoringConfig
from app.services.matching.models import MatchingDraft, MatchAudit
from app.services.scoring.models import ScoringDraft, RequirementScoreDraft


def frozen(assertion='USED', authority='EXACT', status='SATISFIED', origin='EMPLOYMENT', category='technical'):
    cv_ev = Evidence(document_id='cv', text='Python', start=10, end=16, section='experience', page=1, block_id='b1')
    jd_ev = Evidence(document_id='jd', text='Python', start=0, end=6)
    entity_type = {'technical': 'TECHNICAL_SKILL', 'experience': 'ROLE', 'language': 'LANGUAGE'}[category]
    cm = CandidateMention(id='cm', entity_type=entity_type, surface='Python', canonical_name='Python',
        normalization_method='EXACT', concept_id='python', assertion=assertion, evidence=cv_ev)
    jm = EntityMention(id='jm', entity_type=entity_type, surface='Python', canonical_name='Python',
        normalization_method='EXACT', concept_id='python', evidence=jd_ev)
    atom = RequirementAtom(id='a', category=category, mention_ids=['jm'], evidence=[jd_ev])
    cv = CVExtractionResult(document_id='cv', mentions=[cm], taxonomy_version='t1', extractor_version='c1')
    facts = []
    if origin:
        fact = (EmploymentFact(id='e1', employment_type='FULL_TIME', skill_mention_ids=['cm'], evidence=[cv_ev])
            if origin == 'EMPLOYMENT' else ProjectFact(id='p1', skill_mention_ids=['cm'], evidence=[cv_ev]))
        (cv.employments if origin == 'EMPLOYMENT' else cv.projects).append(fact)
        facts = [fact.id]
    jd = JDExtractionResult(document_id='jd', mentions=[jm], requirement_atoms=[atom], taxonomy_version='t1', extractor_version='j1')
    match = RequirementMatch(requirement_id='a', status=status, candidate_mention_ids=['cm'],
        candidate_fact_ids=facts, normalization_method=authority, evidence=[cv_ev], confidence=.9)
    audit = MatchAudit(atom=atom, expression_type='ATOM', primary_candidate_mention_id='cm',
        assertions={'cm': assertion}, authorities={'cm': authority})
    matching = MatchingDraft(requirement_matches=[match], requirement_clauses=[], requirement_tree=None,
        audit={'atom:a': audit}, taxonomy_version='t1', jd_extractor_version='j1', cv_extractor_version='c1',
        reference_date=date(2026, 9, 1))
    scores = ScoringDraft(requirement_scores=[RequirementScoreDraft(requirement_id='a', path='atom:a',
        category=category, score=1, requiredness='REQUIRED', inputs={'matching_status': status})],
        category_scores=[], final_score=100, required_score=100, active_scoring_config_version='s1',
        scoring_config=ScoringConfig(), taxonomy_version='t1', matcher_version=matching.matcher_version,
        jd_extractor_version='j1', cv_extractor_version='c1', language_conversion_version=None)
    return matching, scores, jd, cv


def explain(bundle):
    from app.services.explanation import ExplanationService
    matching, scores, jd, cv = bundle
    return ExplanationService().explain(matching, scores, jd=jd, cv=cv)
