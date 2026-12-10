"""REM-01 / SFX-01–06: scoped assertions through the public engine chain."""
from datetime import date
from decimal import Decimal
import pytest
from app.services.cv_extractor import CVExtractor
from app.services.jd_extractor import JDExtractor
from app.services.matching import MatchingEngine
from app.services.processing.normalization import normalize_mentions
from app.services.processing.engine_pipeline import resolve_runtime_scores
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig
from tests.unit.test_taxonomy_normalization import load, concept, document

HEADERS = ['Skills', 'Work Experience\nBackend Developer\n2020 - 2022', 'Projects\nProject: Demo']

@pytest.mark.parametrize('header', HEADERS)
@pytest.mark.parametrize('phrase,state', [
    ('Docker', 'POSITIVE'), ('Docker (used)', 'POSITIVE'),
    ('Docker (no experience)', 'NEGATED'), ('Docker: never used', 'NEGATED'),
    ('Docker (limited knowledge)', 'UNKNOWN'), ('Docker: chưa thành thạo', 'UNKNOWN'),
    ('Not experienced with Docker', 'NEGATED'), ('Không có kiến thức về Docker', 'NEGATED'),
    ('Docker (currently learning)', 'LEARNING'), ('Docker: đang học', 'LEARNING'),
    ('Docker (want to use)', 'ASPIRATIONAL'), ('Docker: mong muốn sử dụng', 'ASPIRATIONAL'),
    ('Docker (chưa từng dùng)', 'NEGATED'),
])
def test_sfx01_04_06_source_through_resolver(header, phrase, state):
    taxonomy = load([concept('Docker', kind='TECHNICAL_SKILL'), concept('Backend Developer', kind='ROLE')])
    cv = CVExtractor(taxonomy).extract(document(header+'\nTech stack: '+phrase), document_id='cv')
    mention = next(m for m in cv.mentions if m.surface == 'Docker')
    if state == 'POSITIVE':
        state = 'STATED' if header == 'Skills' else 'USED'
    assert mention.assertion == state
    assert mention.evidence.text == 'Docker'
    if state == 'UNKNOWN':
        assert 'LIMITED_PROFICIENCY' in mention.detection_reasons
        assert any(item.source_id == mention.id and item.message == 'LIMITED_PROFICIENCY' for item in cv.review_items)
    jd = JDExtractor(taxonomy).extract(document('Requirements\nDocker'), document_id='jd')
    for snapshot in (cv,jd):
        snapshot.mentions = normalize_mentions(snapshot.mentions, taxonomy, source_taxonomy_version=snapshot.taxonomy_version)
    matching = MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,23))
    score = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='fixture', jd_metadata=jd))
    assert score.final_score == {'LEARNING': Decimal('40'), 'ASPIRATIONAL': Decimal('40'), 'STATED': Decimal('85'), 'USED': Decimal('100')}.get(state, Decimal(0))

@pytest.mark.parametrize('header', HEADERS)
@pytest.mark.parametrize('phrase,expected', [
    ('Python (used), Docker (never used)', [('Python','POSITIVE'),('Docker','NEGATED')]),
    ('Python: never used, Docker', [('Python','NEGATED'),('Docker','POSITIVE')]),
    ('Python (never used), Docker', [('Python','NEGATED'),('Docker','POSITIVE')]),
    ('Python (never used); Docker', [('Python','NEGATED'),('Docker','POSITIVE')]),
    ('Python (never used) but Docker', [('Python','NEGATED'),('Docker','POSITIVE')]),
    ('Python (never used). Docker', [('Python','NEGATED'),('Docker','POSITIVE')]),
    ('Python (never used)\nDocker', [('Python','NEGATED'),('Docker','POSITIVE')]),
    ('Never used Python, Docker', [('Python','NEGATED'),('Docker','NEGATED')]),
    ('Machine Learning, Docker', [('Machine Learning','POSITIVE'),('Docker','POSITIVE')]),
    ('Learning Docker', [('Docker','LEARNING')]),
    ('Python\nLearning Docker', [('Python','POSITIVE'),('Docker','LEARNING')]),
    ('Python (used), Docker (never used), Machine Learning', [('Python','POSITIVE'),('Docker','NEGATED'),('Machine Learning','POSITIVE')]),
    ('Docker', [('Docker','POSITIVE')]),
])
def test_sfx05_06_locality_and_positive_controls(header, phrase, expected):
    taxonomy = load([concept(name, kind='TECHNICAL_SKILL') for name in ('Python','Docker','Machine Learning')] + [concept('Backend Developer',kind='ROLE')])
    cv = CVExtractor(taxonomy).extract(document(header+'\nTech stack: '+phrase), document_id='cv')
    positive = 'STATED' if header == 'Skills' else 'USED'
    actual = [(m.surface,m.assertion.value) for m in cv.mentions if m.surface in {'Python','Docker','Machine Learning'}]
    assert actual == [(name,positive if state == 'POSITIVE' else state) for name,state in expected]
