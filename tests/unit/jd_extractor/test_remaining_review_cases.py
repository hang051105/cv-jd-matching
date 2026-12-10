"""REM-06/07: review-corpus regressions with synthetic, label-free taxonomy."""
import pytest
from app.services.jd_extractor import JDExtractor
from tests.unit.test_taxonomy_normalization import load, concept, document


def extract(text, extra=()):
    taxonomy = load([concept(name, kind=kind) for name, kind in [
        ('Communication', 'SOFT_SKILL'), ('Time Management','SOFT_SKILL'),
        ('Python','TECHNICAL_SKILL'), ('Linux','TECHNICAL_SKILL'),
        ('AIX','TECHNICAL_SKILL'), ('Splunk','TECHNICAL_SKILL'),
        ('Storage','TECHNICAL_SKILL'), ('CA','TECHNICAL_SKILL'),
        ('Healthcare','INDUSTRY'), ('Insurance','INDUSTRY'),
        ('JasperReports','TECHNICAL_SKILL'), *extra]])
    source = 'Requirements\n'+text
    return JDExtractor(taxonomy).extract(document(source), document_id='review-regression'), source


def active(result):
    return [c for c in result.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED')]


@pytest.mark.parametrize('label,explanation', [
    ('Communication Skills','Keen articulator to simplify complex information during client meetings and workforce coordination.'),
    ('Time Management Skills','Expertise in managing manifold tasks, priorities, and deadlines.'),
])
def test_text01_label_is_primary_explanation_is_evidence(label, explanation):
    result, source = extract(label+': '+explanation)
    expected = label.removesuffix(' Skills')
    assert any(m.surface == expected and m.entity_type == 'SOFT_SKILL' for m in result.mentions)
    assert not [m for m in result.mentions if m.entity_type == 'TECHNICAL_SKILL']
    assert len(active(result)) == 1
    assert any(explanation in ev.text for c in active(result) for ev in c.evidence)
    for mention in result.mentions:
        assert source[mention.evidence.start:mention.evidence.end] == mention.evidence.text


@pytest.mark.parametrize('text,tools,noise', [
    ('Strong proficiency and working knowledge in Linux and AIX operating systems', {'Linux','AIX'}, {'strong proficiency'}),
    ('Knowledge of various Python frameworks', {'Python'}, {'various'}),
    ('Experience with highly scalable Storage systems', {'Storage'}, {'highly'}),
])
def test_text02_modifiers_do_not_become_requirements(text,tools,noise):
    result,_ = extract(text)
    assert tools <= {m.surface for m in result.mentions}
    assert not noise & {m.surface.casefold() for m in result.mentions}
    assert active(result)


@pytest.mark.parametrize('text', [
    'Expert knowledge of working with Splunk, including legacy versions such as Splunk V5 and V6.',
    'Experience with Splunk V5/V6.',
])
def test_text03_product_versions_not_separate_skills(text):
    result,_ = extract(text)
    assert any(m.surface == 'Splunk' for m in result.mentions)
    assert not any(m.surface.casefold() in {'v5','v6','v5/v6'} for m in result.mentions)


def test_text04_location_ca_does_not_turn_into_tool_but_product_survives():
    location,_ = extract('Experience with Python in Foster City, CA.')
    product,_ = extract('Experience with CA software and Python.')
    assert not any(m.surface == 'CA' for m in location.mentions)
    assert any(m.surface == 'CA' and m.entity_type == 'TECHNICAL_SKILL' for m in product.mentions)
    assert all(any(m.surface == 'Python' for m in result.mentions) for result in (location,product))


def test_text05_communication_continuation_not_empty_criterion():
    result,_ = extract('Communication Skills; both verbal and written.\nPython')
    assert len(active(result)) == 2
    assert not any(c.expression.type == 'AMBIGUOUS' and not c.expression.children for c in active(result))
    assert any('both verbal and written' in ev.text for c in active(result) for ev in c.evidence)


@pytest.mark.parametrize('text', ['Full Time commitment', 'Full-time employment'])
def test_text06_work_arrangement_is_informational(text):
    result,_ = extract(text+'\nPython')
    arrangement = [c for c in result.requirement_clauses if any(text in ev.text for ev in c.evidence)]
    assert arrangement and all(c.requiredness == 'INFORMATIONAL' for c in arrangement)
    assert len(active(result)) == 1
    assert any(m.surface == 'Python' for m in result.mentions)


@pytest.mark.parametrize('text', ['Experience with Storage.]', 'Experience with Storage&nbsp;and Python'])
def test_text07_source_offsets_survive_punctuation_and_entities(text):
    result,source = extract(text)
    assert any(m.surface == 'Storage' for m in result.mentions)
    assert not any(']' in m.surface or '&nbsp' in m.surface for m in result.mentions)
    for mention in result.mentions:
        assert source[mention.evidence.start:mention.evidence.end] == mention.evidence.text


@pytest.mark.parametrize('capability', ['Integration', 'Development', 'Documentation'])
def test_text08_real_capability_is_not_blanket_removed(capability):
    result,_ = extract('Knowledge of '+capability)
    assert result.requirement_atoms
    assert any(capability.casefold() in m.surface.casefold() for m in result.mentions)
    assert any(capability.casefold() in ev.text.casefold() for a in result.requirement_atoms for ev in a.evidence)


@pytest.mark.parametrize('text,name', [
    ('Strong proficiency in Python and knowledgeable about Jaspersoft.', 'Jaspersoft'),
    ('Mastery of designing with ADX Studio', 'ADX Studio'),
    ('Firm knowledge in MSCRM, including the ability to customize applications', 'MSCRM'),
    ('Understanding and knowledge of Oracle','Oracle'),
])
def test_map01_unknown_product_preserved_without_invented_equivalence(text,name):
    result,_ = extract(text)
    mentions = [m for m in result.mentions if m.surface == name]
    assert mentions
    assert all(m.concept_id is None and m.normalization_method == 'UNRESOLVED' for m in mentions)
    assert any(r.source_id in {m.id for m in mentions} for r in result.review_items)
    assert not any(m.canonical_name == 'JasperReports' for m in mentions)


@pytest.mark.parametrize('industry', ['Healthcare','Insurance'])
def test_map02_domain_knowledge_requires_scope_instead_of_employment_inference(industry):
    result,_ = extract('Practical knowledge of '+industry+' industry')
    assert not result.requirement_atoms
    assert any(r.details.get('policy')=='DOMAIN_KNOWLEDGE_NOT_SCORED_V1' for r in result.review_items)
    assert not any(a.experience_constraint for a in result.requirement_atoms)


def test_map03_unspecified_degree_never_invents_bachelor():
    text='Degree or similar qualification in a relevant field such as Information Technology, Computer Science, or Engineering.'
    result,_ = extract(text)
    assert not any('bachelor' in (m.canonical_name or m.surface).casefold() for m in result.mentions)
    assert result.review_items
    assert any(text in ev.text for c in result.requirement_clauses for ev in c.evidence)


@pytest.mark.parametrize('text', ['Well versed in Testing methodologies and tools', 'Detail-driven in handling metrics.'])
def test_map04_unknown_scope_is_preserved_for_explicit_review(text):
    result,_ = extract(text)
    assert result.review_items
    assert any(text in ev.text for c in result.requirement_clauses for ev in c.evidence)
    assert any('UNRESOLVED' in r.message or 'UNEXPLAINED' in r.message or 'UNSUPPORTED' in r.message for r in result.review_items)
