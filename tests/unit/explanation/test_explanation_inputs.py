"""Small offline handoff checks; no repository, live taxonomy or semantic model."""
from types import SimpleNamespace

from app.domain.candidate import CertificationFact
from app.domain.entity import EntityType
from app.domain.requirement import NumericConstraint
from app.domain.scoring import ScoringConfig
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from .conftest import frozen, explain


def taxonomy(*rows):
    return SimpleNamespace(version='t1', by_id={key: dict(concept_id=key, canonical=name,
        entity_type=kind, group=group, aliases=[]) for key, name, kind, group in rows})


def handoff(jd, cv, loaded, reference_date, **options):
    matching = MatchingEngine(loaded, **options).match(jd, cv, reference_date=reference_date)
    scores = ScoringEngine().score(matching, ScoringConfig(), config_version='s1', jd_metadata=jd)
    return matching, scores, jd, cv


def test_existing_match_score_handoff_preserves_exact_requirement_match():
    baseline, _, jd, cv = frozen()
    loaded = taxonomy(('python', 'Python', 'TECHNICAL_SKILL', None))
    bundle = handoff(jd, cv, loaded, baseline.reference_date)
    before = bundle[0].model_dump()
    audit = bundle[0].audit['atom:a']
    assert audit.required_concept_label == audit.candidate_concept_label == 'Python'
    assert audit.matched_group_label is None
    assert explain(bundle).requirement_explanations[0].template_key == 'EXACT_USED_EMPLOYMENT'
    assert bundle[0].model_dump() == before


def test_group_snapshot_comes_from_existing_taxonomy_decision():
    baseline, _, jd, cv = frozen()
    jd.mentions[0].concept_id = 'java'
    jd.mentions[0].surface = 'Java'
    loaded = taxonomy(('python', 'Python', 'TECHNICAL_SKILL', 'Languages'),
        ('java', 'Java', 'TECHNICAL_SKILL', 'Languages'))
    bundle = handoff(jd, cv, loaded, baseline.reference_date)
    audit = bundle[0].audit['atom:a']
    assert (audit.required_concept_label, audit.candidate_concept_label, audit.matched_group_label) == ('Java', 'Python', 'Languages')
    assert bundle[0].requirement_matches[0].status == 'PARTIAL'
    assert explain(bundle).requirement_explanations[0].template_key == 'SAME_GROUP'


def test_direct_relation_wording_is_distinct_from_group_membership():
    bundle = frozen(authority='GROUP', status='PARTIAL')
    audit = bundle[0].audit['atom:a']
    audit.required_concept_label = 'Java'
    audit.candidate_concept_label = 'Python'
    audit.matched_group_label = 'Languages'
    audit.taxonomy_relation_type = 'RELATED_TO'
    item = explain(bundle).requirement_explanations[0]
    assert item.template_key == 'DIRECT_RELATED'
    assert 'quan hệ liên quan trực tiếp' in item.text


def test_conversion_audit_retains_candidate_identity_for_explanation():
    baseline, _, jd, cv = frozen(category='language', assertion='OBTAINED', origin=None)
    for mention, identifier, name in [(jd.mentions[0], 'ielts', 'IELTS'), (cv.mentions[0], 'toeic', 'TOEIC')]:
        mention.entity_type = EntityType.CERTIFICATION
        mention.concept_id, mention.surface, mention.canonical_name = identifier, name, name
    jd.requirement_atoms[0].numeric_constraint = NumericConstraint(comparator='GTE', value=6)
    cv.certifications = [CertificationFact(id='cert', certification_mention_id='cm', status='OBTAINED',
        score=800, evidence=[cv.mentions[0].evidence])]
    loaded = taxonomy(('ielts', 'IELTS', 'CERTIFICATION', None), ('toeic', 'TOEIC', 'CERTIFICATION', None))
    # Synthetic point mappings for contract verification, not production conversions.
    table = dict(version='fixture-conversion', status='PUBLISHED', source='synthetic test', mappings=[
        dict(test_name=name, min_score=value, max_score=value, cefr_level='B2')
        for name, value in [('IELTS', 6), ('TOEIC', 800)]])
    bundle = handoff(jd, cv, loaded, baseline.reference_date, language_table=table)
    assert bundle[0].audit['atom:a'].language_comparisons[0]['candidate_mention_id'] == 'cm'
    assert explain(bundle).requirement_explanations[0].template_key == 'LANGUAGE_CONVERSION'
