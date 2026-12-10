"""Production reference boundaries and insert-only seed; no network or Mongo."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest
from pymongo.errors import DuplicateKeyError

from app.domain.requirement import NumericConstraint
from app.models.language_conversion import LanguageConversionTable
from app.services.matching.language import LanguageTable
from scripts.seed_language_conversion import (
    DEFAULT_ARTIFACT, LanguageArtifactV1, SeedConflict, load_artifact, seed_artifact,
)


@pytest.mark.parametrize('score,cefr', [
    (4, 'B1'), (5, 'B1'), (5.5, 'B2'), (6.5, 'B2'),
    (7, 'C1'), (8, 'C1'), (8.5, 'C2'), (9, 'C2'),
    (3.5, None), (5.25, None), (9.5, None),
])
def test_ielts_overall_production_boundaries(score, cefr):
    table = LanguageTable(load_artifact())
    assert table.convert('IELTS_OVERALL', score) == cefr
    if cefr is None:
        status, _ = table.compare('IELTS_OVERALL', score, 'IELTS_OVERALL', NumericConstraint(comparator='GTE', value=4))
        assert status == 'UNKNOWN'


@pytest.mark.parametrize('score,cefr', [
    (120, 'A1'), (224, 'A1'), (225, 'A2'), (549, 'A2'),
    (550, 'B1'), (784, 'B1'), (785, 'B2'), (944, 'B2'),
    (945, 'C1'), (990, 'C1'), (119, None), (0, None), (995, None),
])
def test_toeic_total_production_boundaries(score, cefr):
    # Numeric interval tests deliberately do not invent score-increment rules.
    table = LanguageTable(load_artifact())
    assert table.convert('TOEIC_LISTENING_READING_TOTAL', score) == cefr
    if cefr is None:
        status, _ = table.compare('TOEIC_LISTENING_READING_TOTAL', score, 'IELTS_OVERALL', NumericConstraint(comparator='GTE', value=6))
        assert status == 'UNKNOWN'


# 17/11/2026: the user approved generic 'IELTS'/'TOEIC' as their single table scale
# (LANGUAGE_TEST_NAME_SCALE_V1); section scales and other tests stay unsupported.
@pytest.mark.parametrize('name', ['TOEFL', 'PTE', 'IELTS_LISTENING', 'TOEIC_SPEAKING'])
def test_unsupported_and_unapproved_alias_names_do_not_convert(name):
    table = LanguageTable(load_artifact())
    assert table.convert(name, 800) is None
    status, _ = table.compare(name, 800, 'IELTS_OVERALL', NumericConstraint(comparator='GTE', value=6))
    assert status == 'UNKNOWN'


def test_exact_scope_reference_and_version_provenance():
    artifact = load_artifact()
    assert artifact.version == '1.0.0' and artifact.status == 'PUBLISHED'
    assert len(artifact.mappings) == 9
    assert {m.test_name for m in artifact.mappings} == {'IELTS_OVERALL', 'TOEIC_LISTENING_READING_TOTAL'}
    assert artifact.provenance['toeic']['total_minimum_estimates']['A2'] == 225
    assert len(artifact.references) == 3 and 'unit test fixture' not in artifact.source
    table = LanguageTable(artifact)
    status, detail = table.compare('TOEIC_LISTENING_READING_TOTAL', 800, 'IELTS_OVERALL', NumericConstraint(comparator='GTE', value=6))
    assert status == 'SATISFIED' and detail['conversion_version'] == '1.0.0'
    assert detail['candidate_cefr'] == detail['required_cefr'] == 'B2'
    assert table.data['provenance'] == artifact.provenance


@pytest.mark.parametrize('case', ['overlap', 'inclusive_touch', 'reversed', 'out_of_scale', 'empty_point', 'toeic_c2', 'wrong_name', 'nonfinite'])
def test_invalid_ranges_fail_before_seed(case):
    data = load_artifact().model_dump(mode='json')
    if case == 'overlap':
        data['mappings'][0]['max_score'] = 6
    elif case == 'inclusive_touch':
        data['mappings'][4]['max_inclusive'] = True
    elif case == 'reversed':
        data['mappings'][0]['max_score'] = 3
    elif case == 'out_of_scale':
        data['mappings'][0]['min_score'] = 3.5
    elif case == 'empty_point':
        data['mappings'][0].update(max_score=4, max_inclusive=False)
    elif case == 'toeic_c2':
        data['mappings'][-1]['cefr_level'] = 'C2'
    elif case == 'wrong_name':
        data['mappings'][0]['test_name'] = 'IELTS'
    else:
        data['mappings'][0]['max_score'] = float('inf')
    with pytest.raises(ValueError):
        LanguageArtifactV1.model_validate(data)


class Cursor(list):
    def limit(self, limit):
        return Cursor(self[:limit])


class Collection:
    """Only find and insert exist: update/replace/index/delete would fail tests."""
    def __init__(self, rows=()):
        self.rows = deepcopy(list(rows))
        self.inserts = 0

    def find(self, query):
        return Cursor(deepcopy([row for row in self.rows if row['version'] == query['version']]))

    def insert_one(self, doc):
        if any(row.get('_id') == doc['_id'] for row in self.rows):
            raise DuplicateKeyError('existing id')
        self.inserts += 1
        self.rows.append(deepcopy(doc))


def test_seed_idempotent_published_content_and_file_immutable():
    raw = DEFAULT_ARTIFACT.read_bytes()
    artifact = load_artifact()
    collection = Collection()
    assert seed_artifact(collection, artifact) == 'INSERTED'
    previous = deepcopy(collection.rows)
    assert seed_artifact(collection, artifact) == 'NO_OP'
    assert collection.inserts == 1 and collection.rows == previous
    assert collection.rows[0]['provenance'] == artifact.provenance
    assert collection.rows[0]['created_at'].tzinfo is not None
    assert DEFAULT_ARTIFACT.read_bytes() == raw


@pytest.mark.parametrize('field,value', [('source', 'different'), ('status', 'DRAFT'), ('references', []), ('mappings', [])])
def test_existing_different_content_is_rejected_without_any_write(field, value):
    doc = load_artifact().model_dump(mode='json')
    doc[field] = value
    collection = Collection([doc])
    before = deepcopy(collection.rows)
    with pytest.raises(SeedConflict, match='different content'):
        seed_artifact(collection, load_artifact())
    assert collection.inserts == 0 and collection.rows == before


def test_duplicate_version_corruption_rejected():
    doc = load_artifact().model_dump(mode='json')
    collection = Collection([doc, doc])
    with pytest.raises(SeedConflict, match='Multiple'):
        seed_artifact(collection, load_artifact())
    assert not collection.inserts


def test_concurrent_identical_seed_is_no_op_on_duplicate_id():
    class RacingCollection(Collection):
        def insert_one(self, document):
            self.rows.append(deepcopy(document))  # another seed won the insert
            raise DuplicateKeyError('concurrent seed')
    collection = RacingCollection()
    assert seed_artifact(collection, load_artifact()) == 'NO_OP'
    assert len(collection.rows) == 1


def test_existing_other_versions_are_untouched():
    other = {'version': 'older-version', 'status': 'PUBLISHED'}
    collection = Collection([other])
    seed_artifact(collection, load_artifact())
    assert collection.rows[0] == other and len(collection.rows) == 2


def test_seed_document_matches_existing_beanie_schema(offline_documents):
    collection = Collection()
    seed_artifact(collection, load_artifact())
    model = LanguageConversionTable.model_validate(collection.rows[0])
    assert model.version == '1.0.0' and model.status == 'PUBLISHED'
    assert len(model.mappings) == 9


def test_json_duplicate_keys_rejected(tmp_path):
    path = tmp_path / 'invalid.json'
    path.write_text('{"version":"1.0.0","version":"other"}', encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate JSON key'):
        load_artifact(path)
