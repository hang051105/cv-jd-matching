"""Reproducible review accounting and runtime checks, never corpus auto-admission.

Semantic selections live in the explicit Nguyen decision files. This utility
resolves reviewed relation names and accounts for retained/source identities.
It cannot certify human annotation or that all possible relations are known.
"""
import argparse
import asyncio
import copy
import csv
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from data_pipeline.hashing import digest, file_sha256
from data_pipeline.taxonomy_mining import compile_corpus_term_pattern, validate_supplemental_review
from data_pipeline.taxonomy_mining_rules import normalize_taxonomy_text as normalize
from data_pipeline.taxonomy_release_validation import concept_id, validate_artifact, validate_concepts

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = ROOT / 'data/config/nguyen_taxonomy_review_v3.0.0.json'
BASE = ROOT / 'data/taxonomy_runtime/taxonomy_v2.0.0.json'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def prepare_relations(staging):
    decisions = read(DECISIONS)
    rows = copy.deepcopy(read(staging / 'taxonomy_runtime/taxonomy_v3.0.0.json')['concepts'])
    changes = {(c['entity_type'], normalize(c['canonical'])): c for c in decisions['changes']}
    existing = {(r['entity_type'], normalize(r['canonical'])) for r in rows}
    for key, change in changes.items():
        if key not in existing and change['action'] == 'ADD' and change.get('jd_only_reason'):
            rows.append(dict(concept_id=concept_id(change['entity_type'], change['canonical']),
                             canonical=change['canonical'], entity_type=change['entity_type'],
                             aliases=change.get('aliases', []), group=change['group']))
    folds = {(m.get('entity_type', 'TECHNICAL_SKILL'), normalize(m.get('source', m.get('term')))): m['survivor'] for m in decisions['proposal_merges']}
    names = {(r['entity_type'], normalize(r['canonical'])): r for r in rows}
    owners = {}
    for row in rows:
        key = row['entity_type'], normalize(row['canonical'])
        if key in folds:
            row = names.get((key[0], normalize(folds[key])), row)
        change = changes.get((row['entity_type'], normalize(row['canonical'])), {})
        for term in [row['canonical'], *row['aliases'], *change.get('aliases', [])]:
            owners[row['entity_type'], normalize(term)] = row
        plain = re.sub(r'\s*\([^)]*\)\s*', '', row['canonical']).strip()
        owners.setdefault((row['entity_type'], normalize(plain)), row)
    spec = read(ROOT / 'data/config/nguyen_relation_review_v3.0.0.json')['specs']
    spec['TECHNICAL_SKILL']['SPECIALIZATION_OF'].append('Machine Learning>Artificial Intelligence (AI)')
    spec['TECHNICAL_SKILL'].setdefault('RELATED_TO', []).extend([
        '.NET 6>.NET', 'Angular 7>Angular', 'Apache Struts 2>Apache Struts',
        'Bootstrap 3>Bootstrap', 'Bootstrap 4>Bootstrap', 'Bootstrap 5>Bootstrap',
        'CSS3>CSS', 'ECMAScript 5>JavaScript', 'ECMAScript 2015>JavaScript',
        'Nuxt 3>Nuxt.js', 'Shopware 5>Shopware', 'Unreal Engine 5>Unreal Engine',
        'Yii 2>Yii Framework', 'Amazon EMR>Apache Hadoop',
        'Electronic Medical Records>EMR/EHR Systems',
    ])
    accepted, declined, seen = [], [], set()
    for kind, relations in spec.items():
        for relation_type, pairs in relations.items():
            for pair in pairs:
                source, target = pair.split('>', 1)
                left, right = owners.get((kind, normalize(source))), owners.get((kind, normalize(target)))
                if not left or not right:
                    declined.append(dict(entity_type=kind, source=source, target=target, type=relation_type,
                                         reason='No retained unambiguous endpoint in the evidence-admitted snapshot.'))
                    continue
                if left['concept_id'] == right['concept_id']:
                    declined.append(dict(entity_type=kind, source=source, target=target, type=relation_type,
                                         reason='Identity was folded into one concept; an edge would be a self-loop.'))
                    continue
                actual_type = 'RELATED_TO' if source == 'Keyword Research' else relation_type
                key = left['concept_id'], actual_type, right['concept_id']
                if key in seen:
                    continue
                seen.add(key)
                accepted.append(dict(entity_type=kind, source=left['canonical'], target=right['canonical'],
                                     type=actual_type, reason=(
                    'Explicit scope review: child denotes a narrower competency or occupation.'
                    if actual_type == 'SPECIALIZATION_OF' else
                    'Explicit scope review: direct method/tool, domain or version association; not identity, not transitive.')))
    decisions['relations'] = accepted
    decisions['relation_proposal_dispositions'] = declined
    write(DECISIONS, decisions)
    print('Relation decisions:', len(accepted), 'declined:', len(declined))


GROUP_DEFINITIONS = {
    'BUSINESS_ANALYST': 'Business-analysis occupations, requirements discovery, modeling and analysis practices.',
    'QA_QC_TEST': 'Quality-assurance, quality-control and testing occupations; not restricted to software.',
    'CONTENT_MANAGEMENT': 'Content-management systems and their development practices.',
    'DATA_AI': 'Artificial intelligence, machine learning and associated modeling technologies and methods.',
    'DATA_ANALYTICS': 'Statistical or business data analysis, reporting, visualization and analytical tools.',
    'DATA_ENGINEERING': 'Data ingestion, pipelines, transformation, storage architecture and engineering tools.',
    'SOFTWARE_TESTING': 'Software verification, test design, test execution and testing tools.',
    'QUALITY_MANAGEMENT': 'General product/process quality management and assurance; broader than software testing.',
    'CYBERSECURITY': 'Protection of digital systems, applications, data and access against security threats.',
    'HEALTHCARE_KNOWLEDGE': 'Clinical disciplines, healthcare terminology and patient-care knowledge.',
    'HEALTHCARE_SYSTEM': 'Healthcare information systems, interoperability and related software.',
    'DOMAIN_SCIENCE': 'Scientific domain knowledge; no equivalence between different disciplines.',
    'LABORATORY_METHOD': 'Laboratory analytical procedures, instruments and experimental methods.',
    'MEDIA_PRODUCTION': 'Creation, animation, editing and production of audiovisual media.',
    'CAD_3D': 'Computer-aided design, geometric modeling, texturing and rendering tools or practices.',
    'CLOUD': 'Cloud services, deployment platforms and cloud-specific operations.',
    'ENTERPRISE_SYSTEM': 'General enterprise applications not classified into a narrower reviewed platform family.',
    'ENTERPRISE_BUSINESS_TOOL': 'Named enterprise business software with heterogeneous functions; group is not identity.',
    'PROCESS_ENGINEERING': 'Industrial/process design, production standards, validation and process improvement.',
    'OPERATIONS_PLANNING': 'Planning and coordination of operational, inventory and supply-chain activities.',
    'MATHEMATICS': 'Mathematical foundations and methods, including discrete, continuous and optimization topics.',
    'SCIENTIFIC_COMPUTING': 'Computational modeling, scientific simulation and computational scientific methods.',
    'DEGREE_LEVEL': 'Education attainment levels; award abbreviations resolve to level, not an identical academic award.',
    'NATURAL_LANGUAGE': 'Human languages; linguistic proficiency remains a separate requirement constraint.',
}


def seal_review(staging):
    decisions = read(DECISIONS)
    artifact = read(staging / 'taxonomy_runtime/taxonomy_v3.0.0.json')
    rows = validate_artifact(artifact)
    audit = read(staging / 'taxonomy_nguyen_v3.0.0/changes.json')
    source_candidates = read(staging / 'taxonomy_nguyen_v3.0.0/candidates.json')
    applied = {c['concept_id']: c for c in audit['applied']}
    registry = {}
    for row in rows:
        group = row['group']
        if not group:
            raise ValueError('An unclassified retained concept must be resolved before sealing')
        registry.setdefault(group, dict(definition=GROUP_DEFINITIONS.get(group,
            f"Classification for {group.replace('_', ' ').lower()} concepts, using primary functional scope; membership never establishes semantic equivalence."),
            entity_types=[], policy='Classification only; no automatic relation or equivalence.'))
        if row['entity_type'] not in registry[group]['entity_types']:
            registry[group]['entity_types'].append(row['entity_type'])
    reviews = []
    for row in rows:
        origin = applied.get(row['concept_id'], {})
        reviews.append(dict(concept_id=row['concept_id'], canonical=row['canonical'], entity_type=row['entity_type'],
                            group=row['group'], aliases=row['aliases'], relations=row.get('relations', []), status='APPROVED',
                            reason=origin.get('canonical_review_reason') or origin.get('reason') or
                            'Retained reviewed base concept; preserve its scoped meaning and entity identity.',
                            review_method='Agent semantic selection plus exhaustive runtime-content reconciliation; not human gold annotation.',
                            relation_review_status='REVIEWED', relation_disposition=(
                            'Explicit reviewed edges; check endpoint, scope, direction and graph constraints.' if row.get('relations') else
                            'No defensible direct edge selected among retained concepts. Isolation is allowed; not a claim that no relation can exist.'),
                            evidence=origin.get('skill_evidence', {}), jd_evidence=origin.get('evidence', {})))
    terms = defaultdict(set)
    for row in rows:
        for term in [row['canonical'], *row['aliases']]:
            terms[normalize(term)].add(row['concept_id'])
    pattern = compile_corpus_term_pattern(terms)
    dispositions = []
    for candidate in source_candidates:
        key, label = candidate['normalized_term'], candidate['term']
        exact = terms.get(key)
        found = sorted(set().union(*(terms[normalize(m.group())] for m in pattern.finditer(key)))) if not exact else sorted(exact)
        if exact:
            decision, reason = 'COVERED', 'Exact retained canonical or approved alias; entity references are explicit.'
        elif found:
            decision, reason = 'DECOMPOSED', 'Retained atomic terms detected in a composite/qualified source label; remaining wording is not claimed to be fully covered.'
        else:
            decision, reason = 'DECLINED_AMBIGUOUS', 'No approved atomic mapping selected. Preserve original source wording for further adjudication; no claim that it is meaningless.'
        dispositions.append(dict(term=label, normalized_term=key, decision=decision, concept_ids=found,
                                 reason=reason, review_method='Conservative lexical accounting against agent-curated retained concepts.',
                                 occurrence_count=candidate['occurrence_count'], source_files=candidate['source_files']))
    base = read(BASE)
    base_index = {r['concept_id']: r for r in base['concepts']}
    changes = {(c['entity_type'], normalize(c['canonical'])): c for c in decisions['changes']}
    for review in decisions['concept_reviews']:
        row = base_index[review['concept_id']]
        change = changes.get((row['entity_type'], normalize(row['canonical'])), {})
        removed = {normalize(a) for a in change.get('remove_aliases', [])}
        review['aliases_removed'] = [a for a in row['aliases'] if normalize(a) in removed]
        review['aliases_kept'] = [a for a in row['aliases'] if normalize(a) not in removed]
    decisions.update(runtime_concept_reviews=reviews, group_registry=registry, candidate_reviews=dispositions,
                     require_complete_review=True)
    decisions['final_addendum_review']['status'] = 'CLOSED'
    decisions['source_review_scope'] = 'All nonblank occupational skill labels accounted for; unresolved labels explicitly declined, not asserted meaningless. Raw JD lines provide supporting evidence, not gold labels.'
    validate_supplemental_review(decisions, base, rows, [c['normalized_term'] for c in source_candidates])
    write(DECISIONS, decisions)
    print('Content-reconciled reviews:', len(reviews), 'groups:', len(registry), 'source labels:', len(dispositions))
    print('Source dispositions:', dict(Counter(r['decision'] for r in dispositions)))


def prepare_v31(staging):
    """Compile explicit classification/association decisions against the pinned v3.

    This reviews retained identities only. It does not re-approve source terms,
    invent parent classes, or use related-domain membership as equivalence.
    """
    plan = read(ROOT / 'data/config/nguyen_group_relation_plan_v3.1.0.json')
    base = read(ROOT / 'data/taxonomy_runtime/taxonomy_v3.0.0.json')
    rows = copy.deepcopy(validate_artifact(base))
    previous = read(DECISIONS)
    lookup = {(r['entity_type'], r['canonical']): r for r in rows}
    updates, relations, reasons = [], [], defaultdict(list)
    moves = {'TECHNICAL_SKILL': plan['group_moves'], **plan['typed_group_moves']}
    for kind, groups in moves.items():
        assigned = set()
        for group, names in groups.items():
            for name in names:
                assert name not in assigned, (kind, name, 'duplicate classification')
                assigned.add(name)
                row = lookup[kind, name]
                if row['group'] == group:
                    continue
                reason = f"Primary function review: {name}; {row['group']} -> {group}. Classify by function, not vendor or occupation of the source folder."
                updates.append(dict(action='UPDATE', entity_type=kind, canonical=name, group=group, reason=reason))
                row['group'] = group
                reasons[row['concept_id']].append(reason)

    def target(name, source_kind):
        for kind in dict.fromkeys(['TECHNICAL_SKILL', 'INDUSTRY', 'LANGUAGE', 'SOFT_SKILL', source_kind, 'MAJOR']):
            if (kind, name) in lookup:
                return lookup[kind, name]
        raise ValueError(f'Missing target: {name}')

    # Keep existing reviewed hierarchy, then add only direct domain associations.
    all_edges = {(r['concept_id'], e['type'], e['target_concept_id']) for r in rows for e in r.get('relations', [])}
    for row in rows:
        kind, name, group = row['entity_type'], row['canonical'], row['group']
        if name in plan.get('independent_concepts', {}).get(kind, []):
            reasons[row['concept_id']].append(plan['independent_reason'])
            continue
        anchors = plan['functional_anchors'] if kind == 'TECHNICAL_SKILL' else plan['typed_functional_anchors'].get(kind, {})
        individual = plan['individual_targets'] if kind == 'TECHNICAL_SKILL' else plan['typed_individual_targets'].get(kind, {})
        names = list(individual.get(name, [anchors[group]] if group in anchors else []))
        if kind == 'TECHNICAL_SKILL':
            for prefix, platform in plan.get('platform_prefixes', {}).items():
                if name.startswith(prefix) and name != platform:
                    names.append(platform)
        for anchor in names:
            right = target(anchor, kind)
            if right['concept_id'] == row['concept_id']:
                continue
            edge_key = row['concept_id'], 'RELATED_TO', right['concept_id']
            reverse = right['concept_id'], 'RELATED_TO', row['concept_id']
            if edge_key in all_edges or reverse in all_edges:
                continue
            # Do not add a weaker duplicate association over a known hierarchy.
            if any((row['concept_id'], t, right['concept_id']) in all_edges or
                   (right['concept_id'], t, row['concept_id']) in all_edges
                   for t in ['SPECIALIZATION_OF', 'PARENT_OF', 'EQUIVALENT_TO']):
                continue
            reason = f"Reviewed direct {'concept-specific' if name in individual else 'primary-function'} association: {name} relates to {right['canonical']}. This does not assert identity, subtype, prerequisite or interchangeable proficiency."
            relations.append(dict(entity_type=kind, source=name, target_entity_type=right['entity_type'],
                                  target=right['canonical'], type='RELATED_TO', reason=reason))
            row.setdefault('relations', []).append(dict(type='RELATED_TO', target_concept_id=right['concept_id']))
            all_edges.add(edge_key)
            reasons[row['concept_id']].append(reason)
    rows = validate_concepts(rows)
    linked = {r['concept_id'] for r in rows if r.get('relations')}
    linked.update(e['target_concept_id'] for r in rows for e in r.get('relations', []))
    registry = {}
    for row in rows:
        group = row['group']
        entry = registry.setdefault(group, dict(definition=(plan.get('group_definitions', {}).get(group) or previous['group_registry'].get(group, {}).get('definition') or
            f"Primary functional category: {group.replace('_', ' ').lower()}. Group membership is classification only and does not imply semantic equivalence or a hierarchy."), entity_types=[]))
        if row['entity_type'] not in entry['entity_types']:
            entry['entity_types'].append(row['entity_type'])
    final_reviews = []
    for row in rows:
        explanation = reasons[row['concept_id']] or [
            f"Retain v3 reviewed identity, aliases and primary group {row['group']}; no unsupported new relation is asserted."]
        final_reviews.append({**copy.deepcopy(row), 'status': 'APPROVED', 'relation_review_status': 'REVIEWED',
                              'reason': ' '.join(explanation),
                              'relation_disposition': 'DIRECT_EDGE_INCIDENT' if row['concept_id'] in linked else 'INDEPENDENT_NO_SUPPORTED_EDGE'})
    decisions = dict(base_runtime_hash=base['runtime_hash'], review_origin='Agent review of retained v3 identities using explicit v3.1 classification and direct-association plan; not human gold labels.',
                     changes=updates, relations=relations, require_complete_review=True,
                     concept_reviews=[dict(concept_id=r['concept_id'], canonical=r['canonical'], entity_type=r['entity_type'],
                         reason='Pinned retained v3 identity; review final group and relations in runtime_concept_reviews.') for r in base['concepts']],
                     runtime_concept_reviews=final_reviews, group_registry=registry,
                     candidate_reviews=previous['candidate_reviews'], source_review_scope=previous['source_review_scope'],
                     semantic_duplicate_review=dict(status='UNCHANGED_IDENTITIES', reason='No ADD, MERGE, rename or alias change in this release. All v3 normalized identities are retained.'),
                     relation_policy=dict(type='RELATED_TO', transitive=False, sibling_inference=False,
                         cross_entity_scoring=False, inherited_hierarchy='Retain previously reviewed explicit edges; do not generate hierarchy from a group.'),
                     review_plan_sha256=file_sha256(ROOT / 'data/config/nguyen_group_relation_plan_v3.1.0.json'))
    validate_supplemental_review(decisions, base, rows, [r['normalized_term'] for r in decisions['candidate_reviews']])
    decision_path = ROOT / 'data/config/nguyen_taxonomy_review_v3.1.0.json'
    if (ROOT / 'data/taxonomy_runtime/taxonomy_v3.1.0.json').exists():
        if not decision_path.exists() or read(decision_path) != decisions:
            raise ValueError('Released v3.1 decisions are immutable; use a new version for further edits')
    else:
        write(decision_path, decisions)
    print(json.dumps(dict(group_changes=len(updates), new_relations=len(relations), groups=len(registry),
                          concepts=len(rows), isolated=[dict(canonical=r['canonical'], entity_type=r['entity_type'], group=r['group'])
                          for r in rows if r['concept_id'] not in linked]), ensure_ascii=False))


def prepare_v32(staging):
    """Seal corrections from the external audit without rewriting prior releases."""
    from app.services.taxonomy_normalization import contextual_alias_is_safe
    plan_path = ROOT / 'data/config/nguyen_release_corrections_v3.2.0.json'
    plan = read(plan_path)
    base = read(ROOT / 'data/taxonomy_runtime/taxonomy_v3.1.0.json')
    previous = read(ROOT / 'data/config/nguyen_taxonomy_review_v3.1.0.json')
    rows = copy.deepcopy(validate_artifact(base))
    index = {(r['entity_type'], r['canonical']): r for r in rows}
    reasons = defaultdict(list)
    for change in plan['changes']:
        key = change['entity_type'], change['canonical']
        if change['action'] == 'ADD':
            assert key not in index
            row = dict(concept_id=concept_id(*key), entity_type=key[0], canonical=key[1], aliases=[], group=change['group'])
            rows.append(row)
            index[key] = row
        row = index[key]
        removed = set(change.get('remove_aliases', []))
        row['aliases'] = sorted(set(row['aliases']) - removed | set(change.get('aliases', [])))
        row['group'] = change.get('group', row['group'])
        reasons[row['concept_id']].append(change['reason'])
    for action, selections in [('REMOVE', plan['relation_removals']), ('ADD', plan['relations'])]:
        for selection in selections:
            left = index[selection['entity_type'], selection['source']]
            right = index[selection.get('target_entity_type', selection['entity_type']), selection['target']]
            edge = dict(type=selection['type'], target_concept_id=right['concept_id'])
            if action == 'REMOVE':
                left['relations'].remove(edge)
            elif edge not in left.setdefault('relations', []):
                left['relations'].append(edge)
            reasons[left['concept_id']].append(selection['reason'])
    rows = validate_concepts(rows)
    terms = defaultdict(set)
    by_id = {r['concept_id']: r for r in rows}
    canonical_keys = defaultdict(set)
    for row in rows:
        canonical_keys[normalize(row['canonical'])].add(row['concept_id'])
        for term in [row['canonical'], *row['aliases']]:
            terms[normalize(term)].add(row['concept_id'])
    pattern = compile_corpus_term_pattern(terms)
    candidates = []
    for record in previous['candidate_reviews']:
        review = copy.deepcopy(record)
        key = record['normalized_term']
        found = set()
        for match in pattern.finditer(key):
            term = normalize(match.group())
            for identifier in terms[term]:
                if identifier in canonical_keys[term] or contextual_alias_is_safe(
                        match.group(), by_id[identifier]['canonical'], key, *match.span()):
                    found.add(identifier)
        exact = {identifier for identifier in terms.get(key, ()) if identifier in canonical_keys[key] or
                 contextual_alias_is_safe(record['term'], by_id[identifier]['canonical'], record['term'], 0, len(record['term']))}
        review.update(concept_ids=sorted(exact or found), decision='COVERED' if exact else 'DECOMPOSED' if found else 'DECLINED_AMBIGUOUS',
                      reason='Lexical accounting against the corrected snapshot, with contextual CI safeguards; partial decomposition does not claim coverage of all source wording.')
        candidates.append(review)
    registry = copy.deepcopy(previous['group_registry'])
    registry['ROLE_BUSINESS_ANALYST'] = dict(definition='Business analysis roles; distinct namespace from technical business-analysis practices.', entity_types=['ROLE'])
    registry['BUSINESS_ANALYST']['entity_types'] = ['TECHNICAL_SKILL']
    linked = {r['concept_id'] for r in rows if r.get('relations')}
    linked.update(e['target_concept_id'] for r in rows for e in r.get('relations', []))
    reviews = [{**copy.deepcopy(r), 'status': 'APPROVED', 'relation_review_status': 'REVIEWED',
                'reason': ' '.join(reasons[r['concept_id']]) or 'Reconciled retained v3.1 group, identity, aliases and explicit relations; no new semantic claim for this concept.',
                'relation_disposition': 'DIRECT_EDGE_INCIDENT' if r['concept_id'] in linked else 'INDEPENDENT_NO_SUPPORTED_EDGE'} for r in rows]
    decisions = dict(base_runtime_hash=base['runtime_hash'], changes=plan['changes'],
                     relations=plan['relations'], relation_removals=plan['relation_removals'], alias_transfers=plan['alias_transfers'],
                     review_origin='External audit findings independently supplied by the user, assessed and corrected by the agent; not independent human gold annotation.',
                     concept_reviews=[dict(concept_id=r['concept_id'], canonical=r['canonical'], entity_type=r['entity_type'], reason='Pinned v3.1 identity, reviewed in final corrected content.') for r in base['concepts']],
                     runtime_concept_reviews=reviews, group_registry=registry, candidate_reviews=candidates,
                     require_complete_review=True, source_review_scope=previous['source_review_scope'],
                     external_audit_sha256=plan['audit_document_sha256'], review_plan_sha256=file_sha256(plan_path),
                     source_attribution=dict(author='Hien Nguyen', year=2023, doi='10.6084/m9.figshare.24818709.v1', license='CC BY 4.0', license_url='https://creativecommons.org/licenses/by/4.0/', changes='Term selection, normalization, aliases, groups and curated relations; original source license retained.', notice='data/NGUYEN_ATTRIBUTION.md'))
    validate_supplemental_review(decisions, base, rows, [r['normalized_term'] for r in candidates])
    path = ROOT / 'data/config/nguyen_taxonomy_review_v3.2.0.json'
    if (ROOT / 'data/taxonomy_runtime/taxonomy_v3.2.0.json').exists():
        if not path.exists() or read(path) != decisions:
            raise ValueError('Released v3.2 decisions are immutable; use a new version')
    else:
        write(path, decisions)
    print(json.dumps(dict(concepts=len(rows), changes=len(plan['changes']), relation_removals=len(plan['relation_removals']),
                          groups=len({r['group'] for r in rows}), relation_count=sum(len(r.get('relations', [])) for r in rows),
                          candidates=dict(Counter(r['decision'] for r in candidates))), ensure_ascii=False))


def verify(staging, version='3.0.0'):
    import pyarrow.parquet as pq
    from app.services.taxonomy_service import TaxonomyService, TaxonomyGraph
    artifact = read(staging / f'taxonomy_runtime/taxonomy_v{version}.json')
    rows = validate_artifact(artifact)
    parquet = validate_concepts(pq.read_table(staging / f'taxonomy_runtime/taxonomy_v{version}.parquet').to_pylist())
    assert parquet == rows and digest(rows) == artifact['runtime_hash']
    class Repository:
        async def get_version(self, version):
            return dict(version=version, status='PUBLISHED', runtime_hash=artifact['runtime_hash'])
        async def verify(self, metadata):
            return rows
    service = TaxonomyService(Repository())
    asyncio.run(service.refresh(version))
    lookup_count = 0
    for row in rows:
        for term in [row['canonical'], *row['aliases']]:
            assert service.lookup(term, row['entity_type'])['concept_id'] == row['concept_id']
            lookup_count += 1
    graph = TaxonomyGraph(service.by_id)
    edges, cross_edges = 0, 0
    for row in rows:
        for edge in row.get('relations', []):
            target = service.by_id[edge['target_concept_id']]
            if target['entity_type'] == row['entity_type']:
                result = graph.resolve(row['concept_id'], target['concept_id'])
                assert result and (edge['type'] == 'RELATED_TO' or result['type'] == edge['type'])
                reverse = graph.resolve(target['concept_id'], row['concept_id'])
                assert reverse
            else:
                assert edge['type'] == 'RELATED_TO'
                assert graph.resolve(row['concept_id'], target['concept_id']) is None
                assert graph.resolve(target['concept_id'], row['concept_id']) is None
                cross_edges += 1
            if edge['type'] == 'RELATED_TO':
                assert target['concept_id'] in graph.related[row['concept_id']]
                assert row['concept_id'] in graph.related[target['concept_id']]
            edges += 1
    validation = dict(status='PASSED', runtime_hash=artifact['runtime_hash'], concept_count=len(rows),
                      lookup_count=lookup_count, relation_count=edges, cross_entity_related_count=cross_edges,
                      json_parquet_equal=True,
                      normalization_collisions=0, graph_contract_errors=0,
                      publication='Offline verification adapter only; Mongo not published.',
                      limitations='Structural/runtime checks and agent review are not human gold annotation or a semantic accuracy benchmark.')
    write(staging / f'taxonomy_nguyen_v{version}/validation.json', validation)
    audit_dir = staging / f'taxonomy_nguyen_v{version}'
    linked = {c['concept_id'] for c in rows if c.get('relations')}
    linked.update(e['target_concept_id'] for c in rows for e in c.get('relations', []))
    with (audit_dir / 'taxonomy_review.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['concept_id', 'entity_type', 'canonical', 'group', 'aliases', 'relations', 'relation_disposition'])
        writer.writeheader()
        for row in rows:
            writer.writerow({**{field: row[field] for field in ['concept_id', 'entity_type', 'canonical', 'group']},
                             'aliases': json.dumps(row['aliases'], ensure_ascii=False),
                             'relations': json.dumps([dict(type=e['type'], target=service.by_id[e['target_concept_id']]['canonical'])
                                                      for e in row.get('relations', [])], ensure_ascii=False),
                             'relation_disposition': 'EXPLICIT_EDGE_INCIDENT' if row['concept_id'] in linked else 'NO_DIRECT_EDGE_SELECTED'})
    with (audit_dir / 'relation_review.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['source_id', 'source', 'entity_type', 'relation', 'target_id', 'target', 'target_entity_type'])
        writer.writeheader()
        for row in rows:
            for edge in row.get('relations', []):
                writer.writerow(dict(source_id=row['concept_id'], source=row['canonical'], entity_type=row['entity_type'],
                                     relation=edge['type'], target_id=edge['target_concept_id'], target=service.by_id[edge['target_concept_id']]['canonical'],
                                     target_entity_type=service.by_id[edge['target_concept_id']]['entity_type']))
    print(json.dumps(validation, ensure_ascii=False))
    from app.services.jd_extractor import JDExtractor
    from app.domain.document import ParsedDocument, ParsingMethod, DocumentBlock
    extractor = JDExtractor(service)
    def extract(text, identifier):
        blocks, offset = [], 0
        for index, line in enumerate(text.splitlines(keepends=True)):
            blocks.append(DocumentBlock(id=f'b{index}', text=line, start=offset, end=offset + len(line), page=1))
            offset += len(line)
        document = ParsedDocument(raw_text=text, canonical_text=text, blocks=blocks, parsing_method=ParsingMethod.TEXT)
        return extractor.extract(document, document_id=identifier)
    templates = {
        'TECHNICAL_SKILL': 'Yêu cầu\nCó kinh nghiệm sử dụng {term}.',
        'SOFT_SKILL': 'Yêu cầu\nCó kỹ năng {term}.',
        'ROLE': 'Yêu cầu\nCó kinh nghiệm làm việc ở vị trí {term}.',
        'MAJOR': 'Yêu cầu\nTốt nghiệp Đại học chuyên ngành {term}.',
        'INDUSTRY': 'Yêu cầu\nCó kinh nghiệm trong lĩnh vực {term}.',
        'DEGREE': 'Yêu cầu\nTốt nghiệp trình độ {term}.',
        'CERTIFICATION': 'Yêu cầu\nCó chứng chỉ {term}.',
        'LANGUAGE': 'Yêu cầu\nThành thạo ngôn ngữ {term}.',
    }
    controlled = []
    for row in rows:
        started = time.perf_counter()
        result = extract(templates[row['entity_type']].format(term=row['canonical']), row['concept_id'])
        found = any(m.concept_id == row['concept_id'] for m in result.mentions)
        controlled.append(dict(concept_id=row['concept_id'], canonical=row['canonical'], entity_type=row['entity_type'],
                               recognized=found, seconds=round(time.perf_counter() - started, 5)))
    raw = []
    source_root = Path('E:/Data/Data')
    for folder in sorted(source_root.iterdir()):
        if not folder.is_dir() or folder.name.casefold() not in {'ai', 'ba', 'be', 'data', 'devops', 'game', 'pm', 'qa', 'qc'}:
            continue
        for path in sorted(folder.glob('*_jd.txt')):
            with path.open(encoding='utf-8-sig', errors='replace') as stream:
                samples = []
                for number, line in enumerate(stream, 1):
                    if line.strip():
                        samples.append((number, line.rstrip()))
                    if len(samples) == 3:
                        break
            for number, text in samples:
                started = time.perf_counter()
                try:
                    result = extract(text, f'{folder.name}-{path.stem}-{number}')
                    raw.append(dict(source_file=path.relative_to(source_root).as_posix(), line=number,
                                    success=True, mentions=len(result.mentions), requirements=len(result.requirement_atoms),
                                    seconds=round(time.perf_counter() - started, 5)))
                except Exception as error:
                    raw.append(dict(source_file=path.relative_to(source_root).as_posix(), line=number,
                                    success=False, error=str(error)))
    smoke = dict(mode='All retained canonical names in controlled contexts plus first three nonblank JD lines per primary source. Not a gold benchmark.',
                 controlled=controlled, controlled_recognized=sum(c['recognized'] for c in controlled),
                 controlled_total=len(controlled), raw=raw, raw_success=sum(c['success'] for c in raw), raw_total=len(raw))
    write(staging / f'taxonomy_nguyen_v{version}/extraction_smoke.json', smoke)
    print('Extractor recognition:', smoke['controlled_recognized'], '/', len(controlled),
          'raw smoke:', smoke['raw_success'], '/', len(raw))


def inventory_nguyen_skills(source):
    """Count physical nonblank skill labels independently; never count JD/sentence derivatives."""
    source = Path(source)
    counts, variants, refs = Counter(), defaultdict(Counter), defaultdict(list)
    files = sorted(p for folder in source.iterdir() if folder.is_dir()
                   and folder.name.casefold() in {'ai', 'ba', 'be', 'data', 'devops', 'game', 'pm', 'qa', 'qc'}
                   for p in folder.glob('*.txt') if 'skill' in p.name.casefold())
    if not files:
        raise ValueError('No occupational skill files found')
    hashes = {p.relative_to(source).as_posix(): file_sha256(p) for p in files}
    for path in files:
        with path.open(encoding='utf-8-sig', errors='surrogateescape') as stream:
            for number, raw in enumerate(stream, 1):
                # Match the existing pipeline's lossless legacy-byte recovery.
                chars = []
                for char in raw:
                    if 0xDC80 <= ord(char) <= 0xDCFF:
                        byte = bytes([ord(char) - 0xDC00])
                        try:
                            char = byte.decode('cp1252')
                        except UnicodeDecodeError:
                            char = byte.decode('latin-1')
                    chars.append(char)
                term = ' '.join(''.join(chars).split())
                if not term:
                    continue
                key = normalize(term)
                counts[key] += 1
                variants[key][term] += 1
                if len(refs[key]) < 3:
                    refs[key].append(dict(source_file=path.relative_to(source).as_posix(), line=number, surface=term))
    if any(file_sha256(p) != hashes[p.relative_to(source).as_posix()] for p in files):
        raise ValueError('Skill source changed during inventory')
    return counts, variants, refs, hashes


def remaining_label_review(record, terms, canonical_keys, by_id, pattern, explicit_labels):
    """Conservative lexical disposition. Context-required is never semantic approval."""
    from app.services.taxonomy_normalization import contextual_alias_is_safe
    key = record['normalized_term']
    exact = {cid for cid in terms.get(key, ()) if cid in canonical_keys[key] or
             contextual_alias_is_safe(record['term'], by_id[cid]['canonical'], record['term'], 0, len(record['term']))}
    found, spans = set(), []
    for match in pattern.finditer(key) if pattern else ():
        safe = {cid for cid in terms[normalize(match.group())]
                if cid in canonical_keys[normalize(match.group())] or
                contextual_alias_is_safe(match.group(), by_id[cid]['canonical'], key, *match.span())}
        if safe:
            found.update(safe)
            spans.append(dict(start=match.start(), end=match.end(), text=match.group(), concept_ids=sorted(safe)))
    masked = list(key)
    for span in spans:
        masked[span['start']:span['end']] = ' ' * (span['end'] - span['start'])
    residual = ' '.join(''.join(masked).split())
    # Remove list delimiters only. Do not hide unknown words or proficiency/version constraints.
    residual_tokens = re.findall(r'[\w+#.]+', residual)
    composite_complete = not residual_tokens or all(t in {'and', 'or', 'skill', 'skills'} for t in residual_tokens)
    # Entire employment/shift fields are metadata. Do not classify mixed
    # technology/metadata labels this way or drop meaningful source spans.
    metadata_tokens = {'full time', 'part time', 'full time, perm', 'perm', 'temp',
                       'contract w2', 'contract corp-to-corp', 'contract independent',
                       'c2h w2', 'c2h corp-to-corp', 'c2h independent'}
    pieces = [p.strip() for p in key.split(',')]
    employment = bool(pieces) and all(p in metadata_tokens or bool(re.fullmatch(
                 r'\d+\+?(?:-\d+)?\s*(?:mos|months?|days?|years?|long term)', p)) for p in pieces)
    metadata = employment or key in {'internship', 'fresher', 'freshers', 'trainee', 'work from home job',
                 'work from home available', 'work from home', 'night shift', 'day shift', 'us shift', 'uk shift',
                 'home based job', 'please refer to job description', 'see job description', 'female', 'male'}
    metadata = metadata or bool(re.fullmatch(r'(?:19|20)\d{2}(?:\s+passout)?|(?:10th|12th)\s+pass(?:\s+job)?|'
                       r'experience:\s*\d+(?:-\d+)?\s*(?:yrs?|years?)|(?:\+?\d[\d -]{8,14}\d)', key))
    if metadata:
        decision, method, reason = 'DECLINED_METADATA', 'EXPLICIT_METADATA_RULE', 'Employment arrangement, shift or candidate-status label; not an atomic skill concept.'
        ids = []
    elif exact:
        decision, ids = 'COVERED', sorted(exact)
        method = 'EXPLICIT_CHANGE_REVIEW' if key in explicit_labels else 'EXACT_LEXICAL_ACCOUNTING'
        reason = 'Complete label matches a retained canonical or approved alias; entity type and CI context guards still apply.'
    elif found:
        decision, ids = 'DECOMPOSED', sorted(found)
        method = 'COMPLETE_LEXICAL_COMPOSITE' if composite_complete else 'PARTIAL_LEXICAL_CONTEXT_REQUIRED'
        reason = ('Delimited label decomposes into existing identities; the whole line is not a new concept.' if composite_complete else
                  'Only source spans resolve; remaining wording is retained for contextual review, not silently counted as covered.')
    else:
        decision, ids, method = 'DECLINED_AMBIGUOUS', [], 'CONTEXT_REQUIRED_NOT_ADMITTED'
        reason = ('No unambiguous retained identity for this source label. It may be a new concept, abbreviation, generic word, typo or crawl fragment; no alias/group/relation is invented.')
    return {**record, 'decision': decision, 'concept_ids': ids, 'reason': reason,
            'review_method': method, 'resolved_spans': spans, 'unresolved_text': '' if exact or metadata else residual,
            'semantic_review_complete': key in explicit_labels,
            'requires_context_review': method in {'PARTIAL_LEXICAL_CONTEXT_REQUIRED', 'CONTEXT_REQUIRED_NOT_ADMITTED'}}


def prepare_review(staging, source, version):
    """Inventory every label, seal explicit changes, and preserve a honest unresolved backlog."""
    plan_path = ROOT / f'data/config/nguyen_remaining_review_v{version}.json'
    plan = read(plan_path)
    base_version = plan['base_version']
    if plan['version'] != version or version == base_version:
        raise ValueError('Explicit new version required')
    base = read(ROOT / f'data/taxonomy_runtime/taxonomy_v{base_version}.json')
    previous = read(ROOT / f'data/config/nguyen_taxonomy_review_v{base_version}.json')
    counts, variants, refs, hashes = inventory_nguyen_skills(source)
    old = {r['normalized_term']: r for r in previous['candidate_reviews']}
    if set(counts) != set(old) or any(counts[k] != old[k]['occurrence_count'] for k in counts):
        raise ValueError('Independent source inventory differs from base ledger; reconcile source drift first')
    rows = copy.deepcopy(validate_artifact(base))
    index = {(r['entity_type'], r['canonical']): r for r in rows}
    reasons, explicit_labels = defaultdict(list), set()
    for change in plan['changes']:
        key = change['entity_type'], change['canonical']
        if change['action'] == 'ADD':
            if key in index:
                raise ValueError('New concept already exists')
            row = dict(concept_id=concept_id(*key), entity_type=key[0], canonical=key[1], aliases=[], group=change['group'], relations=[])
            rows.append(row)
            index[key] = row
        elif change['action'] != 'UPDATE':
            raise ValueError('This review admits only explicit additions or alias updates')
        row = index[key]
        row['aliases'] = sorted(set(row['aliases']) - set(change.get('remove_aliases', [])) | set(change.get('aliases', [])))
        row['group'] = change.get('group', row['group'])
        reasons[row['concept_id']].append(change['reason'])
        explicit_labels.update(normalize(t) for t in [change['canonical'], *change.get('aliases', [])])
    for selection in plan['relations']:
        left = index[selection['entity_type'], selection['source']]
        right = index[selection.get('target_entity_type', selection['entity_type']), selection['target']]
        edge = dict(type=selection['type'], target_concept_id=right['concept_id'])
        if edge in left.get('relations', []):
            raise ValueError('Duplicate proposed edge')
        left.setdefault('relations', []).append(edge)
        reasons[left['concept_id']].append(selection['reason'])
    rows = validate_concepts(rows)
    by_id, terms, canonical_keys = {r['concept_id']: r for r in rows}, defaultdict(set), defaultdict(set)
    for row in rows:
        canonical_keys[normalize(row['canonical'])].add(row['concept_id'])
        for term in [row['canonical'], *row['aliases']]:
            terms[normalize(term)].add(row['concept_id'])
    pattern = compile_corpus_term_pattern(terms)
    candidates = []
    for key in sorted(counts, key=lambda k: (-counts[k], k)):
        record = dict(term=variants[key].most_common(1)[0][0], normalized_term=key,
                      occurrence_count=counts[key], source_files=old[key]['source_files'], source_examples=refs[key],
                      previous_decision=old[key]['decision'])
        candidates.append(remaining_label_review(record, terms, canonical_keys, by_id, pattern, explicit_labels))
    semantic_path = ROOT / f'data/config/nguyen_semantic_review_v{version}.json'
    if semantic_path.exists():
        semantic = read(semantic_path)
        context_path = ROOT / f'data/taxonomy_nguyen_v{base_version}/remaining_jd_context.json'
        base_path = ROOT / f'data/taxonomy_runtime/taxonomy_v{base_version}.json'
        if semantic['base_version'] != base_version or semantic['version'] != version or semantic['base_artifact_sha256'] != file_sha256(base_path) or semantic['context_sha256'] != file_sha256(context_path):
            raise ValueError('Semantic review base/context pin mismatch')
        validate_semantic_batch(read(context_path), base, semantic['label_reviews'])
        selections = {r['normalized_term']: r for r in semantic['label_reviews']}
        for record in candidates:
            choice = selections.get(record['normalized_term'])
            if not choice:
                continue
            record['semantic_review_complete'] = True
            record['semantic_decision'] = choice['decision']
            record['reason'] = choice['reason']
            record['review_method'] = 'EXPLICIT_CONTEXT_SEMANTIC_DECISION'
            ids = [t['concept_id'] for t in choice['targets']]
            if choice['decision'] in {'ALIAS', 'CONCEPT'}:
                if set(ids) != terms.get(record['normalized_term'], set()):
                    raise ValueError('Selected alias is missing or has additional target identities')
                record.update(decision='COVERED', concept_ids=ids, unresolved_text='', requires_context_review=False, metadata=choice.get('metadata', {}))
            elif choice['decision'] == 'COMPOSITE':
                record.update(decision='DECOMPOSED', concept_ids=ids, unresolved_text='', requires_context_review=False,
                              semantic_components=choice['targets'], metadata=choice.get('metadata', {}))
            elif choice['decision'] == 'METADATA':
                record.update(decision='DECLINED_METADATA', concept_ids=[], resolved_spans=[], unresolved_text='', requires_context_review=False,
                              metadata=choice.get('metadata', {}))
            else:
                # A rejected substring must not survive as a resolved semantic target.
                record.update(decision='DECLINED_AMBIGUOUS', concept_ids=[], resolved_spans=[], unresolved_text=record['term'], requires_context_review=True)
    registry = copy.deepcopy(previous['group_registry'])
    linked = {r['concept_id'] for r in rows if r.get('relations')}
    linked.update(e['target_concept_id'] for r in rows for e in r.get('relations', []))
    prior_reviews = {r['concept_id']: r for r in previous['runtime_concept_reviews']}
    reviews = []
    for row in rows:
        old_review = prior_reviews.get(row['concept_id'], {})
        reviews.append({**copy.deepcopy(row), 'status': 'APPROVED', 'relation_review_status': 'REVIEWED',
                        'reason': ' '.join(reasons[row['concept_id']]) or old_review['reason'],
                        'review_basis': f'EXPLICIT_V{version}_CHANGE' if row['concept_id'] in reasons else f'RETAINED_V{base_version}_DECISION',
                        'relation_disposition': 'DIRECT_EDGE_INCIDENT' if row['concept_id'] in linked else 'INDEPENDENT_NO_SUPPORTED_EDGE'})
    decisions = dict(base_runtime_hash=base['runtime_hash'], changes=plan['changes'], relations=plan['relations'],
                     relation_removals=[], alias_transfers=[], review_origin=plan['review_origin'],
                     concept_reviews=[dict(concept_id=r['concept_id'], canonical=r['canonical'], entity_type=r['entity_type'], reason=f'Pinned v{base_version} identity; original review retained unless an explicit change is listed.') for r in base['concepts']],
                     runtime_concept_reviews=reviews, group_registry=registry, candidate_reviews=candidates,
                     require_complete_review=True, source_review_scope=plan['source_scope'],
                     review_plan_sha256=file_sha256(plan_path), source_attribution=previous['source_attribution'])
    validate_supplemental_review(decisions, base, rows, counts)
    path = ROOT / f'data/config/nguyen_taxonomy_review_v{version}.json'
    if (ROOT / f'data/taxonomy_runtime/taxonomy_v{version}.json').exists() and (not path.exists() or read(path) != decisions):
        raise ValueError('Released decisions are immutable; use a new version')
    write(path, decisions)
    audit = staging / f'taxonomy_nguyen_v{version}'
    audit.mkdir(parents=True, exist_ok=True)
    unresolved = [r for r in candidates if r['requires_context_review']]
    write(audit / 'remaining_context_review.json', unresolved)
    summary = dict(version=version, independent_source_inventory=True, skill_source_files=hashes,
                   nonblank_skill_lines=sum(counts.values()), unique_normalized_skill_labels=len(counts),
                   previous_decisions=dict(Counter(r['previous_decision'] for r in candidates)),
                   decisions=dict(Counter(r['decision'] for r in candidates)),
                   review_methods=dict(Counter(r['review_method'] for r in candidates)),
                   explicit_source_labels_reviewed=sum(r['semantic_review_complete'] for r in candidates),
                   requires_context_review=len(unresolved), requires_context_occurrences=sum(r['occurrence_count'] for r in unresolved),
                   new_concepts=sum(c['action']=='ADD' for c in plan['changes']),
                   added_aliases=sum(len(c.get('aliases', [])) for c in plan['changes']),
                   added_relations=len(plan['relations']), all_labels_accounted=True,
                   all_labels_semantically_approved=False,
                   policy='Lexical accounting is not semantic approval. Ambiguous/partial labels remain traceable; no forced group, alias or relation.')
    write(audit / 'source_inventory.json', summary)
    print(json.dumps({k:v for k,v in summary.items() if k!='skill_source_files'}, ensure_ascii=False))


def prepare_v33(staging, source):
    return prepare_review(staging, source, '3.3.0')


def validate_semantic_batch(contexts, base, batch):
    """Validate explicit semantic decisions; lexical coverage never closes a row."""
    source = {r['normalized_term']: r for r in contexts}
    if len(source) != len(contexts):
        raise ValueError('Duplicate context identity')
    concepts = {r['concept_id']: r for r in validate_artifact(base)}
    seen = set()
    allowed = {'RETAIN_AMBIGUOUS', 'ALIAS', 'CONCEPT', 'COMPOSITE', 'METADATA', 'PROPOSE_CONCEPT'}
    for row in batch:
        key = row['normalized_term']
        if key in seen or key not in source:
            raise ValueError('Duplicate or foreign semantic decision')
        seen.add(key)
        if row['decision'] not in allowed or not row.get('reason', '').strip():
            raise ValueError('Explicit semantic decision and reason required')
        if row.get('context_record_hash') != digest(source[key]):
            raise ValueError('Semantic evidence changed; re-review required')
        targets = row.get('targets', [])
        if row['decision'] in {'ALIAS', 'CONCEPT', 'COMPOSITE'} and not targets:
            raise ValueError('Semantic resolution requires typed targets')
        if row['decision'] in {'ALIAS', 'CONCEPT'} and len(targets) != 1:
            raise ValueError('Alias must preserve one identity')
        for target in targets:
            concept = concepts.get(target['concept_id'])
            if row['decision'] == 'CONCEPT':
                if target['entity_type'] not in {c['entity_type'] for c in concepts.values()} or concept or target['concept_id'] != concept_id(target['entity_type'], target['canonical']):
                    raise ValueError('New semantic identity is existing or malformed')
                if any(c['entity_type'] == target['entity_type'] and normalize(c['canonical']) == normalize(target['canonical']) for c in concepts.values()):
                    raise ValueError('New semantic canonical already exists')
                concept = target
            if not concept or (target['entity_type'], target['canonical']) != (concept['entity_type'], concept['canonical']):
                raise ValueError('Semantic target identity/type mismatch')
        if row['decision'] in {'RETAIN_AMBIGUOUS', 'METADATA'} and targets:
            raise ValueError('Unresolved/metadata labels must not resolve by lexical accident')
        if row['decision'] in {'CONCEPT', 'PROPOSE_CONCEPT'} and not row.get('proposed_definition'):
            raise ValueError('New concept requires a distinct semantic definition')
        if row['decision'] == 'CONCEPT' and not row.get('reference_url', '').startswith('https://'):
            raise ValueError('New semantic concept requires a reference source')
        if row.get('group') or row.get('relations'):
            raise ValueError('Source semantic decisions precede concept group/relation review')
    return seen


def semantic_backlog(staging, version):
    """Resume pinned source review without mutating a released taxonomy."""
    plan_path = ROOT / f'data/config/nguyen_semantic_review_v{version}.json'
    plan = read(plan_path)
    if plan['version'] != version or version == plan['base_version']:
        raise ValueError('Review must use a new version')
    base_path = ROOT / f"data/taxonomy_runtime/taxonomy_v{plan['base_version']}.json"
    context_path = ROOT / f"data/taxonomy_nguyen_v{plan['base_version']}/remaining_jd_context.json"
    base, contexts = read(base_path), read(context_path)
    if file_sha256(base_path) != plan['base_artifact_sha256'] or file_sha256(context_path) != plan['context_sha256']:
        raise ValueError('Pinned base/context changed')
    seen = validate_semantic_batch(contexts, base, plan['label_reviews'])
    audit = staging / f'taxonomy_nguyen_v{version}'
    audit.mkdir(parents=True, exist_ok=True)
    reviewed = {r['normalized_term']: r for r in plan['label_reviews']}
    rows = []
    for source in sorted(contexts, key=lambda r: (-r['occurrence_count'], r['normalized_term'])):
        key = source['normalized_term']
        rows.append({**source, 'review_status': 'EXPLICIT_DECISION' if key in seen else 'PENDING',
                     'semantic_decision': reviewed.get(key),
                     'production_runtime_admitted': False})
    write(audit / 'semantic_review_queue.json', rows)
    summary = dict(version=version, base_version=plan['base_version'],
                   source_labels=len(contexts), explicitly_examined=len(seen), pending=len(contexts)-len(seen),
                   examined_occurrences=sum(r['occurrence_count'] for r in contexts if r['normalized_term'] in seen),
                   decisions=dict(Counter(r['decision'] for r in plan['label_reviews'])),
                   base_unchanged=file_sha256(base_path)==plan['base_artifact_sha256'],
                   release_gate='HOLD_SEMANTIC_REVIEW' if len(seen)<len(contexts) else 'REQUIRES_CONCEPT_REVIEW_AND_STAGING',
                   runtime_created=(staging / f'taxonomy_runtime/taxonomy_v{version}.json').exists(), production_runtime_admitted=False, plan_sha256=file_sha256(plan_path),
                   note='An explicit retained ambiguity is an examined source label, never an approved concept or resolved requirement. Proposed aliases/concepts require sealed changes and staging before runtime admission.')
    write(audit / 'semantic_review_progress.json', summary)
    print(json.dumps(summary, ensure_ascii=False))


def sample_remaining_jd_context(staging, source, version):
    """Sample primary JD context for every unresolved label; never approve from frequency."""
    audit = staging / f'taxonomy_nguyen_v{version}'
    candidates = read(ROOT / f'data/config/nguyen_taxonomy_review_v{version}.json')['candidate_reviews']
    pending = {r['normalized_term']:r for r in candidates if r.get('requires_context_review')}
    pattern = compile_corpus_term_pattern(pending)
    source = Path(source)
    files = sorted(p for folder in source.iterdir() if folder.is_dir()
                   and folder.name.casefold() in {'ai', 'ba', 'be', 'data', 'devops', 'game', 'pm', 'qa', 'qc'}
                   for p in folder.glob('*_jd.txt'))
    hashes = {p.relative_to(source).as_posix():file_sha256(p) for p in files}
    contexts, seen = defaultdict(list), defaultdict(set)
    lines = 0
    for path in files:
        print('Context source:', path.relative_to(source), flush=True)
        with path.open(encoding='utf-8-sig', errors='surrogateescape') as stream:
            for number, raw in enumerate(stream, 1):
                text = raw.rstrip('\r\n')
                if not text.strip():
                    continue
                lines += 1
                chars=[]
                for char in text:
                    if 0xDC80 <= ord(char) <= 0xDCFF:
                        byte=bytes([ord(char)-0xDC00])
                        try:
                            char=byte.decode('cp1252')
                        except UnicodeDecodeError:
                            char=byte.decode('latin-1')
                    chars.append(char)
                text=''.join(chars)
                for match in pattern.finditer(text) if pattern else ():
                    key=normalize(match.group())
                    if len(contexts[key]) >= 2:
                        continue
                    unit=digest(normalize(text))
                    if unit in seen[key]:
                        continue
                    seen[key].add(unit)
                    a,b=match.span()
                    contexts[key].append(dict(source_file=path.relative_to(source).as_posix(), line=number,
                        start=a, end=b, surface=match.group(), context=text[max(0,a-100):b+150], unit_hash=unit))
    if any(file_sha256(p)!=hashes[p.relative_to(source).as_posix()] for p in files):
        raise ValueError('JD source changed while sampling')
    rows=[dict(normalized_term=k, term=r['term'], occurrence_count=r['occurrence_count'],
               unresolved_text=r['unresolved_text'], skill_source_examples=r['source_examples'],
               jd_examples=contexts[k], disposition='CONTEXT_REQUIRED_NOT_ADMITTED') for k,r in pending.items()]
    audit.mkdir(parents=True,exist_ok=True)
    write(audit/'remaining_jd_context.json',rows)
    receipt=dict(version=version, primary_jd_files=hashes, nonblank_jd_physical_lines=lines,
                 labels_sampled=len(rows), labels_with_literal_jd_example=sum(bool(r['jd_examples']) for r in rows),
                 max_deduplicated_examples_per_label=2,
                 limitation='Literal non-overlapping samples are context assistance, not a semantic review, frequency measure, gold label or verified JD-document count.')
    write(audit/'remaining_jd_context_summary.json',receipt)
    print(json.dumps({k:v for k,v in receipt.items() if k!='primary_jd_files'},ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['relations', 'seal', 'prepare-v31', 'prepare-v32', 'prepare-v33', 'contexts', 'verify', 'semantic-backlog', 'prepare-review'])
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--version', default='3.0.0')
    parser.add_argument('--source-dir', type=Path, default=Path('E:/Data/Data'))
    args = parser.parse_args()
    if args.mode == 'prepare-review':
        prepare_review(args.data_dir, args.source_dir, args.version)
    elif args.mode == 'semantic-backlog':
        semantic_backlog(args.data_dir, args.version)
    elif args.mode == 'contexts':
        sample_remaining_jd_context(args.data_dir, args.source_dir, args.version)
    elif args.mode == 'prepare-v33':
        prepare_v33(args.data_dir, args.source_dir)
    elif args.mode == 'verify':
        verify(args.data_dir, args.version)
    else:
        {'relations': prepare_relations, 'seal': seal_review, 'prepare-v31': prepare_v31, 'prepare-v32': prepare_v32}[args.mode](args.data_dir)
