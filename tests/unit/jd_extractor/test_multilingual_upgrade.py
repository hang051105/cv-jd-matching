import pytest
from app.services.jd_extractor import JDExtractor
from app.domain.document import ParsedDocument


def leaves(node):
    return {node.atom_id} if node.type == 'ATOM' else {aid for child in node.children for aid in leaves(child)}


def test_years_are_not_a_technology_count(extract):
    result = extract('Yêu cầu\nÍt nhất 3 năm kinh nghiệm với các công nghệ (Python, SQL, Go)')
    used = set().union(*(leaves(c.expression) for c in result.requirement_clauses))
    assert {a.id for a in result.requirement_atoms} <= used
    # P-JD: explicit technology-bound years are deferred skill duration,
    # never interchangeable with unscoped career experience.
    assert not any(a.experience_constraint for a in result.requirement_atoms)
    assert sum(a.skill_duration is not None and a.skill_duration.value == 3 for a in result.requirement_atoms) == 3
    assert result.requirement_clauses[0].expression.type != 'AT_LEAST_N'


@pytest.mark.parametrize('text', ['Có kinh nghiệm Python, nebulaforge', 'NebulaForge, Python',
    'Có kinh nghiệm với nebulaforge', 'Hiểu biết về nebulaforge', 'Am hiểu nebulaforge'])
def test_unknown_names_keep_their_boundaries(extract, text):
    result = extract('Yêu cầu\n' + text)
    unknown = next(m for m in result.mentions if m.surface.casefold() == 'nebulaforge')
    assert unknown.concept_id is None
    assert unknown.evidence.text == unknown.surface


def test_explicit_duration_is_not_reinterpreted(extract):
    inferred = extract('Yêu cầu\n2 năm kinh nghiệm')
    duration = inferred.requirement_atoms[0].experience_constraint.duration
    assert duration.comparator == 'GTE' and duration.comparator_inferred
    assert any(i.message.startswith('COMPARATOR_INFERRED:') for i in inferred.review_items)
    explicit = extract('Yêu cầu\nChính xác 2 năm kinh nghiệm')
    assert explicit.requirement_atoms[0].experience_constraint.duration.comparator == 'EQ'
    assert not explicit.requirement_atoms[0].experience_constraint.duration.comparator_inferred


def test_editorial_abbreviation_is_not_a_technology(extract):
    result = extract('Yêu cầu\nCó kinh nghiệm với công nghệ (e.g. Python, SQL)')
    assert 'e.g' not in {m.surface for m in result.mentions}


def test_missing_heading_is_visible(extract):
    result = extract('An unfamiliar introduction\nSome text')
    assert any(i.message.startswith('NO_REQUIREMENT_SECTION_DETECTED:') for i in result.review_items)


def test_suggestions_do_not_select_a_jd_concept(taxonomy):
    class Provider:
        model_name = 'fixture'
        def rank_texts(self, query, labels, *, cache_key):
            return [.9 if label == 'Python' else .1 for label in labels]
    result = JDExtractor(taxonomy, semantic=Provider()).extract(
        ParsedDocument(canonical_text='Yêu cầu\nSử dụng nebulaforge', parsing_method='TEXT'), document_id='jd')
    mention = result.mentions[0]
    assert mention.concept_id is None and mention.normalization_method == 'UNRESOLVED'
    assert mention.semantic_suggestions == []


def test_cv_enrichment_is_automatic_and_does_not_change_assertions(taxonomy):
    from app.services.cv_extractor import CVExtractor
    class Provider:
        model_name = 'fixture'
        def rank_texts(self, query, labels, *, cache_key):
            return [.9 if label == 'Python' else .1 for label in labels]
    result = CVExtractor(taxonomy, semantic=Provider()).extract(
        ParsedDocument(canonical_text='Skills\nnebulaforge',parsing_method='TEXT'),document_id='cv')
    mention = result.mentions[0]
    assert mention.semantic_suggestions == []
    assert mention.assertion == 'STATED' and mention.concept_id is None
    assert not any(item.mandatory for item in result.review_items)


def test_clear_translation_does_not_pad_suggestions_with_distant_concepts(taxonomy):
    from app.services.semantic.suggestions import ConceptSuggestions
    from app.domain.entity import EntityMention
    class Provider:
        model_name = 'fixture'
        def rank_texts(self, query, labels, *, cache_key):
            return [.91 if label == 'Communication' else .56 for label in labels]
    mention = EntityMention(id='m',entity_type='TECHNICAL_SKILL',surface='giao tiếp',
        normalization_method='UNRESOLVED',evidence=dict(document_id='jd',text='giao tiếp',start=0,end=9))
    ConceptSuggestions(taxonomy,Provider()).enrich([mention])
    assert [s.canonical for s in mention.semantic_suggestions] == ['Communication']
    assert mention.entity_type == 'TECHNICAL_SKILL' and mention.concept_id is None
