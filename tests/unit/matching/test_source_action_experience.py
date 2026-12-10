"""Experience predicates require actual owned usage, never skill-list claims."""
import asyncio
from datetime import date
from pathlib import Path

import pytest

from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from scripts.remaining_jd_audit import primary_gate


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))


@pytest.mark.parametrize('cv_text,expected', [
    ('Work Experience\nAcme | Engineer | Jan 2020 - Dec 2024\nDeveloped services.', 100),
    ('Skills\nDeveloping services.', 0),
    ('Skills\nKnowledge of developing services.', 0),
    ('Work Experience\nAcme | Engineer | Jan 2020 - Dec 2024\nLearning to develop services.', 0),
    ('Work Experience\nAcme | Engineer | Jan 2020 - Dec 2024\nNo experience developing services.', 0),
    ('Work Experience\nAcme | Engineer | Jan 2020 - Dec 2024\nConfigured servers.', 0),
    ('Work Experience\nAcme | Engineer | Jan 2020 - Dec 2024\nDeveloped applications.', 0),
])
def test_source_experience_has_strict_actual_work_proof(runtime, cv_text, expected):
    text = 'Experience in developing services.'
    requirement = JDExtractor(runtime).extract(text_document(text), document_id='experience-action', input_context='REQUIREMENTS')
    assert primary_gate(requirement, text) == 'PASS'
    candidate = CVExtractor(runtime).extract(text_document(cv_text), document_id='experience-cv')
    matched = MatchingEngine(runtime).match(requirement, candidate, reference_date=date(2026, 11, 6))
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='source-experience', jd_metadata=requirement)
    assert scored.required_score == expected


@pytest.mark.parametrize('text', [
    'Knowledge of developing services.',
    '3 years of experience developing services.',
    'Experience in developing or deploying services.',
    'Experience in developing advanced services.',
    'Experience in developing services if necessary.',
])
def test_experience_support_does_not_erase_other_source_conditions(runtime, text):
    requirement = JDExtractor(runtime).extract(text_document(text), document_id='complex-experience', input_context='REQUIREMENTS')
    assert primary_gate(requirement, text) != 'PASS'


@pytest.mark.parametrize('line,expected', [
    ('Developed services in order to deliver reports.', 100),
    ('Developed services.', 0),
    ('Developed services in order to deliver invoices.', 0),
])
def test_experience_proof_keeps_its_source_purpose(runtime, line, expected):
    text = 'Experience in developing services in order to deliver reports.'
    requirement = JDExtractor(runtime).extract(text_document(text), document_id='experience-purpose', input_context='REQUIREMENTS')
    assert primary_gate(requirement, text) == 'PASS'
    candidate = CVExtractor(runtime).extract(text_document('Work Experience\nAcme | Engineer | Jan 2020 - Dec 2024\n'+line), document_id='purpose-cv')
    matched = MatchingEngine(runtime).match(requirement, candidate, reference_date=date(2026, 11, 6))
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='experience-purpose', jd_metadata=requirement)
    assert scored.required_score == expected


def test_vietnamese_experience_keeps_its_modality_and_actual_work(runtime):
    from app.services.source_criteria import atom_proof
    text = 'Có kinh nghiệm triển khai dịch vụ nội bộ.'
    requirement = JDExtractor(runtime).extract(text_document(text), document_id='vi-experience', input_context='REQUIREMENTS')
    assert primary_gate(requirement, text) == 'PASS'
    assert atom_proof(requirement, requirement.requirement_atoms[0]).modality == 'EXPERIENCE'
    cv = 'Kinh nghiệm làm việc\nAcme | Engineer | Jan 2020 - Dec 2024\nĐã triển khai dịch vụ nội bộ.'
    candidate = CVExtractor(runtime).extract(text_document(cv), document_id='vi-experience-cv')
    matched = MatchingEngine(runtime).match(requirement, candidate, reference_date=date(2026, 11, 6))
    scored = ScoringEngine().score(matched, ScoringConfig(), config_version='vi-experience', jd_metadata=requirement)
    assert scored.required_score == 100
