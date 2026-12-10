import asyncio
import copy
import pytest
from app.services.taxonomy_acronyms import parenthetical_acronym
from app.services.source_candidates import acronym_matches
from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.domain.document import ParsedDocument


def concept(name, identifier=None, aliases=()):
    return dict(concept_id=identifier or name, canonical=name, aliases=list(aliases),
                entity_type='TECHNICAL_SKILL', group=None)


def load(rows):
    class Repository:
        async def get_version(self, version):
            return dict(status='PUBLISHED', runtime_hash='test')
        async def verify(self, metadata):
            return rows
    service = TaxonomyService(Repository())
    asyncio.run(service.refresh('test'))
    return service


@pytest.mark.parametrize('label,expected', [
    ('Team Foundation Server (TFS)', 'TFS'),
    ('Common Table Expressions (CTEs)', 'CTEs'),
    ('Công nghệ thông tin (CNTT)', 'CNTT'),
    ('Some Product (OTHER)', None),
    ('Product (cloud)', None),
    ('Team Foundation Server', None),
])
def test_explicit_initials_only(label, expected):
    assert parenthetical_acronym(label) == expected


def test_acronym_helper_excludes_parenthetical_suffix():
    assert acronym_matches('TFS', 'Team Foundation Server (TFS)')
    assert not acronym_matches('TFST', 'Team Foundation Server (TFS)')


def test_index_provenance_and_no_source_mutation():
    rows = [concept('Team Foundation Server (TFS)')]
    original = copy.deepcopy(rows)
    service = load(rows)
    assert service.lookup('TFS', 'TECHNICAL_SKILL')['canonical'] == rows[0]['canonical']
    assert service.derived_alias_sources['TECHNICAL_SKILL', 'tfs']['policy'] == 'PARENTHETICAL_INITIALS_V1'
    assert rows == original


def test_ambiguous_initials_are_not_installed():
    service = load([concept('Alpha Beta (AB)'), concept('Another Business (AB)')])
    assert service.lookup('AB', 'TECHNICAL_SKILL') is None
    assert len(service.ambiguous_derived_aliases['TECHNICAL_SKILL', 'ab']) == 2


def test_reviewed_alias_is_preserved_on_derived_collision():
    service = load([concept('Existing Tool', aliases=['AB']), concept('Alpha Beta (AB)')])
    assert service.lookup('AB', 'TECHNICAL_SKILL')['canonical'] == 'Existing Tool'
    assert ('TECHNICAL_SKILL', 'ab') in service.ambiguous_derived_aliases


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Required Skills'), (CVExtractor, 'Skills')])
def test_shared_jd_cv_resolution_preserves_offsets(extractor, heading):
    service = load([concept('Team Foundation Server (TFS)'), concept('Agile')])
    text = heading + '\nExperience in TFS and Agile'
    result = extractor(service).extract(ParsedDocument(canonical_text=text, parsing_method='TEXT'), document_id='sample')
    mentions = [m for m in result.mentions if m.concept_id == 'Team Foundation Server (TFS)']
    assert mentions
    assert all(m.surface == 'TFS' and text[m.evidence.start:m.evidence.end] == 'TFS' for m in mentions)
    assert all(m.normalization_method == 'ALIAS' for m in mentions)
    assert not any(m.surface == 'experience in TFS' for m in result.mentions)
