from app.domain.scoring import ScoringConfig
from app.services.scoring import ScoringEngine
from app.services.processing.engine_pipeline import resolve_runtime_scores
from .conftest import mention, cv_of, jd_of


def test_stored_example_choices_score_like_normal_concepts(run):
    targets = [mention('Oracle'), mention('PostgreSQL')]
    cv = cv_of(mention('PostgreSQL', assertion='USED'))
    scores = []
    for qualifier in ('EXAMPLE', 'NORMAL'):
        jd = jd_of(targets, qualifier=qualifier, expression='ANY_OF')
        before = jd.model_dump()
        matching = run(jd, cv)
        assert matching.requirement_matches[0].status == 'SATISFIED'
        assert all('EXAMPLE_IS_NOT_MANDATORY_SPECIFIC_REQUIREMENT' not in a.warnings for a in matching.audit.values())
        scored = ScoringEngine().score(matching, ScoringConfig(), config_version='test', jd_metadata=jd)
        resolved = resolve_runtime_scores(scored)
        scores.append(resolved.requirement_scores[0].score)
        assert resolved.final_score == 100
        assert jd.model_dump() == before
    assert scores == [1, 1]


def test_legacy_example_does_not_give_credit_for_an_absent_concept(run):
    jd = jd_of(mention('Oracle'), qualifier='EXAMPLE')
    matching = run(jd, cv_of())
    assert matching.requirement_matches[0].status == 'MISSING'
    scored = ScoringEngine().score(matching, ScoringConfig(), config_version='test', jd_metadata=jd)
    assert scored.requirement_scores[0].score == 0


def test_legacy_example_uses_the_same_related_credit_as_normal(run):
    values=[]
    for qualifier in ('EXAMPLE','NORMAL'):
        jd = jd_of(mention('Oracle'), qualifier=qualifier)
        matched = run(jd,cv_of(mention('PostgreSQL',assertion='USED')))
        scored = ScoringEngine().score(matched,ScoringConfig(),config_version='test',jd_metadata=jd)
        values.append(scored.requirement_scores[0].score)
    assert values[0] == values[1]
    assert values[0] < 1
