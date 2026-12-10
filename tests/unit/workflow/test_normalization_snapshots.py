import asyncio
import pytest
from copy import deepcopy
from types import SimpleNamespace
from bson import ObjectId
from app.services.processing.normalization import NormalizationSnapshots, normalize_mentions
from app.domain.entity import CandidateMention
from app.domain.evidence import Evidence
from tests.unit.repositories.test_taxonomy_release_repository import Collection


def test_unique_typed_initials_survive_matching_normalization():
    from app.domain.entity import EntityMention
    concept = dict(concept_id='it-major', canonical='Công nghệ thông tin', entity_type='MAJOR')
    class Taxonomy:
        by_id = {'it-major': concept}
        def lookup(self, surface, kind):
            return None
    raw = EntityMention(id='m',entity_type='MAJOR',surface='CNTT',concept_id='it-major',
        normalization_method='ALIAS',evidence=Evidence(document_id='jd',text='CNTT',start=0,end=4))
    normalized = normalize_mentions([raw], Taxonomy())[0]
    assert normalized.concept_id == 'it-major'
    assert normalized.canonical_name == 'Công nghệ thông tin'
    assert normalized.normalization_method == 'ALIAS'
    assert normalized.surface == 'CNTT'


def test_colliding_initials_are_not_guessed():
    from app.domain.entity import EntityMention
    class Taxonomy:
        by_id = {name:dict(concept_id=name,canonical=name,entity_type='MAJOR') for name in ('Công nghệ thông tin','Công nghệ truyền thông')}
        def lookup(self, surface, kind):
            return None
    raw = EntityMention(id='m',entity_type='MAJOR',surface='CNTT',normalization_method='UNRESOLVED',
        evidence=Evidence(document_id='jd',text='CNTT',start=0,end=4))
    assert normalize_mentions([raw], Taxonomy())[0].concept_id is None


class StoredCollection(Collection):
    async def insert_one(self, row):
        row['_id'] = ObjectId()
        await super().insert_one(row)


def test_normalization_cached_preserves_raw_fact_and_surface():
    async def run():
        raw = CandidateMention(id='role', entity_type='ROLE', surface='Nhân viên kinh doanh',
            normalization_method='UNRESOLVED', assertion='USED',
            evidence=Evidence(document_id='cv', text='Nhân viên kinh doanh', start=0, end=20))
        calls = []
        class Taxonomy:
            def lookup(self, surface, kind):
                return dict(concept_id='sales', canonical='Sales Executive', entity_type='ROLE') if kind == 'ROLE' else None
        async def taxonomy(version):
            calls.append(version); return Taxonomy()
        class Source(SimpleNamespace):
            def model_copy(self, update):
                return SimpleNamespace(**(vars(self) | update))
        source = Source(id='raw-extraction', taxonomy_version='1.2.0', mentions=[raw],
            extractor_version='cv-2.4.0', employments=[{'company':'MML','start':2022,'end':2023}])
        original = deepcopy(vars(source))
        db = {'normalization_snapshots': StoredCollection()}
        snapshots = NormalizationSnapshots(db, SimpleNamespace(taxonomy=taxonomy))
        fresh, identifier = await snapshots.get('CV', source, '1.3.0')
        again, repeated = await snapshots.get('CV', source, '1.3.0')
        assert identifier == repeated and len(db['normalization_snapshots'].rows) == 1 and calls == ['1.3.0']
        assert fresh.mentions[0].concept_id == 'sales' and fresh.mentions[0].surface == raw.surface
        assert vars(source) == original and fresh.employments == source.employments
        assert fresh.mentions[0].evidence == raw.evidence and again.taxonomy_version == '1.3.0'
    asyncio.run(run())


@pytest.mark.parametrize('surface,context,expected', [
    ('LoRA', 'LLM fine-tuning with LoRA adapters', 'Low-Rank Adaptation (LoRA)'),
    ('LoRa', 'LoRa radio sensors and LoRaWAN', 'LoRa'),
    ('LoRA', 'LoRA adapters for IoT radio sensors', None),
    ('CSV', 'Data formats CSV JSON XML', 'Comma-Separated Values (CSV)'),
    ('CSV', 'GAMP pharmaceutical CSV validation', None),
    ('CSV', 'CSV\nJSON files', None),
    ('Espresso', 'Android UI tests with Espresso', 'Android Espresso'),
    ('Espresso', 'Espresso coffee for baristas', None),
    ('Tesseract', 'OCR engines Tesseract PaddleOCR', 'Tesseract OCR'),
    ('Tesseract', 'Render Tesseract hypercube geometry', None),
    ('IOS', 'Configure IOS on Cisco routers', 'Cisco IOS'),
    ('iOS', 'Develop iOS apps with Swift and Xcode', 'iOS'),
    ('IOS', 'IOS', None),
    ('IOS', 'IOS for Cisco routers and Apple mobile apps', None),
    ('IOS', 'IOS. Configure Cisco routers', None),
    ('IOS', 'IOS\nSwift mobile apps', None),
    *[(hook, f'React components use {hook}', f'React {hook}')
      for hook in ('useCallback', 'useContext', 'useEffect', 'useMemo', 'useReducer', 'useRef')],
    *[(hook, f'Preact components use {hook}', None)
      for hook in ('useCallback', 'useContext', 'useEffect', 'useMemo', 'useReducer', 'useRef')],
    *[(hook, f'React. Components use {hook}', None)
      for hook in ('useCallback', 'useContext', 'useEffect', 'useMemo', 'useReducer', 'useRef')],
])
def test_snapshot_uses_containing_fact_for_ambiguous_terms(surface, context, expected):
    from tests.unit.test_taxonomy_normalization import load, concept
    taxonomy = load([concept('LoRa', kind='TECHNICAL_SKILL'),
                     concept('Low-Rank Adaptation (LoRA)', kind='TECHNICAL_SKILL'),
                     concept('Comma-Separated Values (CSV)', ['CSV'], kind='TECHNICAL_SKILL'),
                     concept('Android Espresso', ['Espresso'], kind='TECHNICAL_SKILL'),
                     concept('Tesseract OCR', ['Tesseract'], kind='TECHNICAL_SKILL'),
                     concept('iOS', kind='TECHNICAL_SKILL'),
                     concept('Cisco IOS', kind='TECHNICAL_SKILL'),
                     *[concept(f'React {hook}', [hook], kind='TECHNICAL_SKILL')
                       for hook in ('useCallback', 'useContext', 'useEffect', 'useMemo', 'useReducer', 'useRef')]])

    async def run():
        start = context.index(surface)
        raw = CandidateMention(id='ambiguous', entity_type='TECHNICAL_SKILL', surface=surface,
            normalization_method='UNRESOLVED', assertion='STATED',
            evidence=Evidence(document_id='cv', text=surface, start=start, end=start + len(surface)))
        fact = SimpleNamespace(evidence=[Evidence(document_id='cv', text=context, start=0, end=len(context))])

        class Source(SimpleNamespace):
            def model_copy(self, update):
                return SimpleNamespace(**(vars(self) | update))

        async def pinned(version):
            assert version == taxonomy.version
            return taxonomy

        source = Source(id='raw-context', mentions=[raw], projects=[fact], extractor_version='test')
        original = deepcopy(vars(source))
        db = {'normalization_snapshots': StoredCollection()}
        snapshots = NormalizationSnapshots(db, SimpleNamespace(taxonomy=pinned))
        fresh, identifier = await snapshots.get('CV', source, taxonomy.version)
        cached, repeated = await snapshots.get('CV', source, taxonomy.version)
        assert fresh.mentions[0].canonical_name == expected
        assert cached.mentions[0].canonical_name == expected and identifier == repeated
        assert vars(source) == original
        assert fresh.mentions[0].evidence == raw.evidence

    asyncio.run(run())


def test_recruiter_selection_on_the_mention_survives_renormalization():
    # 20/11/2026 JD072: a manual review row stores the recruiter's concept on the
    # mention ('Data Engineering' -> Data Engineer). A new-taxonomy snapshot must keep it.
    from app.domain.entity import EntityMention
    concept = dict(concept_id='data-engineer', canonical='Data Engineer', entity_type='ROLE')

    class Taxonomy:
        by_id = {'data-engineer': concept}
        def lookup(self, surface, kind):
            return None
        def get_concept(self, concept_id):
            return self.by_id.get(concept_id)

    raw = EntityMention(id='m', entity_type='ROLE', surface='Data Engineering', concept_id='data-engineer',
        normalization_method='RECRUITER_SELECTED', evidence=Evidence(document_id='jd', text='Data Engineering', start=0, end=16))
    normalized = normalize_mentions([raw], Taxonomy())[0]
    assert normalized.concept_id == 'data-engineer'
    assert normalized.normalization_method == 'RECRUITER_SELECTED'
    gone = dict(Taxonomy.by_id)
    Taxonomy.by_id = {}
    assert normalize_mentions([raw], Taxonomy())[0].normalization_method == 'UNRESOLVED'  # concept removed: not invented
    Taxonomy.by_id = gone
