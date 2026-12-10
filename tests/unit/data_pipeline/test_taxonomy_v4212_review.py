"""Reviewed identities, immutable baseline, extraction and non-equivalence."""
import asyncio
import json
from datetime import date
from pathlib import Path

import pytest

from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import validate_artifact
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from scripts.review_taxonomy_4212 import BASE, OUTPUT
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.taxonomy_service import TaxonomyGraph

BASE_DATA = json.loads(BASE.read_text(encoding='utf-8'))
CANDIDATE = json.loads(OUTPUT.read_text(encoding='utf-8'))
FIXTURE = Path(__file__).resolve().parents[2] / 'fixtures/taxonomy_4212_review.json'
LEDGER = json.loads(FIXTURE.read_text(encoding='utf-8'))
REVIEW = LEDGER['review']
ADDITIONS = [c for c in REVIEW['changes'] if c['action'] == 'ADD_CONCEPT']
ALIASES = [c for c in REVIEW['changes'] if c['action'] == 'ADD_ALIAS']


@pytest.fixture(scope='module')
def runtime():
    return asyncio.run(taxonomy_from(OUTPUT))


@pytest.fixture(scope='module')
def extractor(runtime):
    return JDExtractor(runtime)


def test_artifact_and_review_hash_preserve_every_old_identity():
    validate_artifact(CANDIDATE)
    assert CANDIDATE['source_hash'] == digest(REVIEW)
    old = {c['concept_id']: c for c in BASE_DATA['concepts']}
    new = {c['concept_id']: c for c in CANDIDATE['concepts']}
    assert old.keys() <= new.keys()
    for cid, concept in old.items():
        assert all(concept.get(k) == new[cid].get(k)
                   for k in ('canonical', 'entity_type', 'group', 'relations'))
        assert set(concept['aliases']) <= set(new[cid]['aliases'])


def test_each_ledger_entry_has_exactly_one_traceable_disposition():
    refs = set(LEDGER['source_refs'])
    decisions = REVIEW['decisions']
    assert len(decisions) == len(refs)
    assert {d['source_ref'] for d in decisions} == refs
    assert all(d['reason'] for d in decisions)
    assert REVIEW['counts']['entries'] == len(decisions)


@pytest.mark.parametrize('change', ADDITIONS, ids=lambda c: c['concept']['canonical'])
def test_new_group_and_direct_relation_are_reviewed_without_equivalence(change):
    concept = change['concept']
    by_id = {c['concept_id']: c for c in CANDIDATE['concepts']}
    assert concept['group'] in {c['group'] for c in BASE_DATA['concepts']}
    assert change['source_refs'] and change['official_sources']
    assert concept['relations']
    graph = TaxonomyGraph(by_id)
    for edge in concept['relations']:
        assert edge['type'] == 'RELATED_TO'
        assert edge['target_concept_id'] in by_id
        assert edge['target_concept_id'] != concept['concept_id']
        assert not graph.resolve(concept['concept_id'], edge['target_concept_id'])['equivalent']


@pytest.mark.parametrize('prefix', ['Experience with ', 'Có kinh nghiệm với '])
@pytest.mark.parametrize('change', ADDITIONS, ids=lambda c: c['concept']['canonical'])
def test_named_new_technology_is_extracted_with_exact_evidence(extractor, prefix, change):
    concept = change['concept']
    text = prefix + concept['canonical'] + '.'
    value = extractor.extract(text_document(text), document_id='reviewed-name', input_context='REQUIREMENTS')
    mentions = [m for m in value.mentions if m.concept_id == concept['concept_id']]
    assert mentions
    assert all(m.entity_type == concept['entity_type'] and m.canonical_name == concept['canonical'] for m in mentions)
    assert all(text[m.evidence.start:m.evidence.end] == m.surface for m in mentions)


@pytest.mark.parametrize('change', ALIASES, ids=lambda c: c['surface'])
def test_approved_alias_has_the_reviewed_owner(extractor, runtime, change):
    target = runtime.lookup(change['surface'], 'TECHNICAL_SKILL')
    assert target and target['concept_id'] == change['target_concept_id']
    text = 'Experience with ' + change['surface'] + '.'
    value = extractor.extract(text_document(text), document_id='reviewed-alias', input_context='REQUIREMENTS')
    assert any(m.concept_id == target['concept_id'] and m.surface == change['surface'] for m in value.mentions)


@pytest.mark.parametrize('surface', ['triển khai', 'vận hành', 'designing', 'developing',
                                     'similar', 'ở vị trí tương đương', 'Element Tree', 'SpineJS',
                                     'DataTables', 'System Engineer', 'Room', 'EMR', 'Glue', 'RDS'])
def test_unverified_or_grammar_surface_not_published_as_new_alias_or_concept(surface):
    from app.services.taxonomy_normalization import normalize_taxonomy_text as norm
    old = {(c['entity_type'], norm(n)) for c in BASE_DATA['concepts'] for n in [c['canonical'], *c['aliases']]}
    new = {(c['entity_type'], norm(n)) for c in CANDIDATE['concepts'] for n in [c['canonical'], *c['aliases']]}
    assert not any(name == norm(surface) for _, name in new-old)


@pytest.mark.parametrize('required,candidate', [
    ('jOOQ', 'Java'), ('openpyxl', 'Python'), ('TimescaleDB', 'PostgreSQL'),
    ('Argo Workflows', 'Argo CD'), ('NGXS', 'Angular'), ('Web3.py', 'Web3.js'),
])
def test_related_technology_cannot_fully_satisfy_named_requirement(runtime, required, candidate):
    jd = JDExtractor(runtime).extract(text_document('Experience with ' + required + '.'),
                                      document_id='jd', input_context='REQUIREMENTS')
    cv = CVExtractor(runtime).extract(text_document('Skills\n' + candidate), document_id='cv')
    matches = MatchingEngine(runtime).match(jd, cv, reference_date=date(2026, 11, 6))
    assert matches.requirement_matches
    assert all(m.status != 'SATISFIED' for m in matches.requirement_matches)


def test_specific_existing_tool_names_are_not_shortened_by_additions(extractor):
    for text, expected in [('Experience with NVIDIA Jetson Nano.', 'NVIDIA Jetson Nano'),
                           ('Experience with Hugging Face Transformers.', 'Hugging Face Transformers'),
                           ('Experience with Entity Framework Core.', 'Entity Framework Core'),
                           ('Experience with WooCommerce Plugin Development.', 'WooCommerce Plugin Development')]:
        value = extractor.extract(text_document(text), document_id='old-specific-name', input_context='REQUIREMENTS')
        assert any(m.canonical_name == expected for m in value.mentions)


def test_typed_role_is_not_replaced_by_a_new_technical_identity(extractor):
    value = extractor.extract(text_document('2 years experience as Project Manager.'),
                              document_id='role', input_context='REQUIREMENTS')
    assert any(m.canonical_name == 'Project Manager' and m.entity_type == 'ROLE' for m in value.mentions)
