import csv
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.hashing import file_sha256
from data_pipeline.taxonomy_mining import aggregate_proposals, build_near_clusters, run_taxonomy_mining
from data_pipeline.taxonomy_mining_rules import extract_record


@pytest.mark.parametrize('relation_type', ['RELATED_TO', 'SPECIALIZATION_OF', 'EQUIVALENT_TO'])
def test_reviewed_group_update_and_cross_entity_relation(tmp_path, relation_type):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import build_supplemental_taxonomy
    from data_pipeline.taxonomy_release_validation import concept_id, validate_concepts
    from app.services.taxonomy_service import TaxonomyGraph
    source = tmp_path / 'source' / 'BA'
    source.mkdir(parents=True)
    # Retained identities need no renewed lexical admission in a group-only review.
    (source / 'ba_skill.txt').write_text('Unrelated source term\n', encoding='utf-8')
    (source / 'ba_jd.txt').write_text('An unrelated source job.\n', encoding='utf-8')
    rows = validate_concepts([
        dict(concept_id=concept_id('CERTIFICATION', 'CCNA'), entity_type='CERTIFICATION',
             canonical='CCNA', aliases=[], group='CERT_NETWORK'),
        dict(concept_id=concept_id('TECHNICAL_SKILL', 'Networking'), entity_type='TECHNICAL_SKILL',
             canonical='Networking', aliases=['Computer Networking'], group='NETWORKING')])
    base = dict(version='3.0.0', status='VALIDATED', concept_count=2, alias_count=1,
                source_hash='0' * 64, runtime_hash=digest(rows), concepts=rows)
    base_path, review_path = tmp_path / 'base.json', tmp_path / 'review.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    review_path.write_text(json.dumps(dict(base_runtime_hash=base['runtime_hash'], changes=[
        dict(action='UPDATE', entity_type='TECHNICAL_SKILL', canonical='Networking',
             group='NETWORKING_PRACTICE', reason='Explicit primary function classification')], relations=[
        dict(entity_type='CERTIFICATION', source='CCNA', target_entity_type='TECHNICAL_SKILL',
             target='Networking', type=relation_type, reason='Certificate subject association')])), encoding='utf-8')
    args = source.parent, base_path, review_path, tmp_path / 'out', '3.1.0'
    if relation_type != 'RELATED_TO':
        with pytest.raises(PipelineError, match='same entity type'):
            build_supplemental_taxonomy(*args, progress=lambda _: None)
        return
    artifact = build_supplemental_taxonomy(*args, progress=lambda _: None)
    by_name = {r['canonical']: r for r in artifact['concepts']}
    assert by_name['Networking']['aliases'] == ['Computer Networking']
    assert by_name['Networking']['group'] == 'NETWORKING_PRACTICE'
    assert by_name['CCNA']['relations'] == [dict(type='RELATED_TO', target_concept_id=by_name['Networking']['concept_id'])]
    graph = TaxonomyGraph({r['concept_id']: r for r in artifact['concepts']})
    assert graph.resolve(by_name['CCNA']['concept_id'], by_name['Networking']['concept_id']) is None
    assert json.loads(base_path.read_text()) == base


def test_supplemental_release_is_evidence_backed_and_immutable(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import build_supplemental_taxonomy
    from data_pipeline.taxonomy_release_validation import concept_id, validate_artifact
    source = tmp_path / 'source' / 'BA'
    source.mkdir(parents=True)
    (source / 'ba_skill.txt').write_text('Puppet\nPerl\nUnseen Tool\n', encoding='utf-8')
    (source / 'ba_jd.txt').write_bytes(b'Requirements: Puppet\xa0and Perl.\nRequirements: Puppet\xa0and Perl.\n')
    (source / 'ba_jd_sentenses.txt').write_text('Unseen Tool', encoding='utf-8')
    concepts = [dict(concept_id=concept_id('TECHNICAL_SKILL', 'Python'), entity_type='TECHNICAL_SKILL',
                     canonical='Python', aliases=['Python (broken'], group=None)]
    base = dict(version='1.2.0', status='VALIDATED', concept_count=1, alias_count=1,
                source_hash='0'*64, runtime_hash=digest(concepts), concepts=concepts)
    base_path = tmp_path / 'base.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    decision_path = tmp_path / 'decisions.json'
    decisions = {'base_runtime_hash': base['runtime_hash'], 'changes': [
        dict(action='ADD', entity_type='TECHNICAL_SKILL', canonical=name, aliases=[], reason='Explicit review')
        for name in ('Puppet', 'Perl', 'Unseen Tool')]}
    decision_path.write_text(json.dumps(decisions), encoding='utf-8')
    out = tmp_path / 'out'
    args = (source.parent, base_path, decision_path, out, '1.3.0')
    first = build_supplemental_taxonomy(*args, progress=lambda _: None)
    assert len(validate_artifact(first)) == 3
    from data_pipeline.taxonomy_release_validation import validate_concepts
    assert validate_concepts(pq.read_table(out / 'taxonomy_runtime' / 'taxonomy_v1.3.0.parquet').to_pylist()) == first['concepts']
    assert all(c['group'] is None for c in first['concepts'])
    assert next(c for c in first['concepts'] if c['canonical'] == 'Python')['aliases'] == []
    summary = json.loads((out / 'taxonomy_nguyen_v1.3.0' / 'summary.json').read_text())
    assert summary['unsupported_decisions'] == 1
    assert summary['raw_evidence_units'] == 2 and summary['unique_evidence_units'] == 1
    assert summary['encoding_recovered_bytes'] == {'BA/ba_jd.txt': 2}
    release_summary = json.loads((out / 'taxonomy_runtime' / 'summary.json').read_text())
    assert release_summary['version'] == first['version']
    assert release_summary['runtime_hash'] == first['runtime_hash']
    assert build_supplemental_taxonomy(*args, progress=lambda _: None) == first
    assert json.loads(base_path.read_text()) == base
    decisions['changes'].append(dict(action='UPDATE', entity_type='TECHNICAL_SKILL', canonical='Python',
                                     group='LANGUAGE', reason='Changed content'))
    decision_path.write_text(json.dumps(decisions), encoding='utf-8')
    with pytest.raises(PipelineError, match='immutable'):
        build_supplemental_taxonomy(*args, progress=lambda _: None)


def test_supplemental_merge_preserves_survivor_aliases_and_redirects_edges(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import build_supplemental_taxonomy
    from data_pipeline.taxonomy_release_validation import concept_id
    source = tmp_path / 'source' / 'BA'
    source.mkdir(parents=True)
    (source / 'ba_skill.txt').write_text('Python\n', encoding='utf-8')
    (source / 'ba_jd.txt').write_text('Experience with Python.\n', encoding='utf-8')
    rows = [dict(concept_id=concept_id('TECHNICAL_SKILL', name), entity_type='TECHNICAL_SKILL',
                 canonical=name, aliases=[], group=None) for name in ('Python', 'Python Language', 'Tool')]
    rows[2]['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': rows[1]['concept_id']}]
    base = dict(version='1.0.0', status='VALIDATED', concept_count=3, alias_count=0,
                source_hash='0'*64, runtime_hash=digest(rows), concepts=rows)
    base_path, decisions_path = tmp_path / 'base.json', tmp_path / 'decisions.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    decisions_path.write_text(json.dumps(dict(base_runtime_hash=base['runtime_hash'], changes=[dict(
        action='MERGE', entity_type='TECHNICAL_SKILL', canonical='Python Language', target_canonical='Python',
        reason='Explicit identity review')])), encoding='utf-8')
    artifact = build_supplemental_taxonomy(source.parent, base_path, decisions_path, tmp_path / 'out', '2.0.0', progress=lambda _: None)
    by_name = {c['canonical']: c for c in artifact['concepts']}
    assert set(by_name) == {'Python', 'Tool'}
    assert by_name['Python']['concept_id'] == rows[0]['concept_id']
    assert by_name['Python']['aliases'] == ['Python Language']
    assert by_name['Tool']['relations'][0]['target_concept_id'] == rows[0]['concept_id']
    audit = json.loads((tmp_path / 'out/taxonomy_nguyen_v2.0.0/changes.json').read_text())
    assert audit['merged_concept_ids'] == {rows[1]['concept_id']: rows[0]['concept_id']}


def test_supplemental_atomic_skill_span_is_evidence_without_fake_vocabulary(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import build_supplemental_taxonomy
    from data_pipeline.taxonomy_release_validation import concept_id
    source = tmp_path / 'source' / 'BA'
    source.mkdir(parents=True)
    skill = 'Twig.js, NotActuallyReviewed, ParserNoise'
    (source / 'ba_skill.txt').write_text(skill + '\n', encoding='utf-8')
    (source / 'ba_jd.txt').write_text('Required: Twig.js and JDOnlyTool.\n', encoding='utf-8')
    row = dict(concept_id=concept_id('TECHNICAL_SKILL', 'Python'), entity_type='TECHNICAL_SKILL',
               canonical='Python', aliases=[], group=None)
    base = dict(version='1.0.0', status='VALIDATED', concept_count=1, alias_count=0,
                source_hash='0'*64, runtime_hash=digest([row]), concepts=[row])
    base_path, decisions_path = tmp_path / 'base.json', tmp_path / 'decisions.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    decisions_path.write_text(json.dumps(dict(base_runtime_hash=base['runtime_hash'], changes=[dict(
        action='ADD', entity_type='TECHNICAL_SKILL', canonical=name, aliases=[], reason='Reviewed named tool')
        for name in ('Twig.js', 'JDOnlyTool')])), encoding='utf-8')
    artifact = build_supplemental_taxonomy(source.parent, base_path, decisions_path, tmp_path / 'out', '2.0.0', progress=lambda _: None)
    assert {r['canonical'] for r in artifact['concepts']} == {'Python', 'Twig.js'}
    audit_dir = tmp_path / 'out/taxonomy_nguyen_v2.0.0'
    candidates = json.loads((audit_dir / 'candidates.json').read_text())
    assert [c['term'] for c in candidates] == [skill]
    changes = json.loads((audit_dir / 'changes.json').read_text())
    applied = next(r for r in changes['applied'] if r['canonical'] == 'Twig.js')
    span = applied['skill_evidence']['Twig.js'][0]
    assert span['context'][span['start']:span['end']] == span['surface'] == 'Twig.js'
    assert changes['unsupported'][0]['canonical'] == 'JDOnlyTool'


def test_supplemental_reviewed_skill_only_and_legacy_version_are_traceable(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import build_supplemental_taxonomy
    from data_pipeline.taxonomy_release_validation import concept_id
    source = tmp_path / 'source' / 'BA'
    source.mkdir(parents=True)
    long_skill = 'Composite source context ' * 6 + 'ReviewedTool'
    (source / 'ba_skill.txt').write_bytes(long_skill.encode('utf-8') + b'\xa0\nUnreviewedTool\n')
    (source / 'ba_jd.txt').write_text('Required: JDOnlyApproved and JDOnlyUnreviewed.\n', encoding='utf-8')
    row = dict(concept_id=concept_id('TECHNICAL_SKILL', 'Framework'), entity_type='TECHNICAL_SKILL',
               canonical='Framework', aliases=['Framework 2'], group=None)
    base = dict(version='1.0.0', status='VALIDATED', concept_count=1, alias_count=1,
                source_hash='0'*64, runtime_hash=digest([row]), concepts=[row])
    base_path, decision_path = tmp_path / 'base.json', tmp_path / 'decisions.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    changes = [dict(action='UPDATE', entity_type='TECHNICAL_SKILL', canonical='Framework',
                    remove_aliases=['Framework 2'], reason='Separate the narrower version'),
               dict(action='ADD', entity_type='TECHNICAL_SKILL', canonical='Framework 2', aliases=[],
                    reason='A specific version', base_alias_source=dict(canonical='Framework', alias='Framework 2',
                    reason='Reviewed decomposition of a base alias')),
               dict(action='ADD', entity_type='TECHNICAL_SKILL', canonical='ReviewedTool', aliases=[],
                    reason='Explicit semantic review', skill_only_reason='Reviewed literal skill-list term'),
               dict(action='ADD', entity_type='TECHNICAL_SKILL', canonical='UnreviewedTool', aliases=[],
                    reason='Default policy still requires JD corroboration'),
               dict(action='ADD', entity_type='TECHNICAL_SKILL', canonical='JDOnlyApproved', aliases=[],
                    reason='Individually reviewed original JD context', jd_only_reason='Explicit contextual review'),
               dict(action='ADD', entity_type='TECHNICAL_SKILL', canonical='JDOnlyUnreviewed', aliases=[],
                    reason='Default policy requires skill corroboration')]
    decision_path.write_text(json.dumps(dict(base_runtime_hash=base['runtime_hash'], changes=changes)), encoding='utf-8')
    artifact = build_supplemental_taxonomy(source.parent, base_path, decision_path, tmp_path / 'out', '2.0.0', progress=lambda _: None)
    assert {c['canonical'] for c in artifact['concepts']} == {'Framework', 'Framework 2', 'ReviewedTool', 'JDOnlyApproved'}
    assert next(c for c in artifact['concepts'] if c['canonical'] == 'Framework')['aliases'] == []
    audit = json.loads((tmp_path / 'out/taxonomy_nguyen_v2.0.0/changes.json').read_text())
    assert next(c for c in audit['applied'] if c['canonical'] == 'ReviewedTool')['skill_only_terms'] == ['ReviewedTool']
    assert next(c for c in audit['applied'] if c['canonical'] == 'Framework 2')['base_alias_source']['alias'] == 'Framework 2'
    assert next(c for c in audit['applied'] if c['canonical'] == 'JDOnlyApproved')['jd_only_terms'] == ['JDOnlyApproved']
    summary = json.loads((tmp_path / 'out/taxonomy_nguyen_v2.0.0/summary.json').read_text())
    assert summary['encoding_recovered_bytes'] == {'BA/ba_skill.txt': 1}
    candidates = json.loads((tmp_path / 'out/taxonomy_nguyen_v2.0.0/candidates.json').read_text())
    assert next(c for c in candidates if c['term'] == long_skill)['atomic_candidate_eligible'] is False
    assert {c['canonical'] for c in audit['unsupported']} == {'UnreviewedTool', 'JDOnlyUnreviewed'}
    changes[1]['base_alias_source']['alias'] = 'Invented Alias'
    decision_path.write_text(json.dumps(dict(base_runtime_hash=base['runtime_hash'], changes=changes)), encoding='utf-8')
    with pytest.raises(PipelineError, match='Base alias decomposition'):
        build_supplemental_taxonomy(source.parent, base_path, decision_path, tmp_path / 'invalid', '3.0.0', progress=lambda _: None)


def test_supplemental_canonical_correction_redirects_edges_without_ambiguous_alias(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import build_supplemental_taxonomy
    from data_pipeline.taxonomy_release_validation import concept_id
    source = tmp_path / 'source' / 'BA'
    source.mkdir(parents=True)
    (source / 'ba_skill.txt').write_text('Example\n', encoding='utf-8')
    (source / 'ba_jd.txt').write_text('Example\n', encoding='utf-8')
    rows = [dict(concept_id=concept_id('TECHNICAL_SKILL', name), entity_type='TECHNICAL_SKILL',
                 canonical=name, aliases=[], group=None) for name in ('Ambiguous', 'Dependent')]
    rows[1]['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': rows[0]['concept_id']}]
    base = dict(version='1.0.0', status='VALIDATED', concept_count=2, alias_count=0,
                source_hash='0'*64, runtime_hash=digest(rows), concepts=rows)
    base_path, decision_path = tmp_path / 'base.json', tmp_path / 'decisions.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    decision_path.write_text(json.dumps(dict(base_runtime_hash=base['runtime_hash'], changes=[dict(
        action='UPDATE', entity_type='TECHNICAL_SKILL', canonical='Ambiguous', canonical_name='Qualified Tool',
        canonical_review_reason='Source context identifies a qualified product; bare label is ambiguous',
        group='DEV_TOOL', reason='Canonical disambiguation')])), encoding='utf-8')
    artifact = build_supplemental_taxonomy(source.parent, base_path, decision_path, tmp_path / 'out', '2.0.0', progress=lambda _: None)
    corrected = next(c for c in artifact['concepts'] if c['canonical'] == 'Qualified Tool')
    assert corrected['concept_id'] == concept_id('TECHNICAL_SKILL', 'Qualified Tool')
    assert corrected['aliases'] == []
    assert next(c for c in artifact['concepts'] if c['canonical'] == 'Dependent')['relations'][0]['target_concept_id'] == corrected['concept_id']
    audit = json.loads((tmp_path / 'out/taxonomy_nguyen_v2.0.0/changes.json').read_text())
    assert audit['renamed_concept_ids'] == {rows[0]['concept_id']: corrected['concept_id']}
    assert json.loads(base_path.read_text()) == base


@pytest.mark.parametrize('damage', ['base_missing', 'final_missing', 'pending', 'alias_changed',
                                   'edge_changed', 'group_missing', 'candidate_missing', 'candidate_pending'])
def test_complete_review_blocks_missing_or_stale_decisions(damage):
    import copy
    from data_pipeline.taxonomy_mining import validate_supplemental_review
    row = dict(concept_id='python', canonical='Python', entity_type='TECHNICAL_SKILL',
               group='PROGRAMMING_LANGUAGE', aliases=['Python language'], relations=[])
    decisions = dict(require_complete_review=True,
        concept_reviews=[dict(concept_id='python', canonical='Python', entity_type='TECHNICAL_SKILL',
                              reason='Base concept reviewed')],
        runtime_concept_reviews=[dict(**row, status='APPROVED', relation_review_status='REVIEWED',
                                      reason='Language identity and classification reviewed')],
        group_registry={'PROGRAMMING_LANGUAGE': dict(definition='Programming languages', entity_types=['TECHNICAL_SKILL'])},
        candidate_reviews=[dict(term='Python', normalized_term='python', decision='COVERED',
                                 concept_ids=['python'], reason='Exact canonical')])
    base = {'concepts': [row]}
    validate_supplemental_review(decisions, base, [row], {'python'})
    broken = copy.deepcopy(decisions)
    if damage == 'base_missing': broken['concept_reviews'] = []
    elif damage == 'final_missing': broken['runtime_concept_reviews'] = []
    elif damage == 'pending': broken['runtime_concept_reviews'][0]['status'] = 'PENDING'
    elif damage == 'alias_changed': broken['runtime_concept_reviews'][0]['aliases'] = []
    elif damage == 'edge_changed': broken['runtime_concept_reviews'][0]['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': 'other'}]
    elif damage == 'group_missing': broken['group_registry'] = {}
    elif damage == 'candidate_missing': broken['candidate_reviews'] = []
    else: broken['candidate_reviews'][0]['decision'] = 'PENDING'
    with pytest.raises(PipelineError):
        validate_supplemental_review(broken, base, [row], {'python'})


def test_alias_transfer_requires_real_removed_source_alias(tmp_path):
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_mining import build_supplemental_taxonomy
    from data_pipeline.taxonomy_release_validation import concept_id
    source = tmp_path / 'source/BA'
    source.mkdir(parents=True)
    (source / 'ba_skill.txt').write_text('Unrelated\n', encoding='utf-8')
    rows = [dict(concept_id=concept_id('TECHNICAL_SKILL', name), entity_type='TECHNICAL_SKILL',
                 canonical=name, aliases=['Qualified alias'] if name == 'Original' else [], group=None)
            for name in ['Original', 'Correct Target']]
    from data_pipeline.taxonomy_release_validation import validate_concepts
    rows = validate_concepts(rows)
    base = dict(version='1.0.0', status='VALIDATED', concept_count=2, alias_count=1,
                source_hash='0' * 64, runtime_hash=digest(rows), concepts=rows)
    base_path, review_path = tmp_path / 'base.json', tmp_path / 'review.json'
    base_path.write_text(json.dumps(base), encoding='utf-8')
    decisions = dict(base_runtime_hash=base['runtime_hash'], changes=[
        dict(action='UPDATE', entity_type='TECHNICAL_SKILL', canonical='Original',
             remove_aliases=['Qualified alias'], reason='Alias belongs to another retained concept'),
        dict(action='UPDATE', entity_type='TECHNICAL_SKILL', canonical='Correct Target',
             aliases=['Qualified alias'], reason='Move the genuine prior alias')],
        alias_transfers=[dict(entity_type='TECHNICAL_SKILL', source='Original', target='Correct Target',
                             alias='Qualified alias', reason='Explicit semantic correction')])
    review_path.write_text(json.dumps(decisions), encoding='utf-8')
    artifact = build_supplemental_taxonomy(source.parent, base_path, review_path, tmp_path / 'out',
                                          '2.0.0', progress=lambda _: None)
    assert {r['canonical']: r['aliases'] for r in artifact['concepts']} == {
        'Original': [], 'Correct Target': ['Qualified alias']}
    decisions['changes'][0]['remove_aliases'] = []
    review_path.write_text(json.dumps(decisions), encoding='utf-8')
    with pytest.raises(PipelineError, match='removed from its original'):
        build_supplemental_taxonomy(source.parent, base_path, review_path, tmp_path / 'bad',
                                   '3.0.0', progress=lambda _: None)
    decisions['changes'][0]['remove_aliases'] = ['Qualified alias']
    decisions['alias_transfers'][0]['alias'] = 'Invented alias'
    review_path.write_text(json.dumps(decisions), encoding='utf-8')
    with pytest.raises(PipelineError, match='existing base alias'):
        build_supplemental_taxonomy(source.parent, base_path, review_path, tmp_path / 'bad',
                                   '3.0.0', progress=lambda _: None)


def test_complete_review_uses_shared_runtime_orthography_keys():
    from data_pipeline.taxonomy_mining import validate_supplemental_review
    decisions = dict(require_complete_review=True, concept_reviews=[], runtime_concept_reviews=[],
                     group_registry={}, candidate_reviews=[dict(
                         term='Kĩ năng', normalized_term='kỹ năng', decision='DECLINED_AMBIGUOUS',
                         concept_ids=[], reason='Generic skill wording has no approved atomic mapping.')])
    validate_supplemental_review(decisions, {'concepts': []}, [], {'kỹ năng'})
    decisions['candidate_reviews'][0]['normalized_term'] = 'kĩ năng'
    with pytest.raises(PipelineError, match='pending or inconsistent'):
        validate_supplemental_review(decisions, {'concepts': []}, [], {'kĩ năng'})


def _record(title="Senior Backend Developer", description=None, requirements=None):
    return {
        "job_id": "jd_a",
        "source_id": "it_job_posting",
        "source_row_index": 1,
        "source_record_id": None,
        "title_clean": title,
        "description_clean": description,
        "requirements_clean": requirements,
        "role_groups": ["BACKEND"],
    }


def _types(items):
    return {(item["suggested_entity_type"], item["surface"]) for item in items}


def test_it_job_posting_description_without_requirements_is_mined():
    row = _record(
        description=(
            "Job description\nBuild APIs for customers.\n"
            "Your skills and experience\n"
            "Experience with Java, Spring Boot, PostgreSQL and Docker.\n"
            "Why you'll love working here\nEnglish classes and free lunch."
        )
    )
    items = extract_record(row)
    values = _types(items)
    assert ("ROLE", "Backend Developer") in values
    for term in ("Java", "Spring Boot", "PostgreSQL", "Docker"):
        assert ("TECHNICAL_SKILL", term) in values
    assert ("LANGUAGE", "English") not in values  # benefits are blocked


def test_all_main_entity_types_and_offsets():
    requirements = (
        "Yêu cầu ứng viên\n"
        "Tốt nghiệp Đại học chuyên ngành Công nghệ thông tin.\n"
        "Tiếng Anh giao tiếp; TOEIC 700.\n"
        "Kỹ năng giao tiếp tốt.\n"
        "Kinh nghiệm trong lĩnh vực Banking."
    )
    row = _record(requirements=requirements)
    items = extract_record(row)
    values = _types(items)
    expected = {
        ("ROLE", "Backend Developer"),
        ("DEGREE", "Đại học"),
        ("MAJOR", "Công nghệ thông tin"),
        ("LANGUAGE", "Tiếng Anh"),
        ("CERTIFICATION", "TOEIC"),
        ("SOFT_SKILL", "Kỹ năng giao tiếp"),
        ("INDUSTRY", "Banking"),
    }
    assert expected <= values
    for item in items:
        text = row[item["field"]]
        assert text[item["start"]:item["end"]] == item["surface"]


def test_technical_punctuation_and_one_character_need_strong_context():
    row = _record(
        description="Technical Skills\nC++, C#, .NET, Node.js, CI/CD, R, C\nResponsibilities\nCoordinate reports for customers."
    )
    technical = {item["surface"] for item in extract_record(row) if item["suggested_entity_type"] == "TECHNICAL_SKILL"}
    assert {"C++", "C#", ".NET", "Node.js", "CI/CD", "R", "C"} <= technical
    ordinary = _record(description="Responsibilities\nPrepare R reports and C documents for customers.")
    ordinary_technical = {item["surface"] for item in extract_record(ordinary) if item["suggested_entity_type"] == "TECHNICAL_SKILL"}
    assert "R" not in ordinary_technical and "C" not in ordinary_technical


def test_duplicate_rules_same_span_do_not_double_count():
    row = _record(requirements="Experience with Spring Boot and PostgreSQL.")
    items = extract_record(row)
    spring = [item for item in items if item["surface"] == "Spring Boot" and item["suggested_entity_type"] == "TECHNICAL_SKILL"]
    assert len(spring) == 1
    assert spring[0]["rule_ids"] == ["TECH_CUE_EXPERIENCE", "TECH_KNOWN_TERM"]


def test_document_and_near_cluster_frequency_are_distinct():
    evidence = [
        {"suggested_entity_type": "TECHNICAL_SKILL", "normalized_term": "java", "surface": "Java",
         "job_id": "a", "source_id": "tinix", "role_groups": ["BACKEND"], "field": "requirements_clean", "section": "REQUIREMENTS"},
        {"suggested_entity_type": "TECHNICAL_SKILL", "normalized_term": "java", "surface": "JAVA",
         "job_id": "a", "source_id": "tinix", "role_groups": ["BACKEND"], "field": "description_clean", "section": "RESPONSIBILITIES"},
        {"suggested_entity_type": "TECHNICAL_SKILL", "normalized_term": "java", "surface": "Java",
         "job_id": "b", "source_id": "vietjobs", "role_groups": ["BACKEND"], "field": "requirements_clean", "section": "REQUIREMENTS"},
    ]
    roots, count = build_near_clusters(["a", "b", "c"], [{"job_id_a": "a", "job_id_b": "b"}])
    assert count == 2
    proposal = aggregate_proposals(evidence, roots)[0]
    assert proposal["occurrence_count"] == 3
    assert proposal["document_frequency"] == 2
    assert proposal["near_cluster_frequency"] == 1
    assert proposal["review_status"] == "PENDING"


def _write_phase4c_fixture(data):
    corpus = data / "corpus"
    corpus.mkdir(parents=True)
    rows = [
        {"job_id": "jd_a", "source_id": "it_job_posting", "source_row_index": 0, "source_record_id": None,
         "title_clean": "Backend Developer", "description_clean": "Your skills and experience\nExperience with Java and Spring Boot.",
         "requirements_clean": None, "role_groups": ["BACKEND"]},
        {"job_id": "jd_b", "source_id": "tinix", "source_row_index": 1, "source_record_id": 10,
         "title_clean": "Data Analyst", "description_clean": "Responsibilities\nBuild Power BI dashboards.",
         "requirements_clean": "Yêu cầu\nTiếng Anh giao tiếp.", "role_groups": ["DATA_ANALYST"]},
        {"job_id": "jd_c", "source_id": "vietjobs", "source_row_index": 2, "source_record_id": None,
         "title_clean": "Software Tester", "description_clean": "Technical Skills\nSelenium, Postman",
         "requirements_clean": "ISTQB là lợi thế.", "role_groups": ["QA_QC_TEST"]},
    ]
    schema = pa.schema([
        ("job_id", pa.string()), ("source_id", pa.string()), ("source_row_index", pa.int64()),
        ("source_record_id", pa.int64()), ("title_clean", pa.string()), ("description_clean", pa.string()),
        ("requirements_clean", pa.string()), ("role_groups", pa.list_(pa.string())),
    ])
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), corpus / "cleaned_jobs.parquet")
    near_schema = pa.schema([("job_id_a", pa.string()), ("job_id_b", pa.string()), ("similarity", pa.float64())])
    pq.write_table(pa.Table.from_pylist([{"job_id_a": "jd_a", "job_id_b": "jd_b", "similarity": 0.91}], schema=near_schema),
                   corpus / "near_duplicate_candidates.parquet")
    summary = {
        "status": "completed", "step": "phase4c", "unique_jobs_after_exact_dedup": 3,
        "near_duplicate_candidate_pairs": 1,
        "output_hashes": {
            "cleaned_jobs.parquet": file_sha256(corpus / "cleaned_jobs.parquet"),
            "near_duplicate_candidates.parquet": file_sha256(corpus / "near_duplicate_candidates.parquet"),
        },
    }
    (corpus / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return rows


def test_phase4d_runs_without_raw_data_and_exports_review(tmp_path):
    data = tmp_path / "data"
    source_rows = _write_phase4c_fixture(data)
    assert not (data / "raw").exists()
    summary = run_taxonomy_mining(data, expected_jobs=3)
    assert summary["status"] == "completed" and summary["input_jobs"] == 3
    assert summary["proposal_count"] > 0 and summary["evidence_count"] >= summary["proposal_count"]
    output = data / "taxonomy_mining"
    assert {p.name for p in output.iterdir()} == {"candidates.parquet", "evidence.parquet", "review.csv", "summary.json", "REPORT.md"}
    candidates = pq.read_table(output / "candidates.parquet").to_pylist()
    assert candidates and all(row["review_status"] == "PENDING" for row in candidates)
    evidence = pq.read_table(output / "evidence.parquet").to_pylist()
    source = {row["job_id"]: row for row in source_rows}
    for item in evidence:
        text = source[item["job_id"]][item["field"]]
        assert text[item["start"]:item["end"]] == item["surface"]
    with (output / "review.csv").open(encoding="utf-8-sig", newline="") as stream:
        review = list(csv.DictReader(stream))
    assert review and all(not any((row[field] or "").strip() for field in ("decision", "entity_type_confirmed", "canonical_name", "aliases", "group", "note")) for row in review)


def test_existing_human_review_is_never_overwritten(tmp_path):
    data = tmp_path / "data"
    _write_phase4c_fixture(data)
    destination = data / "taxonomy_mining"
    destination.mkdir()
    path = destination / "review.csv"
    path.write_text("proposal_id,decision,entity_type_confirmed,canonical_name,aliases,group,note\np1,ACCEPT,,,,,\n", encoding="utf-8")
    original = path.read_bytes()
    with pytest.raises(PipelineError, match="Human taxonomy review"):
        run_taxonomy_mining(data, expected_jobs=3)
    assert path.read_bytes() == original


def test_cli_mine_taxonomy_dispatch(monkeypatch, tmp_path):
    from data_pipeline import __main__ as cli
    from data_pipeline import taxonomy_mining

    calls = []
    monkeypatch.setattr(taxonomy_mining, "run_taxonomy_mining", lambda *args, **kwargs: calls.append("mine-taxonomy"))
    cli.main(["mine-taxonomy", "--data-dir", str(tmp_path)])
    assert calls == ["mine-taxonomy"]


def test_quality_regression_rejects_generic_major_industry_certification_tails():
    row = _record(
        requirements=(
            "Bachelor's degree in Computer Science or a related field.\n"
            "Stay updated with industry trends, tools, and best practices.\n"
            "Sponsor related courses and certifications.\n"
            "Chứng chỉ TOEIC 700 hoặc tương đương."
        )
    )
    values = _types(extract_record(row))
    assert ("MAJOR", "Computer Science") in values
    assert ("CERTIFICATION", "TOEIC") in values
    for bad in (
        ("MAJOR", "a related field"),
        ("INDUSTRY", "trends"),
        ("INDUSTRY", "best practices"),
        ("CERTIFICATION", "tương đương"),
        ("CERTIFICATION", "s"),
        ("CERTIFICATION", "etc"),
        ("CERTIFICATION", "is a plus"),
    ):
        assert bad not in values


def test_quality_regression_education_major_is_not_also_industry():
    row = _record(
        requirements=(
            "Yêu cầu ứng viên\n"
            "Tốt nghiệp Đại học chuyên ngành Công nghệ thông tin.\n"
            "Kinh nghiệm trong lĩnh vực Banking."
        )
    )
    values = _types(extract_record(row))
    assert ("MAJOR", "Công nghệ thông tin") in values
    assert ("INDUSTRY", "Công nghệ thông tin") not in values
    assert ("INDUSTRY", "Banking") in values


def test_quality_regression_technical_section_does_not_emit_whole_requirement_clause():
    row = _record(
        description=(
            "Technical Skills\n"
            "1. Bachelor’s degree in Computer Science\n"
            "1 framework frontend React/Vue/Angular\n"
            "Terraform\n"
            "C++, C#, .NET, Node.js, CI/CD, R, C"
        )
    )
    technical = {item[1] for item in _types(extract_record(row)) if item[0] == "TECHNICAL_SKILL"}
    assert {"React", "Vue", "Angular", "Terraform", "C++", "C#", ".NET", "Node.js", "CI/CD", "R", "C"} <= technical
    assert "1. Bachelor’s degree in Computer Science" not in technical
    assert "1 framework frontend React/Vue/Angular" not in technical



def test_independent_nguyen_inventory_does_not_count_derivatives_or_crawl_sources(tmp_path):
    from scripts.audit_nguyen_taxonomy import inventory_nguyen_skills
    primary = tmp_path / 'BA'
    primary.mkdir()
    (primary / 'ba_skill.txt').write_bytes(b'Python\n python \n\nCI\nCafe\xe9\n')
    (primary / 'ba_jd.txt').write_text('UnknownJDOnly\n', encoding='utf-8')
    (primary / 'ba_jd_sentenses.txt').write_text('UnknownSentenceOnly\n', encoding='utf-8')
    raw = tmp_path / 'Raw_data'
    raw.mkdir()
    (raw / 'raw_skill.txt').write_text('UnknownCrawlOnly\n', encoding='utf-8')
    counts, variants, refs, hashes = inventory_nguyen_skills(tmp_path)
    assert counts == {'python': 2, 'ci': 1, 'cafeé': 1}
    assert refs['ci'][0]['line'] == 4
    assert refs['python'][0]['source_file'] == 'BA/ba_skill.txt'
    assert set(hashes) == {'BA/ba_skill.txt'}


@pytest.mark.parametrize('label,decision,needs_context', [
    ('Python', 'COVERED', False),
    ('Python, Java', 'DECOMPOSED', False),
    ('Python custom framework', 'DECOMPOSED', True),
    ('CI', 'DECLINED_AMBIGUOUS', True),
    ('CI pipeline', 'DECOMPOSED', True),
    ('Full Time', 'DECLINED_METADATA', False),
    ('Full Time, Contract W2, 6 months', 'DECLINED_METADATA', False),
    ('2020 passout', 'DECLINED_METADATA', False),
    ('Python Full Time', 'DECOMPOSED', True),
    ('UnknownRareTool', 'DECLINED_AMBIGUOUS', True),
    ('C++', 'COVERED', False),
])
def test_remaining_vocabulary_does_not_hide_partial_coverage_or_ambiguous_alias(label, decision, needs_context):
    from collections import defaultdict
    from scripts.audit_nguyen_taxonomy import remaining_label_review
    from data_pipeline.taxonomy_mining import compile_corpus_term_pattern
    from data_pipeline.taxonomy_mining_rules import normalize_taxonomy_text
    rows = [dict(concept_id='p', canonical='Python'), dict(concept_id='j', canonical='Java'),
            dict(concept_id='i', canonical='Continuous Integration'), dict(concept_id='c', canonical='C++')]
    terms = {'python': {'p'}, 'java': {'j'}, 'ci': {'i'}, 'c++': {'c'}}
    canonical = defaultdict(set, {'python': {'p'}, 'java': {'j'}, 'continuous integration': {'i'}, 'c++': {'c'}})
    result = remaining_label_review(dict(term=label, normalized_term=normalize_taxonomy_text(label)),
                 terms, canonical, {r['concept_id']:r for r in rows}, compile_corpus_term_pattern(terms), set())
    assert result['decision'] == decision
    assert result['requires_context_review'] == needs_context
    assert not result['semantic_review_complete']
    if label == 'Python custom framework':
        assert result['unresolved_text'] == 'custom framework'
        assert result['concept_ids'] == ['p']



def test_corpus_term_trie_handles_dirty_labels_beyond_recursion_limit():
    from data_pipeline.taxonomy_mining import compile_corpus_term_pattern
    label = 'long-source-fragment-' + 'x' * 4000
    pattern = compile_corpus_term_pattern([label, 'C', 'C++', '.NET', 'Java', 'Java 8'])
    assert pattern.fullmatch(label)
    assert [m.group() for m in pattern.finditer('C++ .NET Java 8')] == ['C++', '.NET', 'Java 8']
    assert not pattern.search('C++Python')


@pytest.mark.parametrize('failure', ['duplicate', 'stale_context', 'wrong_type', 'ambiguous_target', 'premature_group', 'missing_target'])
def test_explicit_semantic_review_rejects_unsafe_closure(monkeypatch, failure):
    import copy
    import scripts.audit_nguyen_taxonomy as audit
    from data_pipeline.hashing import digest
    context = dict(normalized_term='blueprism', term='Blueprism', jd_examples=[{'context': 'RPA platforms Blueprism'}])
    concept = dict(concept_id='rpa', entity_type='TECHNICAL_SKILL', canonical='Blue Prism')
    monkeypatch.setattr(audit, 'validate_artifact', lambda base: [concept])
    row = dict(normalized_term='blueprism', decision='ALIAS', reason='Product identity confirmed in RPA context.',
               context_record_hash=digest(context), targets=[copy.deepcopy(concept)])
    batch = [row]
    if failure == 'duplicate':
        batch.append(copy.deepcopy(row))
    elif failure == 'stale_context':
        row['context_record_hash'] = 'stale'
    elif failure == 'wrong_type':
        row['targets'][0]['entity_type'] = 'ROLE'
    elif failure == 'ambiguous_target':
        row['decision'] = 'RETAIN_AMBIGUOUS'
    elif failure == 'premature_group':
        row['group'] = 'RPA'
    else:
        row['targets'] = []
    with pytest.raises(ValueError):
        audit.validate_semantic_batch([context], {}, batch)


def test_explicit_semantic_review_accepts_rare_label_without_resolving_ambiguity(monkeypatch):
    import scripts.audit_nguyen_taxonomy as audit
    from data_pipeline.hashing import digest
    contexts = [dict(normalized_term='rare vendor', term='Rare Vendor', occurrence_count=1, jd_examples=[])]
    monkeypatch.setattr(audit, 'validate_artifact', lambda base: [])
    row = dict(normalized_term='rare vendor', decision='RETAIN_AMBIGUOUS',
               reason='Vendor-only label does not select an individual product.', targets=[],
               context_record_hash=digest(contexts[0]))
    assert audit.validate_semantic_batch(contexts, {}, [row]) == {'rare vendor'}
    assert audit.validate_semantic_batch(contexts, {}, []) == set()


@pytest.mark.parametrize('existing,has_definition,has_reference', [(True,True,True),(False,False,True),(False,True,False)])
def test_new_semantic_concept_requires_distinct_identity_and_definition(monkeypatch, existing, has_definition, has_reference):
    import scripts.audit_nguyen_taxonomy as audit
    from data_pipeline.hashing import digest
    from data_pipeline.taxonomy_release_validation import concept_id
    name = 'E-commerce Development'
    context = dict(normalized_term='e-commerce development', term=name, jd_examples=[{'context': 'e-commerce development team'}])
    target = dict(concept_id=concept_id('TECHNICAL_SKILL', name), entity_type='TECHNICAL_SKILL', canonical=name)
    base_concept = target if existing else dict(concept_id='software', entity_type='TECHNICAL_SKILL', canonical='Software Development')
    monkeypatch.setattr(audit, 'validate_artifact', lambda base: [base_concept])
    row = dict(normalized_term=context['normalized_term'], decision='CONCEPT', reason='Domain-specific software implementation.',
               context_record_hash=digest(context), targets=[target],
               proposed_definition='Online-commerce software implementation.' if has_definition else '',
               reference_url='https://developer.salesforce.com/' if has_reference else '')
    with pytest.raises(ValueError):
        audit.validate_semantic_batch([context], {}, [row])
