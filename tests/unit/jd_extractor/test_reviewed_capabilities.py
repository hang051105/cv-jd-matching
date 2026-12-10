from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import pytest
from app.domain.common import CandidateAssertion
from app.domain.entity import CandidateMention
from app.domain.candidate import CVExtractionResult, ProjectFact, EmploymentFact
from app.domain.scoring import ScoringConfig
from app.services.jobs.custom_review import stamp_custom, confirmed
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.explanation import ExplanationService


def test_system_capability_has_existing_category_before_review(extract):
    jd = extract('Yêu cầu\nCó tư duy Business Analyst, logic hệ thống và Automation.')
    atom = next(a for a in jd.requirement_atoms if any(m.id in a.mention_ids and m.surface == 'logic hệ thống' for m in jd.mentions))
    assert atom.category == 'technical'
    atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    assert confirmed(jd, atom) and atom.category == 'technical'


@pytest.mark.parametrize('assertion,section,factor', [
    ('STATED','SKILLS','.85'), ('USED','PROJECTS','1'),
    ('USED','WORK_EXPERIENCE','1'), ('ASPIRATIONAL','CAREER_OBJECTIVE','.4')])
def test_practical_alternatives_reuse_assertions_without_used_gate(extract, taxonomy, assertion, section, factor):
    source = 'Ứng viên đã từng tự xây dựng tool AI, workflow hoặc automation có thể demo.'
    jd = extract('Ưu tiên\n'+source)
    for atom in jd.requirement_atoms:
        if all(m.concept_id is None for m in jd.mentions if m.id in atom.mention_ids):
            atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    target = next(m for m in jd.mentions if m.surface == 'automation')
    ev = target.evidence.model_copy(update={'document_id':'cv','section':section})
    candidate = CandidateMention(id='cv-automation', entity_type=target.entity_type, surface='automation',
        concept_id=target.concept_id, canonical_name=target.canonical_name,
        normalization_method=target.normalization_method, assertion=CandidateAssertion(assertion), evidence=ev)
    cv = CVExtractionResult(document_id='cv', mentions=[candidate], taxonomy_version=jd.taxonomy_version, extractor_version='test')
    if assertion == 'USED':
        fact = (ProjectFact(id='project', skill_mention_ids=[candidate.id], evidence=[ev]) if section == 'PROJECTS'
            else EmploymentFact(id='employment', employment_type='FULL_TIME', skill_mention_ids=[candidate.id], evidence=[ev]))
        (cv.projects if section == 'PROJECTS' else cv.employments).append(fact)
    matching = MatchingEngine(taxonomy).match(jd, cv, reference_date=date(2026,10,3))
    scores = ScoringEngine().score(matching, ScoringConfig(), config_version='test', jd_metadata=jd)
    unit = scores.requirement_scores[0]
    assert unit.score == Decimal(factor) and unit.category == 'technical'
    assert unit.inputs['winning_child'] == next(a.id for a in jd.requirement_atoms if target.id in a.mention_ids)
    assert unit.requiredness == 'PREFERRED'
    assert jd.requirement_clauses[0].expression.type in ('ANY_OF','OPEN_ANY_OF')
    assert source in jd.requirement_clauses[0].evidence[0].text
    before = matching.model_dump()
    explanation = ExplanationService().explain(matching, scores, jd=jd, cv=cv)
    parent = next(e for e in explanation.requirement_explanations if e.path == unit.path)
    winner = next(e for e in explanation.requirement_explanations if e.path == unit.inputs['winning_child_path'])
    assert parent.metadata['winning_category'] == 'technical'
    assert parent.evidence_ids == winner.evidence_ids and parent.text == winner.text
    assert matching.model_dump() == before
