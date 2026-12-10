import ast
from datetime import date
from pathlib import Path

import pytest

from app.domain.scoring import ScoringConfig, CategoryWeights, ImportanceWeights
from app.domain.requirement import Requiredness, RequirementImportance
from app.services.matching import MatchingEngine
from app.services.matching.models import MatchingDraft
from .conftest import mention, cv_of, jd_of, VERSION


def test_snapshot_versions_and_immutability(taxonomy):
    engine = MatchingEngine(taxonomy)
    cv, jd = cv_of(mention('Python', assertion='USED')), jd_of(mention('Python'))
    before = (cv.model_dump(), jd.model_dump(), dict(taxonomy.by_id))
    result = engine.match(jd, cv, reference_date=date(2026, 9, 1))
    assert before == (cv.model_dump(), jd.model_dump(), taxonomy.by_id)
    assert result.taxonomy_version == VERSION
    assert result.jd_extractor_version == 'jd-test' and result.cv_extractor_version == 'cv-test'
    assert result.matcher_version
    assert MatchingDraft.model_validate_json(result.model_dump_json()) == result
    taxonomy.by_id.clear()
    taxonomy.version = 'other'
    assert engine.match(jd, cv, reference_date=date(2026, 9, 1)) == result
    cv.taxonomy_version = 'wrong'
    with pytest.raises(ValueError, match='versions'):
        engine.match(jd, cv, reference_date=date(2026, 9, 1))


def test_no_hallucinated_evidence_and_result_does_not_alias_input(run):
    cv, jd = cv_of(mention('React', assertion='STATED')), jd_of(mention('React'))
    result = run(jd, cv)
    assert result.requirement_matches[0].evidence == [cv.mentions[0].evidence]
    result.requirement_matches[0].evidence[0].text = 'changed'
    assert cv.mentions[0].evidence.text == 'React'


def test_confidence_does_not_change_status_or_primary(run):
    cv, jd = cv_of(mention('React', assertion='STATED')), jd_of(mention('React'))
    first = run(jd, cv)
    cv.mentions[0].normalization_score = 0.001
    cv.mentions[0].evidence.extraction_confidence = 0.001
    second = run(jd, cv)
    assert first.requirement_matches[0].status == second.requirement_matches[0].status
    assert first.audit['clause:clause'].primary_candidate_mention_id == second.audit['clause:clause'].primary_candidate_mention_id


def test_category_and_importance_weights_do_not_change_matching(taxonomy):
    engine = MatchingEngine(taxonomy)
    jd, cv = jd_of(mention('Python')), cv_of(mention('Python', assertion='STATED'))
    custom = ScoringConfig(category_weights=CategoryWeights(technical=1, experience=0, education=0, soft_skill=0, language=0, certification=0),
        importance_weights=ImportanceWeights(high=99, normal=7, low=0))
    assert engine.match(jd, cv, reference_date=date(2026, 9, 1), scoring_config=custom) == engine.match(jd, cv, reference_date=date(2026, 9, 1))


def test_required_and_preferred_metadata_no_rejection(run):
    jd = jd_of(mention('React'))
    result = run(jd, cv_of())
    assert result.requirement_matches[0].status == 'MISSING'
    jd.requirement_clauses[0].requiredness = Requiredness.PREFERRED
    jd.requirement_clauses[0].importance = RequirementImportance.LOW
    preferred = run(jd, cv_of())
    assert preferred.requirement_matches[0].status == 'MISSING'
    assert preferred.requirement_clauses[0].requiredness == 'PREFERRED'
    assert 'rank' not in type(preferred).model_fields and 'final_score' not in type(preferred).model_fields


def test_corrupt_references_fail(run):
    jd = jd_of(mention('Python'))
    jd.requirement_atoms[0].mention_ids = ['absent']
    with pytest.raises(ValueError, match='Dangling'):
        run(jd, cv_of())
    cv = cv_of(mention('Python', assertion='USED'))
    cv.projects[0].skill_mention_ids = ['absent']
    with pytest.raises(ValueError, match='reference'):
        run(jd_of(mention('Python')), cv)


def test_no_pdf_extraction_duration_scoring_or_database_imports():
    root = Path(__file__).resolve().parents[3] / 'app/services/matching'
    assert (root / 'engine.py').exists()
    forbidden = {'fastapi', 'beanie', 'motor', 'pymongo', 'sentence_transformers', 'cv_extractor', 'jd_extractor', 'document_parser'}
    for path in root.glob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
            assert not any(set(name.split('.')) & forbidden for name in names)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {'today', 'now', 'utcnow'}
