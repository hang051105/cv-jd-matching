"""Curated release regressions using actual snapshots, not a CV/JD gold benchmark."""
import asyncio
import json
from datetime import date
from pathlib import Path

import pytest

from app.domain.document import ParsedDocument, DocumentBlock
from app.domain.scoring import ScoringConfig
from app.services.taxonomy_service import TaxonomyService, TaxonomyGraph
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from data_pipeline.taxonomy_release_validation import validate_artifact
from .conftest import mention, jd_of, cv_of

ROOT = Path(__file__).resolve().parents[3]


def load(version):
    artifact = json.loads((ROOT / f'data/taxonomy_runtime/taxonomy_v{version}.json').read_text(encoding='utf-8'))
    rows = validate_artifact(artifact)
    class Repository:
        async def get_version(self, requested):
            return dict(version=requested, status='PUBLISHED', runtime_hash=artifact['runtime_hash'])
        async def verify(self, metadata):
            return rows
    taxonomy = TaxonomyService(Repository())
    asyncio.run(taxonomy.refresh(version))
    return taxonomy


@pytest.fixture(scope='module', params=['3.2.0', '3.3.0'])
def release(request):
    return load(request.param)


def document(text):
    blocks, offset = [], 0
    for i, line in enumerate(text.splitlines(keepends=True)):
        blocks.append(DocumentBlock(id=f'b{i}', text=line, start=offset, end=offset + len(line), page=1))
        offset += len(line)
    return ParsedDocument(canonical_text=text, raw_text=text, blocks=blocks, parsing_method='TEXT')


@pytest.mark.parametrize('version,sentence,expected,forbidden', [
    ('3.1.0', 'CI pipeline', None, 'CodeIgniter'),
    ('3.1.0', 'CodeIgniter (CI)', 'CodeIgniter', None),
    ('3.2.0', 'CI pipeline', 'Continuous Integration', 'CodeIgniter'),
    ('3.2.0', 'Continuous Integration (CI)', 'Continuous Integration', 'CI/CD'),
    ('3.2.0', 'CodeIgniter (CI)', 'CodeIgniter', 'Continuous Integration'),
    ('3.2.0', 'CI', None, 'Continuous Integration'),
    ('3.2.0', 'CI/CD pipeline', 'CI/CD', 'CodeIgniter'),
])
@pytest.mark.parametrize('kind', ['CV', 'JD'])
def test_ci_context_in_both_extractors(version, sentence, expected, forbidden, kind):
    service = load(version)
    extractor = CVExtractor(service) if kind == 'CV' else JDExtractor(service)
    result = extractor.extract(document(('Skills\n' if kind == 'CV' else 'Requirements\n') + sentence), document_id=kind)
    names = {m.canonical_name for m in result.mentions if m.canonical_name}
    if expected:
        assert expected in names
    if forbidden:
        assert forbidden not in names


@pytest.mark.parametrize('candidate,required', [
    ('Python', 'Java'), ('Java', 'Python'), ('C#', 'C++'), ('C', 'C#'),
    ('FastAPI', 'Laravel'), ('Docker', 'Jenkins'), ('Google Drive', 'Microsoft Office'),
    ('Continuous Integration', 'CodeIgniter'), ('.NET', '.NET 6'),
])
def test_specific_skills_are_not_fully_satisfied_by_related_or_grouped_skills(release, candidate, required):
    cv = cv_of(mention(candidate, assertion='USED', concept=release.lookup(candidate, 'TECHNICAL_SKILL')['concept_id']))
    jd = jd_of(mention(required, concept=release.lookup(required, 'TECHNICAL_SKILL')['concept_id']))
    cv.taxonomy_version = jd.taxonomy_version = release.version
    draft = MatchingEngine(release).match(jd, cv, reference_date=date(2026, 10, 8))
    assert draft.requirement_matches[0].status != 'SATISFIED'
    assert draft.audit['clause:clause'].primary_equivalent is not True
    score = ScoringEngine().score(draft, ScoringConfig(), config_version='readiness-fixed-config', jd_metadata=jd)
    value = score.requirement_scores[0].score
    # Caps come from ScoringConfig (user approval 20/11/2026: direct related 0.50,
    # same group 0.25), not from the superseded 0.20/0.05 constants.
    weights = ScoringConfig().concept_weights
    assert value is not None and value <= weights.direct_related_specific
    if draft.audit['clause:clause'].taxonomy_relation_type == 'SAME_GROUP':
        assert value <= weights.same_group_specific


@pytest.mark.parametrize('left_kind,left,right_kind,right', [
    ('CERTIFICATION', 'IELTS', 'LANGUAGE', 'tiếng Anh'),
    ('ROLE', 'Business Analyst', 'TECHNICAL_SKILL', 'Business Analysis'),
    ('MAJOR', 'Kỹ thuật phần mềm', 'TECHNICAL_SKILL', 'Software Engineering'),
    ('MAJOR', 'Công nghệ thông tin', 'INDUSTRY', 'Công nghệ thông tin'),
])
def test_cross_type_is_direct_evidence_only(release, left_kind, left, right_kind, right):
    a, b = release.lookup(left, left_kind), release.lookup(right, right_kind)
    graph = TaxonomyGraph(release.by_id)
    for source, target in [(a, b), (b, a)]:
        evidence = graph.direct_evidence(source['concept_id'], target['concept_id'])
        assert evidence and evidence['evidence_only'] and not evidence['equivalent']
        assert not evidence['authorizes_requirement_satisfaction']
        assert graph.resolve(source['concept_id'], target['concept_id']) is None


def test_role_groups_are_scoped_and_related_paths_are_not_transitive(release):
    assert not release.concepts_in_group('BUSINESS_ANALYST', 'ROLE')
    assert release.concepts_in_group('ROLE_BUSINESS_ANALYST', 'ROLE')
    assert release.lookup('Chef', 'ROLE')['concept_id'] != release.lookup('Chef', 'TECHNICAL_SKILL')['concept_id']
    ids = [release.lookup(name, 'TECHNICAL_SKILL')['concept_id'] for name in ['C', 'C#', 'C++']]
    assert len(set(ids)) == 3
    graph = TaxonomyGraph(release.by_id)
    python, java, programming = [release.lookup(name, 'TECHNICAL_SKILL')['concept_id'] for name in ['Python', 'Java', 'Programming']]
    assert graph.direct_evidence(python, programming)
    assert graph.direct_evidence(programming, python)
    assert graph.direct_evidence(python, java) is None
    assert graph.resolve(python, java) is None


def test_exact_skill_and_version_direction_preserved(release):
    child, parent = [release.lookup(name, 'TECHNICAL_SKILL')['concept_id'] for name in ['HTML5', 'HTML']]
    graph = TaxonomyGraph(release.by_id)
    assert graph.resolve(child, parent)['direction'] == 'NARROWER'
    assert graph.resolve(parent, child)['direction'] == 'BROADER'
    cv = cv_of(mention('Python', assertion='USED', concept=release.lookup('Python', 'TECHNICAL_SKILL')['concept_id']))
    jd = jd_of(mention('Python', concept=release.lookup('Python', 'TECHNICAL_SKILL')['concept_id']))
    cv.taxonomy_version = jd.taxonomy_version = release.version
    draft = MatchingEngine(release).match(jd, cv, reference_date=date(2026, 10, 8))
    assert draft.requirement_matches[0].status == 'SATISFIED'


@pytest.mark.parametrize('context,expected', [('CI', None), ('CI pipeline', 'Continuous Integration'),
                                            ('CodeIgniter (CI)', None)])
def test_upgrade_normalization_keeps_ci_context_guard(release, context, expected):
    from app.services.processing.normalization import normalize_mentions
    from app.domain.evidence import Evidence
    a = context.rfind('CI')
    original = mention('CI', assertion='STATED', offset=a, method='UNRESOLVED', concept='unknown')
    # Regression: a wrong old CodeIgniter label must not survive by assumption.
    original.canonical_name = 'CodeIgniter'
    evidence = Evidence(document_id='cv', start=0, end=len(context), text=context)
    result = normalize_mentions([original], release, contexts={original.id: [evidence]})[0]
    assert result.canonical_name == expected
    assert original.canonical_name == 'CodeIgniter'


def test_upgrade_explicit_recruiter_selection_still_resolves_ci(release):
    from app.services.processing.normalization import normalize_mentions
    original = mention('CI', assertion='STATED', method='UNRESOLVED', concept='unknown')
    selected = release.lookup('Continuous Integration', 'TECHNICAL_SKILL')['concept_id']
    result = normalize_mentions([original], release, selections={original.id: selected})[0]
    assert result.concept_id == selected and result.normalization_method == 'RECRUITER_SELECTED'



@pytest.mark.parametrize('sentence,root', [
    ('Yêu cầu biết ít nhất một công nghệ backend.', 'Backend Development'),
    ('At least one backend framework', 'Backend Development'),
    ('Yêu cầu một framework backend.', 'Backend Development'),
    ('Any frontend technology', 'Frontend Development'),
    ('One programming language', 'Programming'),
])
def test_explicit_group_requirement_is_extracted_locally(release, sentence, root):
    result = JDExtractor(release).extract(document('Requirements\n' + sentence), document_id='jd')
    mids = {m.id for m in result.mentions if m.canonical_name == root}
    assert mids
    assert all(a.qualifier == 'GENERIC_CAPABILITY' for a in result.requirement_atoms if mids.intersection(a.mention_ids))


def test_generic_backend_cue_does_not_change_named_python_qualifier(release):
    result = JDExtractor(release).extract(document('Requirements\nYêu cầu Python và ít nhất một công nghệ backend.'), document_id='jd')
    mentions = {m.id:m for m in result.mentions}
    qualifiers = {mentions[a.mention_ids[0]].canonical_name:a.qualifier.value for a in result.requirement_atoms}
    assert qualifiers['Python'] == 'NORMAL'
    assert qualifiers['Backend Development'] == 'GENERIC_CAPABILITY'


@pytest.mark.parametrize('root,skill,assertion,local,status,factor', [
    ('Backend Development', 'FastAPI', 'USED', True, 'SATISFIED', 1),
    ('Backend Development', 'Spring Framework', 'STATED', True, 'SATISFIED', .85),
    ('Backend Development', 'FastAPI', 'LEARNING', True, 'PARTIAL', .4),
    ('Backend Development', 'FastAPI', 'NEGATED', True, 'MISSING', 0),
    ('Backend Development', 'FastAPI', 'USED', False, 'UNKNOWN', None),
    ('Backend Development', 'React', 'STATED', True, 'MISSING', 0),
    ('Backend Development', 'Software Engineering', 'STATED', True, 'MISSING', 0),
    ('Frontend Development', 'React', 'USED', True, 'SATISFIED', 1),
    ('Programming', 'Java', 'USED', True, 'SATISFIED', 1),
])
def test_explicit_group_membership_is_full_category_credit_not_equivalence(release, root, skill, assertion, local, status, factor):
    cv = cv_of(mention(skill, assertion=assertion, concept=release.lookup(skill, 'TECHNICAL_SKILL')['concept_id']), link_used=local)
    jd = jd_of(mention(root, concept=release.lookup(root, 'TECHNICAL_SKILL')['concept_id']), qualifier='GENERIC_CAPABILITY')
    # Same resolved state produced by the existing normalization workflow.
    jd.requirement_atoms[0].resolution_status = 'RESOLVED'
    cv.taxonomy_version = jd.taxonomy_version = release.version
    draft = MatchingEngine(release).match(jd, cv, reference_date=date(2026, 10, 8))
    assert draft.requirement_matches[0].status == status
    audit = draft.audit['clause:clause']
    assert audit.primary_equivalent is not True
    score = ScoringEngine().score(draft, ScoringConfig(), config_version='group-policy-test', jd_metadata=jd)
    value = score.requirement_scores[0].score
    assert value is None if factor is None else float(value) == pytest.approx(factor)
    if status == 'SATISFIED':
        assert audit.taxonomy_relation_type == 'GROUP_MEMBERSHIP'
        assert audit.taxonomy_relation_path == []


# User approval 20/11/2026: Java (same group) 0.25, Django (direct related) 0.50.
@pytest.mark.parametrize('skill,cap_field', [('Java', 'same_group_specific'), ('Django', 'direct_related_specific')])
def test_named_python_related_credit_is_small_and_never_satisfied(release, skill, cap_field):
    expected_cap = getattr(ScoringConfig().concept_weights, cap_field)
    cv = cv_of(mention(skill, assertion='USED', concept=release.lookup(skill, 'TECHNICAL_SKILL')['concept_id']))
    jd = jd_of(mention('Python', concept=release.lookup('Python', 'TECHNICAL_SKILL')['concept_id']))
    cv.taxonomy_version = jd.taxonomy_version = release.version
    draft = MatchingEngine(release).match(jd, cv, reference_date=date(2026, 10, 8))
    assert draft.requirement_matches[0].status == 'PARTIAL'
    score = ScoringEngine().score(draft, ScoringConfig(), config_version='named-policy-test', jd_metadata=jd)
    assert float(score.requirement_scores[0].score) == pytest.approx(expected_cap)
