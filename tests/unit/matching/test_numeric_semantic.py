from decimal import Decimal
from types import SimpleNamespace
import pytest
from .test_custom_requirements import custom_jd, score
from .conftest import mention, cv_of
from app.services.jobs.custom_review import stamp_custom
from app.services.scoring.semantic import semantic_similarity_to_factor
from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider, valid_similarity


class Numeric:
    min_similarity = .35
    model_name = 'paraphrase-multilingual-MiniLM-L12-v2'
    def __init__(self, value):
        self.value, self.calls = value, []
    def compare(self, requirement, evidence):
        self.calls.append((requirement, evidence))
        return self.value


def fixture(assertion='STATED', exact=False):
    jd = custom_jd()
    jd.requirement_atoms[0].resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    m = mention('Event Streaming' if exact else 'Xử lý luồng sự kiện', kind='CAPABILITY',
        assertion=assertion, method='UNRESOLVED')
    m.concept_id = None
    m.evidence.section = 'PROJECTS' if assertion == 'USED' else 'SKILLS'
    if assertion == 'ASPIRATIONAL':
        m.evidence.section = 'CAREER_OBJECTIVE'
    return jd, cv_of(m)


@pytest.mark.parametrize('similarity', [.34, .35, .5, .7, .8, .9, 1, 1.00001, -.2])
@pytest.mark.parametrize('assertion,evidence', [('STATED', '.85'), ('USED', '1'), ('LEARNING', '.4'), ('ASPIRATIONAL', '.4')])
def test_continuous_custom_score(taxonomy, similarity, assertion, evidence):
    jd, cv = fixture(assertion)
    provider = Numeric(similarity)
    matching, result = score(taxonomy, jd, cv, provider)
    actual = result.requirement_scores[0]
    factor = max(0, min(similarity, 1) - .35) / .65 * .25
    expected = factor * float(evidence)
    assert float(actual.score) == pytest.approx(expected)
    if similarity >= .35:
        assert actual.inputs['semantic_similarity'] == min(similarity, 1)
        assert actual.inputs['semantic_model'] == provider.model_name
        assert float(actual.inputs['semantic_factor']) == pytest.approx(factor)
        assert next(iter(matching.audit.values())).semantic_similarity == min(similarity, 1)
    assert all(isinstance(text, str) for pair in provider.calls for text in pair)


@pytest.mark.parametrize('value', [None, float('nan'), float('inf'), '0.9', True])
def test_invalid_or_unavailable_is_unknown_not_zero(taxonomy, value):
    jd, cv = fixture()
    matching, result = score(taxonomy, jd, cv, Numeric(value))
    assert matching.requirement_matches[0].status == 'UNKNOWN'
    assert result.requirement_scores[0].score is None


def test_exact_does_not_call_semantic(taxonomy):
    jd, cv = fixture('USED', exact=True)
    provider = Numeric(.9)
    _, result = score(taxonomy, jd, cv, provider)
    assert result.requirement_scores[0].score == 1
    assert not provider.calls


def test_negated_not_compared(taxonomy):
    jd, cv = fixture('NEGATED')
    provider = Numeric(1)
    _, result = score(taxonomy, jd, cv, provider)
    assert result.requirement_scores[0].score == 0
    assert not provider.calls


def test_lazy_provider_cache_and_single_load(monkeypatch):
    loads, batches = [], []
    class Model:
        def encode(self, texts, **kwargs):
            batches.append(texts)
            return [[1., 0.] if text == 'a' else [0., 1.] for text in texts]
    provider = SentenceTransformerProvider(offline=True)
    monkeypatch.setattr(provider, '_load_model', lambda: loads.append(True) or Model())
    assert not loads
    assert provider.compare('a', 'b') == 0
    assert provider.compare('a', 'a') == 1
    assert len(loads) == len(batches) == 1


def test_provider_failure_is_safe_and_retries_are_bounded(monkeypatch):
    provider = SentenceTransformerProvider(offline=True)
    calls = []
    def fail():
        calls.append(True)
        raise OSError('no cached model')
    monkeypatch.setattr(provider, '_load_model', fail)
    assert provider.compare('a', 'b') is None
    assert provider.compare('a', 'b') is None
    assert len(calls) == 1


def test_factor_monotonic_and_capped():
    scores = [semantic_similarity_to_factor(s, .35, .6, .85) for s in [.35, .5, .7, .8, .9, 1, 1.1]]
    assert scores == sorted(scores)
    assert scores[0] == Decimal('.6')
    assert scores[-1] == scores[-2] == Decimal('.85')
    assert valid_similarity(float('-inf')) is None


def test_soft_custom_and_explanation_provenance(taxonomy):
    from app.domain.common import Category
    from app.services.explanation import ExplanationService
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.domain.scoring import ScoringConfig
    from datetime import date
    jd, cv = fixture()
    jd.requirement_atoms[0].category = Category.SOFT_SKILL
    stamp_custom(jd, SimpleNamespace(id='recruiter'))
    matching = MatchingEngine(taxonomy, semantic=Numeric(.8)).match(jd, cv, reference_date=date(2026, 10, 3))
    result = ScoringEngine().score(matching, ScoringConfig(), config_version='1', jd_metadata=jd)
    explanation = ExplanationService().explain(matching, result, jd=jd, cv=cv)
    assert result.requirement_scores[0].score is not None
    item = explanation.requirement_explanations[0]
    assert item.metadata['semantic_similarity'] == .8
    assert item.metadata['semantic_model'] == Numeric.model_name
    assert Decimal(item.metadata['evidence_factor']) == ScoringConfig().evidence_weights.stated_soft_skill
    assert item.metadata['final_score'] == str(result.requirement_scores[0].score)
    assert item.evidence_ids


def test_unavailable_exact_still_works(taxonomy):
    jd, cv = fixture(exact=True)
    _, result = score(taxonomy, jd, cv, Numeric(None))
    assert result.requirement_scores[0].score == Decimal('.85')


def test_old_audit_deserializes_without_numeric_fields():
    from app.services.matching.models import MatchAudit
    audit = MatchAudit.model_validate({'expression_type': 'ATOM'})
    assert audit.semantic_similarity is None


@pytest.mark.parametrize('enabled', [True, False])
def test_production_di_lazy_and_disabled(monkeypatch, tmp_path, enabled):
    from app.services.workflow import container
    from app.services.semantic import runtime_provider
    from pydantic import SecretStr
    captured = []
    original = container.RuntimeFactory
    def factory(*args, **kwargs):
        captured.append(kwargs['semantic'])
        return original(*args, **kwargs)
    monkeypatch.setattr(container, 'RuntimeFactory', factory)
    settings = SimpleNamespace(semantic_enabled=enabled, semantic_model_name=Numeric.model_name,
        semantic_min_similarity=.35, semantic_cache_dir=None, semantic_offline=True,
        language_conversion_version='1.0.0', upload_dir=tmp_path,
        jwt_secret=SecretStr('x'*32), jwt_expire_minutes=60)
    from collections import defaultdict
    database = defaultdict(lambda: SimpleNamespace())
    container.create_services(database, settings)
    container.create_services(database, settings)
    if enabled:
        assert captured[0] is captured[1]
        assert captured[0]._model is None
    else:
        assert captured == [None, None]
    runtime_provider.cache_clear()


def test_settings_reject_untrusted_model_and_invalid_threshold():
    from app.core.api_config import APISettings
    from pydantic import ValidationError
    for overrides in [{'SEMANTIC_MODEL_NAME': 'arbitrary/repo'}, {'SEMANTIC_MIN_SIMILARITY': float('nan')},
                      {'SEMANTIC_MIN_SIMILARITY': 1}]:
        with pytest.raises(ValidationError):
            APISettings(_env_file=None, JWT_SECRET='x'*32, **overrides)


@pytest.mark.parametrize('vectors', [[[float('nan')], [1]], [[1], [1, 2]], [[0], [0]]])
def test_invalid_model_vectors_do_not_create_similarity(monkeypatch, vectors):
    provider = SentenceTransformerProvider()
    model = SimpleNamespace(encode=lambda *args, **kwargs: vectors)
    monkeypatch.setattr(provider, '_load_model', lambda: model)
    assert provider.compare('a', 'b') is None
