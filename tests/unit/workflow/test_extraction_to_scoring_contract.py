"""Offline extraction -> normalization -> matching -> scoring -> resolver contract."""
from datetime import date
from decimal import Decimal
import pytest

from app.domain.scoring import ScoringConfig
from app.services.cv_extractor import CVExtractor
from app.services.jd_extractor import JDExtractor
from app.services.matching import MatchingEngine
from app.services.processing.normalization import normalize_mentions
from app.services.processing.engine_pipeline import resolve_runtime_scores
from app.services.scoring import ScoringEngine
from tests.unit.test_taxonomy_normalization import load, concept, document


@pytest.mark.parametrize('section,prefix,expected', [
    ('Work Experience\nBackend Developer\n2020 - 2022', 'Tech stack: ', '1'),
    ('Projects\nProject: Demo', 'Công nghệ: ', '1'),
    ('Skills', '', '.85'),
    ('Skills', 'Never used ', '0'),
    ('Work Experience\nBackend Developer\n2020 - 2022', 'Limited knowledge of ', '0'),
])
def test_assertion_credit_through_normalization_matching_and_fixed_denominator(section, prefix, expected):
    taxonomy = load([concept('Python', kind='TECHNICAL_SKILL')])
    cv = CVExtractor(taxonomy).extract(document(section+'\n'+prefix+'Python'), document_id='cv')
    jd = JDExtractor(taxonomy).extract(document('Requirements\nPython'), document_id='jd')
    for snapshot in (cv, jd):
        snapshot.mentions = normalize_mentions(snapshot.mentions, taxonomy, source_taxonomy_version=snapshot.taxonomy_version)
    matching = MatchingEngine(taxonomy).match(jd, cv, reference_date=date(2026,10,22))
    scores = ScoringEngine().score(matching, ScoringConfig(), config_version='fixture', jd_metadata=jd)
    resolved = resolve_runtime_scores(scores)
    assert resolved.final_score == Decimal(expected)*100
    assert len(resolved.requirement_scores) == 1
    if 'Limited' in prefix:
        assert resolved.requirement_scores[0].inputs['evidence_lower_bound'] is True


def test_semantic_mapping_preserved_through_matching_with_synthetic_provenance():
    from app.domain.candidate import CVExtractionResult
    from app.domain.requirement import JDExtractionResult, RequirementAtom, RequirementClause, RequirementExpression
    from app.domain.entity import CandidateMention, EntityMention
    from tests.unit.workflow.test_semantic_mapping_normalization import mention
    taxonomy = load([concept('Communication', identifier='communication')])
    cm, jm = mention(CandidateMention), mention(EntityMention)
    cv = CVExtractionResult(document_id='source', taxonomy_version=taxonomy.version,
        extractor_version='fixture', mentions=normalize_mentions([cm], taxonomy, source_taxonomy_version=taxonomy.version))
    atom = RequirementAtom(id='a', category='soft_skill', mention_ids=['m'], evidence=[jm.evidence])
    jd = JDExtractionResult(document_id='source', taxonomy_version=taxonomy.version, extractor_version='fixture',
        mentions=normalize_mentions([jm], taxonomy, source_taxonomy_version=taxonomy.version), requirement_atoms=[atom],
        requirement_clauses=[RequirementClause(id='c', requiredness='REQUIRED',
            expression=RequirementExpression(type='ATOM', atom_id='a'), evidence=[jm.evidence])])
    matching = MatchingEngine(taxonomy).match(jd, cv, reference_date=date(2026,10,22))
    assert matching.requirement_matches[0].status != 'MISSING'
    scores = resolve_runtime_scores(ScoringEngine().score(matching, ScoringConfig(), config_version='fixture', jd_metadata=jd))
    assert cv.mentions[0].normalization_score == .94
    assert scores.final_score is not None
