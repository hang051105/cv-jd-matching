"""Phase 4E workspace, human-input validation and draft lifecycle. No raw-data I/O."""

import csv
import json
import os
import unicodedata
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .errors import PipelineError
from .hashing import file_sha256, code_fingerprint
from .reporting import atomic_json, atomic_text, recorded_at
from .role_discovery import GROUPS
from .taxonomy_mining import HUMAN_FIELDS, REVIEW_FIELDS
from .taxonomy_mining_rules import ENTITY_TYPES, normalize_term
from .taxonomy_structuring import Issues, structure_taxonomy, output_schemas, concept_statistics

INPUTS = ('review.csv', 'candidates.parquet', 'evidence.parquet')


def verified_semantic_checkpoint(path, expected_sha256, source_evidence):
    """Read a complete, immutable review chain without trusting its projection.

    Completion is evidence accounting, not authorization to publish a taxonomy.
    """
    import hashlib

    path = Path(path)
    if file_sha256(path) != expected_sha256:
        raise PipelineError('Semantic checkpoint hash mismatch')
    checkpoint = json.loads(path.read_text(encoding='utf-8'))
    for pinned_path, expected in checkpoint.get('input_pins', {}).items():
        if not Path(pinned_path).is_file() or file_sha256(pinned_path) != expected:
            raise PipelineError('Pinned semantic input mismatch: ' + pinned_path)
    ledger = path.parent / 'progress_ledger.csv'
    if file_sha256(ledger) != checkpoint.get('progress_ledger_sha256'):
        raise PipelineError('Semantic progress ledger hash mismatch')
    review = checkpoint['proposal_review']
    ordered = review['ordered_proposal_ids']
    if len(set(ordered)) != len(ordered):
        raise PipelineError('Duplicate semantic queue identity')
    encode = lambda value: json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    digest = lambda value: hashlib.sha256(encode(value).encode('utf-8')).hexdigest()
    records = {r['proposal_id']: r for r in review['initial_completed_decisions']}
    batch_paths = sorted((path.parent / 'batches').glob('*.json'))
    if {p.name for p in batch_paths} != set(checkpoint.get('batch_hashes', {})):
        raise PipelineError('Semantic batch inventory mismatch')
    for batch_path in batch_paths:
        if file_sha256(batch_path) != checkpoint['batch_hashes'][batch_path.name]:
            raise PipelineError('Semantic batch hash mismatch: ' + batch_path.name)
        batch = json.loads(batch_path.read_text(encoding='utf-8'))
        if batch.get('batch_id') != batch_path.stem:
            raise PipelineError('Semantic batch identity mismatch')
        seen = set()
        for record in batch['decisions']:
            pid = record['proposal_id']
            if pid in seen or pid not in ordered:
                raise PipelineError('Unknown or duplicate semantic proposal: ' + pid)
            seen.add(pid)
            if pid in records:
                previous = records[pid]
                held = previous.get('status') in ('REVIEWED_INSUFFICIENT_EVIDENCE',
                    'REVIEWED_NEEDS_CONCEPT_VALIDATION', 'PARTIALLY_RESOLVED')
                if (record.get('supersedes_review_sha256') != digest(previous)
                        or not (held or record.get('semantic_correction_reason'))
                        or record.get('evidence') != previous.get('evidence')):
                    raise PipelineError('Invalid semantic correction chain: ' + pid)
            records[pid] = record
    projected = {r['proposal_id']: r for r in review['completed_in_this_checkpoint']}
    if records != projected or len(projected) != len(review['completed_in_this_checkpoint']):
        raise PipelineError('Semantic checkpoint projection differs from immutable batches')
    if set(records) != set(ordered):
        raise PipelineError('Semantic checkpoint has unseen proposals')
    # Six initial records predate the status/occurrence schema. Keep their
    # immutable bytes in the replay above; normalize only the returned view.
    import copy
    initial_ids = {r['proposal_id'] for r in review['initial_completed_decisions']}
    records = copy.deepcopy(records)
    for pid, record in records.items():
        if pid in initial_ids and 'status' not in record:
            if record.get('action') not in ('REJECT_FRAGMENT', 'REJECT_METADATA', 'CONTEXTUAL_ALIGNMENT'):
                raise PipelineError('Unsupported legacy semantic decision: ' + pid)
            record['status'] = 'RESOLVED_CONDITIONAL' if record['action'] == 'CONTEXTUAL_ALIGNMENT' else 'RESOLVED'
        if (record.get('status') not in ('RESOLVED', 'RESOLVED_CONDITIONAL')
                or record.get('unresolved_evidence_ids') or record.get('human_approved') is not False
                or not record.get('semantic_reason')):
            raise PipelineError('Semantic proposal is not terminal: ' + pid)
        evidence = record.get('evidence', [])
        if not evidence or Counter(map(encode, evidence)) != Counter(map(encode, source_evidence.get(pid, []))):
            raise PipelineError('Semantic review evidence differs from corpus: ' + pid)
        occurrences = record.get('occurrence_decisions')
        if occurrences is None:
            targets = record.get('target_concept_ids', [])
            if (record['action'].startswith(('REJECT', 'EXCLUDE')) and targets
                    or not record['action'].startswith(('REJECT', 'EXCLUDE')) and not targets):
                raise PipelineError('Invalid uniform semantic target decision: ' + pid)
            occurrences = []
            for i, item in enumerate(evidence):
                eid = hashlib.sha256(json.dumps({k: item[k] for k in
                    ('proposal_id', 'job_id', 'field', 'start', 'end', 'surface')},
                    sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
                occurrences.append({'evidence_index': i, 'evidence': item, 'evidence_id': eid,
                    'disposition': 'CONTEXTUAL_ALIGNMENT' if targets else record['action'],
                    'target_concept_ids': targets, 'semantic_reason': record['semantic_reason'],
                    'review_scope': 'UNIFORM_EXPLICIT_PROPOSAL_DECISION',
                    'qualifiers': ['No global alias or mandatory conjunction inferred from this alignment.']})
            record['occurrence_decisions'] = occurrences
        if (len(occurrences) != len(evidence)
                or {o.get('evidence_index') for o in occurrences} != set(range(len(evidence)))):
            raise PipelineError('Semantic review must account for every occurrence: ' + pid)
        for occurrence in occurrences:
            item = evidence[occurrence['evidence_index']]
            expected_id = hashlib.sha256(json.dumps({k: item[k] for k in
                ('proposal_id', 'job_id', 'field', 'start', 'end', 'surface')},
                sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
            if (occurrence.get('evidence') != item or occurrence.get('evidence_id') != expected_id
                    or not (occurrence.get('semantic_reason') or occurrence.get('reason'))
                    or not occurrence.get('disposition')):
                raise PipelineError('Invalid semantic occurrence disposition: ' + pid)
            if (occurrence['disposition'] == 'CONTEXTUAL_ALIGNMENT'
                    and not occurrence.get('target_concept_ids')):
                raise PipelineError('Contextual occurrence requires a target: ' + pid)
    if file_sha256(path) != expected_sha256:
        raise PipelineError('Semantic checkpoint changed during verification')
    return records


def apply_reviewed_concept_updates(rows, updates, registry):
    """Apply explicit corrections without renaming stable concept identities."""
    index = {c['concept_id']: c for c in rows}
    audit = []
    seen = set()
    for update in updates:
        cid = update['concept_id']
        concept = index.get(cid)
        if (concept is None or cid in seen or not update.get('reason') or not update.get('sources')
                or concept['canonical'] != update['canonical']):
            raise PipelineError('Invalid or duplicate reviewed concept update')
        seen.add(cid)
        removed = update.get('remove_aliases', [])
        if not set(removed) <= set(concept['aliases']):
            raise PipelineError('Reviewed alias removal is not owned by concept')
        concept['aliases'] = [alias for alias in concept['aliases'] if alias not in removed]
        additions = update.get('add_aliases', [])
        if (not isinstance(additions, list)
                or any(not isinstance(alias, str) or not normalize_term(alias) for alias in additions)):
            raise PipelineError('Invalid reviewed alias addition')
        retained = {normalize_term(name) for name in [concept['canonical'], *concept['aliases']]}
        for alias in additions:
            key = normalize_term(alias)
            if key not in retained:
                concept['aliases'].append(alias)
                retained.add(key)
        if 'group' in update:
            group = registry.get(update['group'], {})
            if (concept['entity_type'] not in group.get('entity_types', [])
                    or not group.get('definition') or not update.get('group_reason')):
                raise PipelineError('Reviewed group update is not registered for entity')
            concept['group'] = update['group']
        for operation in ('remove_relations', 'add_relations'):
            for change in update.get(operation, []):
                target = index.get(change.get('target_concept_id'))
                kind = change.get('type')
                if (target is None or target is concept
                        or kind not in ('RELATED_TO', 'SPECIALIZATION_OF', 'PARENT_OF', 'EQUIVALENT_TO')
                        or not change.get('reason') or not change.get('sources')):
                    raise PipelineError('Invalid reviewed relation correction')
                edge = {'type': kind, 'target_concept_id': target['concept_id']}
                if operation == 'remove_relations' and edge not in concept.get('relations', []):
                    raise PipelineError('Reviewed relation removal does not exist')
                pairs = [(concept, target)]
                if kind in ('RELATED_TO', 'EQUIVALENT_TO'):
                    pairs.append((target, concept))
                elif kind in ('SPECIALIZATION_OF', 'PARENT_OF'):
                    # Change an existing reciprocal hierarchy edge if present;
                    # a one-way hierarchy remains a valid representation.
                    inverse = 'PARENT_OF' if kind == 'SPECIALIZATION_OF' else 'SPECIALIZATION_OF'
                    inverse_edge = {'type': inverse, 'target_concept_id': concept['concept_id']}
                    if inverse_edge in target.get('relations', []):
                        if operation == 'remove_relations':
                            target['relations'].remove(inverse_edge)
                for left, right in pairs:
                    corrected = {'type': kind, 'target_concept_id': right['concept_id']}
                    edges = left.setdefault('relations', [])
                    if operation == 'remove_relations':
                        if corrected in edges:
                            edges.remove(corrected)
                    elif corrected not in edges:
                        edges.append(corrected)
        audit.append(update)
    for update in updates:
        owner = index[update['concept_id']]
        for alias in update.get('add_aliases', []):
            key = normalize_term(alias)
            if any(other['concept_id'] != owner['concept_id']
                   and other['entity_type'] == owner['entity_type']
                   and key in {normalize_term(name) for name in
                               [other['canonical'], *other['aliases']]}
                   for other in rows):
                raise PipelineError('Reviewed alias addition belongs to another concept')
    return audit


def apply_reviewed_concept_merges(rows, merges):
    """Consolidate verified synonyms in the new snapshot, preserving old releases.

    All affected edges are redirected; the returned ID map is also required for
    proposal evidence. This never changes persisted documents from old versions.
    """
    index = {c['concept_id']: c for c in rows}
    redirects = {}
    for merge in merges:
        source = index.get(merge['source_concept_id'])
        target = index.get(merge['target_concept_id'])
        if (source is None or target is None or source is target
                or source['entity_type'] != target['entity_type']
                or source['canonical'] != merge['source'] or target['canonical'] != merge['target']
                or not merge.get('reason') or not merge.get('sources')
                or source['concept_id'] in redirects or target['concept_id'] in redirects
                or source['concept_id'] in redirects.values()):
            raise PipelineError('Invalid, chained or cross-type reviewed concept merge')
        aliases = {normalize_term(a) for a in [target['canonical'], *target['aliases']]}
        for alias in [source['canonical'], *source['aliases']]:
            if normalize_term(alias) not in aliases:
                target['aliases'].append(alias)
                aliases.add(normalize_term(alias))
        target.setdefault('relations', []).extend(source.get('relations', []))
        redirects[source['concept_id']] = target['concept_id']
    rows[:] = [c for c in rows if c['concept_id'] not in redirects]
    for concept in rows:
        edges = set()
        for edge in concept.get('relations', []):
            target_id = redirects.get(edge['target_concept_id'], edge['target_concept_id'])
            if target_id != concept['concept_id']:
                edges.add((edge['type'], target_id))
        if 'relations' in concept:
            concept['relations'] = [{'type': kind, 'target_concept_id': cid} for kind, cid in sorted(edges)]
    return redirects


def apply_reviewed_concept_exclusions(rows, exclusions):
    """Terminally remove explicitly rejected identities and incident edges.

    The source snapshot and reason remain in the correction configuration.
    No exclusion can be inferred from a warning or from missing evidence fields.
    """
    from .hashing import digest

    index = {c['concept_id']: c for c in rows}
    rejected = set()
    audit = []
    for decision in exclusions:
        cid = decision['concept_id']
        c = index.get(cid)
        if (c is None or cid in rejected or decision.get('canonical') != c['canonical']
                or decision.get('concept_hash') != digest(c)
                or not decision.get('reason') or not decision.get('sources')):
            raise PipelineError('Invalid or stale terminal concept exclusion')
        rejected.add(cid)
        audit.append({**decision, 'excluded_concept': c})
    rows[:] = [c for c in rows if c['concept_id'] not in rejected]
    for c in rows:
        if 'relations' in c:
            c['relations'] = [e for e in c['relations'] if e['target_concept_id'] not in rejected]
    return audit


def verify_whole_concept_semantic_audit(concepts, records):
    """Validate explicit semantic review coverage, never infer semantic approval.

    Review reasons and sources are supplied by the reviewer. Passing this
    contract verifies their coverage and snapshot binding, not source truth.
    """
    from .hashing import digest

    by_id = {c['concept_id']: c for c in concepts}
    reviews = {r['concept_id']: r for r in records}
    if len(reviews) != len(records) or set(reviews) != set(by_id):
        raise PipelineError('Whole semantic audit must cover every concept exactly once')
    for cid, concept in by_id.items():
        review = reviews[cid]
        if (review.get('status') != 'APPROVED'
                or review.get('review_actor') != 'CODEX_AGENT'
                or review.get('human_approved') is not False
                or review.get('concept_hash') != digest(concept)
                or not all(review.get(k) for k in ('definition', 'entity_reason', 'group_reason',
                                                  'identity_reason', 'sources', 'completed_at'))):
            raise PipelineError('Incomplete or stale semantic concept review: ' + cid)
        aliases = review.get('alias_decisions', [])
        if (len(aliases) != len(concept['aliases'])
                or {a.get('alias') for a in aliases} != set(concept['aliases'])
                or any(not a.get('reason') or not a.get('sources') for a in aliases)):
            raise PipelineError('Semantic audit must justify every retained alias: ' + cid)
        edges = review.get('relation_decisions', [])
        identity = lambda e: (e.get('type'), e.get('target_concept_id'))
        if (len(edges) != len(concept.get('relations', []))
                or set(map(identity, edges)) != set(map(identity, concept.get('relations', [])))
                or any(not e.get('reason') or not e.get('sources') for e in edges)):
            raise PipelineError('Semantic audit must justify every retained relation: ' + cid)
        if not edges and not review.get('no_relation_reason'):
            raise PipelineError('Semantic audit must explain intentionally absent relations: ' + cid)
    return reviews


def prepare_concept_semantic_review_packets(concepts, approved_ids=(), new_ids=(),
                                            max_concepts=80):
    """Prepare compact grouped evidence work, never create approval records.

    Symmetric edges are displayed once but referenced by every owning concept.
    The explicit reviewer must decide identity, aliases, group and each edge.
    """
    from .hashing import digest

    if not isinstance(max_concepts, int) or max_concepts < 1:
        raise PipelineError('Invalid semantic packet size')
    index = {c['concept_id']: c for c in concepts}
    if len(index) != len(concepts):
        raise PipelineError('Duplicate concept in semantic packet input')
    if not set(approved_ids) <= set(index) or not set(new_ids) <= set(index):
        raise PipelineError('Unknown semantic packet concept identity')
    edges = {}
    grouped = {}
    for concept in concepts:
        if concept['concept_id'] in approved_ids:
            continue
        references = []
        for edge in concept.get('relations', []):
            target = index.get(edge['target_concept_id'])
            if target is None:
                raise PipelineError('Dangling semantic packet relation')
            a, b = concept['concept_id'], target['concept_id']
            if edge['type'] in ('RELATED_TO', 'EQUIVALENT_TO'):
                a, b = sorted((a, b))
            key = digest([edge['type'], a, b])
            references.append(key)
            edges[key] = {'type': edge['type'], 'source_concept_id': a,
                          'target_concept_id': b, 'source': index[a]['canonical'],
                          'target': index[b]['canonical'],
                          'entity_types': [index[a]['entity_type'], index[b]['entity_type']]}
        row = {k: concept[k] for k in ('concept_id', 'canonical', 'entity_type', 'group', 'aliases')}
        row.update(concept_hash=digest(concept), relation_refs=sorted(set(references)),
                   new_concept=concept['concept_id'] in new_ids)
        grouped.setdefault((concept['entity_type'], concept['group']), []).append(row)
    packets = []
    for kind, group in sorted(grouped):
        ordered = sorted(grouped[kind, group],
                         key=lambda c: (not c['new_concept'], not bool(c['aliases']),
                                        -len(c['relation_refs']), c['canonical'].casefold()))
        for start in range(0, len(ordered), max_concepts):
            selected = ordered[start:start + max_concepts]
            keys = {r for c in selected for r in c['relation_refs']}
            packets.append({'entity_type': kind, 'group': group, 'concepts': selected,
                            'relations': {k: edges[k] for k in sorted(keys)},
                            'new_concept_count': sum(c['new_concept'] for c in selected)})
    packets.sort(key=lambda p: (-p['new_concept_count'], p['entity_type'], p['group'],
                               p['concepts'][0]['canonical'].casefold()))
    return {'status': 'PREPARED_NOT_REVIEWED', 'snapshot_hash': digest(concepts),
            'concept_count': sum(len(p['concepts']) for p in packets),
            'unique_relation_count': len(edges), 'packets': packets}


def prepare_semantic_review_matrix(concepts, registry, approved_ids=(), prior_reviews=()):
    """Build one hash-bound inventory; warnings are routing signals, not decisions."""
    from .hashing import digest

    packets = prepare_concept_semantic_review_packets(concepts, max_concepts=200)
    approved = set(approved_ids)
    index = {c['concept_id']: c for c in concepts}
    if not approved <= set(index):
        raise PipelineError('Unknown approved matrix concept')
    prior = {r['concept_id']: r for r in prior_reviews}
    if len(prior) != len(prior_reviews):
        raise PipelineError('Duplicate prior matrix review')
    owners = {}
    for c in concepts:
        for term in [c['canonical'], *c['aliases']]:
            owners.setdefault((c['entity_type'], normalize_term(term)), set()).add(c['concept_id'])
    matrix, aliases, relations = [], [], {}
    for p in packets['packets']:
        relations.update(p['relations'])
        for row in p['concepts']:
            c = index[row['concept_id']]
            group = registry.get(c['group'], {})
            warnings = []
            if c['entity_type'] not in group.get('entity_types', []):
                warnings.append('GROUP_TYPE_MISMATCH')
            if len(c['canonical']) <= 4:
                warnings.append('SHORT_CANONICAL_REVIEW_CONTEXT')
            if any(len(owners[c['entity_type'], normalize_term(t)]) > 1
                   for t in [c['canonical'], *c['aliases']]):
                warnings.append('OWNER_COLLISION')
            review = prior.get(c['concept_id'])
            if review and review.get('concept_hash') != row['concept_hash']:
                warnings.append('STALE_PRIOR_REVIEW')
                review = None
            row.update(status='PRIOR_APPROVED' if c['concept_id'] in approved else 'UNREVIEWED',
                       group_definition=group.get('definition'), warnings=warnings,
                       decision=None, evidence_refs=review.get('sources', []) if review else [],
                       prior_review_hash=digest(review) if review else None, reason=None)
            matrix.append(row)
            for a in c['aliases']:
                aliases.append(dict(owner_id=c['concept_id'], owner=c['canonical'],
                                    owner_hash=row['concept_hash'], entity_type=c['entity_type'],
                                    alias=a, alias_id=digest([c['concept_id'], a]),
                                    decision=None, evidence_refs=[], reason=None))
    for edge in relations.values():
        edge.update(decision=None, evidence_refs=[], reason=None,
                    endpoint_hashes=[digest(index[edge['source_concept_id']]),
                                     digest(index[edge['target_concept_id']])])
    return dict(status='PREPARED_NOT_REVIEWED', snapshot_hash=packets['snapshot_hash'],
                registry_hash=digest(registry),
                concepts=matrix, aliases=aliases, relations=relations,
                groups=registry, packets=packets['packets'])


def commit_concept_semantic_audit_batch(root, batch_id, concepts, records):
    """Persist reviewer-authored concept decisions; schema checks never approve them."""
    import re
    from .hashing import digest

    root = Path(root)
    if not re.fullmatch(r'concept_batch_[0-9]{4}_[a-z0-9_]+', batch_id) or not records:
        raise PipelineError('Invalid concept semantic batch identity')
    by_id = {c['concept_id']: c for c in concepts}
    incoming = {r['concept_id']: r for r in records}
    if len(incoming) != len(records) or not set(incoming) <= set(by_id):
        raise PipelineError('Duplicate or unknown concept semantic review')
    for cid, record in incoming.items():
        if record.get('status') == 'APPROVED':
            verify_whole_concept_semantic_audit([by_id[cid]], [record])
        elif (record.get('status') != 'SEMANTIC_BLOCKED'
              or record.get('concept_hash') != digest(by_id[cid])
              or not record.get('blocking_questions') or not record.get('sources_needed')
              or record.get('human_approved') is not False):
            raise PipelineError('Invalid blocked concept review: ' + cid)
    directory = root / 'concept_semantic_batches'
    checkpoint_path = root / 'checkpoint.json'
    checkpoint = json.loads(checkpoint_path.read_text(encoding='utf-8'))
    state = checkpoint.get('whole_concept_semantic_audit', {})
    pins = state.get('batch_hashes', {})
    existing = sorted(directory.glob('*.json'))
    if {p.name for p in existing} != set(pins):
        raise PipelineError('Concept semantic batch inventory mismatch')
    latest = {}
    for path in existing:
        if file_sha256(path) != pins[path.name]:
            raise PipelineError('Concept semantic batch hash mismatch')
        batch = json.loads(path.read_text(encoding='utf-8'))
        if batch['batch_id'] != path.stem:
            raise PipelineError('Concept semantic batch name mismatch')
        for record in batch['records']:
            cid = record['concept_id']
            if cid in latest and record.get('supersedes_audit_hash') != digest(latest[cid]):
                raise PipelineError('Concept semantic correction chain mismatch')
            latest[cid] = record
    path = directory / (batch_id + '.json')
    if path.exists():
        raise PipelineError('Concept semantic batch is immutable')
    for cid, record in incoming.items():
        if cid in latest and record.get('supersedes_audit_hash') != digest(latest[cid]):
            raise PipelineError('Concept semantic correction needs prior review hash')
    batch = {'batch_id': batch_id, 'snapshot_hash': digest(concepts), 'records': records}
    directory.mkdir(parents=True, exist_ok=True)
    atomic_json(path, batch)
    latest.update(incoming)
    pins = {**pins, path.name: file_sha256(path)}
    current = {cid: r for cid, r in latest.items()
               if cid in by_id and r['concept_hash'] == digest(by_id[cid])}
    approved = sorted(cid for cid, r in current.items() if r['status'] == 'APPROVED')
    blocked = sorted(cid for cid, r in current.items() if r['status'] == 'SEMANTIC_BLOCKED')
    state = {'status': 'IN_PROGRESS', 'projected_concept_count': len(concepts),
             'snapshot_hash': digest(concepts), 'batch_hashes': pins,
             'approved_concept_ids': approved, 'blocked_concept_ids': blocked,
             'unaudited_concept_ids': sorted(set(by_id) - set(current)),
             'stale_or_removed_concept_ids': sorted(set(latest) - set(current)),
             'resume_instruction': 'Read the next unaudited concept and all aliases/edges; supply explicit semantic decisions. Revalidate stale records against changed hashes. Never infer approval from this projection.'}
    checkpoint['whole_concept_semantic_audit'] = state
    for name, key in [('FINAL_ALIAS_AUDIT.json', 'alias_decisions'),
                      ('FINAL_RELATION_AUDIT.json', 'relation_decisions')]:
        atomic_json(root / name, {'status': 'IN_PROGRESS', 'snapshot_hash': digest(concepts),
            'records': [{'concept_id': cid, 'concept_hash': r['concept_hash'],
                         'audit_status': r['status'], key: r.get(key, [])}
                        for cid, r in sorted(latest.items())]})
    atomic_json(root / 'FINAL_CONCEPT_SEMANTIC_AUDIT.json',
                {**state, 'records': [latest[cid] for cid in sorted(latest)]})
    atomic_json(checkpoint_path, checkpoint)
    return state


def project_reviewed_relation_audit(records, concepts, redirects):
    """Bind historical relation decisions to their final snapshot identities."""
    index = {concept['concept_id']: concept for concept in concepts}
    for record in records:
        source, target = record['source_concept_id'], record['target_concept_id']
        record['original_source_concept_id'] = source
        record['original_target_concept_id'] = target
        record['source_concept_id'] = redirects.get(source, source)
        record['target_concept_id'] = redirects.get(target, target)
        if record['source_concept_id'] not in index or record['target_concept_id'] not in index:
            raise PipelineError('Reviewed relation audit references missing final concept')
        edge = {'type': record['type'], 'target_concept_id': record['target_concept_id']}
        record['retained_in_final_snapshot'] = edge in index[record['source_concept_id']].get('relations', [])
    return records


def apply_reviewed_identity_replacements(rows, replacements):
    """Correct a verified canonical spelling only in the new snapshot."""
    import copy
    from .taxonomy_release_validation import concept_id

    merges = []
    for replacement in replacements:
        source = next((c for c in rows if c['concept_id'] == replacement['source_concept_id']), None)
        if (source is None or source['canonical'] != replacement['source']
                or not replacement.get('reason') or not replacement.get('sources')
                or not replacement.get('definition') or not replacement.get('target')):
            raise PipelineError('Invalid reviewed identity replacement')
        if any(c is not source and c['entity_type'] == source['entity_type'] and normalize_term(replacement['target'])
               in {normalize_term(t) for t in [c['canonical'], *c['aliases']]} for c in rows):
            raise PipelineError('Replacement identity already exists; use an explicit merge')
        discarded = replacement.get('discard_aliases', [])
        if (not isinstance(discarded, list)
                or not set(discarded) <= {source['canonical'], *source['aliases']}
                or any(normalize_term(a) == normalize_term(replacement['target']) for a in discarded)):
            raise PipelineError('Invalid replacement alias rejection')
        target = copy.deepcopy(source)
        target.update(canonical=replacement['target'],
                      concept_id=concept_id(source['entity_type'], replacement['target']), aliases=[])
        rows.append(target)
        merges.append({**replacement, 'target_concept_id': target['concept_id']})
    redirects = apply_reviewed_concept_merges(rows, merges)
    # Incorrect source names (for example a false vendor prefix) are provenance,
    # not approved synonyms of the corrected identity.
    by_id = {c['concept_id']: c for c in rows}
    for replacement in replacements:
        target = by_id[redirects[replacement['source_concept_id']]]
        discarded = set(replacement.get('discard_aliases', []))
        target['aliases'] = [a for a in target['aliases'] if a not in discarded]
    return redirects


def commit_semantic_batch(folder, batch_id, decisions):
    """Commit immutable evidence-backed agent decisions; rebuild crash-safe projections.

    Batch files are authoritative. A crash between projection writes is recovered
    by replaying the identical batch, never by overwriting an earlier decision.
    This records review progress only and cannot authorize a release.
    """
    import hashlib
    import io
    import re

    folder = Path(folder)
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', batch_id):
        raise PipelineError('Invalid semantic batch ID')
    checkpoint_path = folder / 'checkpoint.json'
    checkpoint = json.loads(checkpoint_path.read_text(encoding='utf-8'))
    for path, expected in checkpoint.get('input_pins', {}).items():
        if not Path(path).is_file() or file_sha256(path) != expected:
            raise PipelineError('Pinned semantic input mismatch: ' + path)
    source_evidence = None
    evidence_paths = [Path(path) for path in checkpoint.get('input_pins', {})
        if Path(path).as_posix().endswith('it_scope_v2/taxonomy_mining/evidence.parquet')]
    if evidence_paths:
        import pyarrow.parquet as pq
        source_evidence = {}
        for evidence in pq.read_table(evidence_paths[0]).to_pylist():
            source_evidence.setdefault(evidence['proposal_id'], []).append(evidence)
    queue_ids = set(checkpoint['proposal_review']['ordered_proposal_ids'])
    initial = checkpoint['proposal_review'].get('initial_completed_decisions')
    if initial is None:
        initial = checkpoint['proposal_review']['completed_in_this_checkpoint']
    records = {r['proposal_id']: r for r in initial}
    def review_digest(record):
        return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False,
            separators=(',', ':')).encode('utf-8')).hexdigest()

    def valid_resolution(previous, current):
        held = previous.get('status') in ('REVIEWED_INSUFFICIENT_EVIDENCE',
                    'REVIEWED_NEEDS_CONCEPT_VALIDATION', 'PARTIALLY_RESOLVED')
        correction = (previous.get('status') in ('RESOLVED', 'RESOLVED_CONDITIONAL')
                and isinstance(current.get('semantic_correction_reason'), str)
                and bool(current['semantic_correction_reason'].strip()))
        return ((held or correction)
                and current.get('supersedes_review_sha256') == review_digest(previous)
                and current.get('evidence') == previous.get('evidence')
                and current.get('status') in ('RESOLVED', 'RESOLVED_CONDITIONAL')
                and not current.get('unresolved_evidence_ids'))
    paths = {pid: str(checkpoint_path) for pid in records}
    batch_path = folder / 'batches' / (batch_id + '.json')
    for path in sorted((folder / 'batches').glob('*.json')):
        expected_hash = checkpoint.get('batch_hashes', {}).get(path.name)
        if expected_hash and file_sha256(path) != expected_hash:
            raise PipelineError('Committed batch hash mismatch: ' + path.name)
        if not expected_hash and path != batch_path:
            raise PipelineError('Unregistered batch requires explicit replay: ' + path.name)
        for record in json.loads(path.read_text(encoding='utf-8'))['decisions']:
            pid = record['proposal_id']
            if pid in records and not valid_resolution(records[pid], record):
                raise PipelineError('Duplicate committed proposal: ' + pid)
            records[pid] = record
            paths[pid] = str(path)
    incoming = set()
    for record in decisions:
        pid = record['proposal_id']
        if pid not in queue_ids or pid in incoming:
            raise PipelineError('Unknown or duplicate proposal: ' + pid)
        incoming.add(pid)
        if checkpoint.get('terminal_review_policy', {}).get('policy') == 'KEEP_VERIFIED_EXCLUDE_UNSUPPORTED':
            if record.get('status') not in ('RESOLVED', 'RESOLVED_CONDITIONAL') or record.get('unresolved_evidence_ids'):
                raise PipelineError('Terminal review requires final occurrence dispositions: ' + pid)
        if not record.get('evidence') or not record.get('semantic_reason'):
            raise PipelineError('Evidence and semantic reason required: ' + pid)
        if source_evidence is not None:
            encode = lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False)
            observed = sorted(encode(row) for row in record['evidence'])
            expected = sorted(encode(row) for row in source_evidence.get(pid, []))
            if observed != expected:
                raise PipelineError('Complete original evidence required: ' + pid)
        occurrences = record.get('occurrence_decisions')
        if occurrences is not None:
            if (len(occurrences) != len(record['evidence'])
                    or {item.get('evidence_index') for item in occurrences}
                    != set(range(len(record['evidence'])))):
                raise PipelineError('Every occurrence needs one disposition: ' + pid)
            evidence_ids = set()
            for item in occurrences:
                evidence = record['evidence'][item['evidence_index']]
                if item.get('evidence') != evidence:
                    raise PipelineError('Occurrence evidence mismatch: ' + pid)
                expected_id = hashlib.sha256(json.dumps({key: evidence[key] for key in
                    ('proposal_id', 'job_id', 'field', 'start', 'end', 'surface')},
                    sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
                if item.get('evidence_id') != expected_id or expected_id in evidence_ids:
                    raise PipelineError('Invalid or duplicate occurrence ID: ' + pid)
                evidence_ids.add(expected_id)
                if item.get('disposition') == 'CONTEXTUAL_ALIGNMENT' and not item.get('target_concept_ids'):
                    raise PipelineError('Contextual occurrence needs target: ' + pid)
            if not set(record.get('unresolved_evidence_ids', [])) <= evidence_ids:
                raise PipelineError('Unknown unresolved evidence ID: ' + pid)
        if record.get('human_approved') is not False:
            raise PipelineError('Agent decisions must not claim human approval')
        if (pid in records and (paths[pid] != str(batch_path) or records[pid] != record)
                and not valid_resolution(records[pid], record)):
            raise PipelineError('Completed decision is immutable: ' + pid)
    payload = {'batch_id': batch_id, 'decisions': decisions}
    if batch_path.exists():
        if json.loads(batch_path.read_text(encoding='utf-8')) != payload:
            raise PipelineError('Batch is immutable: ' + batch_id)
    else:
        atomic_json(batch_path, payload)
    for record in decisions:
        records[record['proposal_id']] = record
        paths[record['proposal_id']] = str(batch_path)
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=['proposal_id', 'status', 'decision',
        'evidence_hash', 'review_output_path', 'completed_at'])
    writer.writeheader()
    for pid in checkpoint['proposal_review']['ordered_proposal_ids']:
        if pid not in records:
            continue
        record = records[pid]
        digest = hashlib.sha256(json.dumps(record['evidence'], ensure_ascii=False,
            sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
        writer.writerow(dict(proposal_id=pid, status=record.get('status', 'RESOLVED'),
            decision=record['action'], evidence_hash=digest,
            review_output_path=paths[pid], completed_at=record.get('completed_at', 'LEGACY_CHECKPOINT')))
    atomic_text(folder / 'progress_ledger.csv', output.getvalue())
    review = checkpoint['proposal_review']
    review['initial_completed_decisions'] = initial
    review['completed_in_this_checkpoint'] = list(records.values())
    remaining = [pid for pid in review['ordered_proposal_ids'] if pid not in records]
    review['remaining_in_checkpoint'] = len(remaining)
    review['remaining_unseen'] = len(remaining)
    review['reviewed_unresolved_ids'] = [pid for pid, r in records.items()
        if r.get('status') in ('REVIEWED_INSUFFICIENT_EVIDENCE', 'REVIEWED_NEEDS_CONCEPT_VALIDATION', 'PARTIALLY_RESOLVED')
        or r.get('unresolved_evidence_ids')]
    review['unresolved_count'] = len(remaining) + len(review['reviewed_unresolved_ids'])
    review['next_proposal_id'] = remaining[0] if remaining else None
    review['last_committed_batch'] = batch_id
    checkpoint.setdefault('batch_hashes', {})[batch_path.name] = file_sha256(batch_path)
    checkpoint['progress_ledger_sha256'] = file_sha256(folder / 'progress_ledger.csv')
    atomic_json(checkpoint_path, checkpoint)
    atomic_text(folder / 'CHECKPOINT.md', '\n'.join([
        '# Taxonomy semantic review — checkpoint', '',
        'Status: IN_PROGRESS. Hồ sơ review không phải artifact release hay semantic PASS toàn bộ.', '',
        f'- Review records đã commit: {len(records)}',
        f'- Chưa xem: {len(remaining)}',
        f"- Đã xem nhưng chưa resolve: {len(review['reviewed_unresolved_ids'])}",
        f"- Tổng chưa resolve: {review['unresolved_count']}",
        f'- Batch cuối: {batch_id}',
        f"- ID chưa xem tiếp theo theo tần suất: {review['next_proposal_id']}", '',
        '## Resume', '',
        'Đọc checkpoint.json; xác minh input_pins, code_pins, batch_hashes và progress_ledger_sha256. '
        'Lấy ordered_proposal_ids trừ mọi ID trong completed_in_this_checkpoint để duyệt phần chưa xem. '
        'reviewed_unresolved_ids là danh sách phải xác minh tiếp, không được coi là đã PASS.', '',
        'Batch JSON là hồ sơ evidence/provenance bất biến; progress_ledger.csv là projection. '
        'commit_semantic_batch trong data_pipeline/taxonomy_review.py replay đúng batch cũ để khôi phục '
        'projection sau gián đoạn. Không sửa quyết định cũ; vòng xác minh bổ sung cần hồ sơ riêng.', '',
        'concept_change mới chỉ là quyết định staging, chưa nhập runtime. '
        'Không build/publish trước coverage, full semantic audit, regression và Mongo integration. '
        'Giữ nguyên artifact lịch sử và runtime 3.3.0.', '',
    ]))
    return len(remaining)


def close_reviewed_semantic_cases(folder, batch_id):
    """Close previously inspected cases conservatively, retaining resolved occurrences.

    This is a disposition of already recorded uncertainty, not a new semantic
    approval. It never creates concepts, aliases, or relations from a pending case.
    """
    import copy
    import hashlib

    folder = Path(folder)
    checkpoint = json.loads((folder / 'checkpoint.json').read_text(encoding='utf-8'))
    held = set(checkpoint['proposal_review']['reviewed_unresolved_ids'])
    decisions = []
    for old in checkpoint['proposal_review']['completed_in_this_checkpoint']:
        if old['proposal_id'] not in held:
            continue
        current = copy.deepcopy(old)
        occurrences = current.get('occurrence_decisions', [])
        for item in occurrences:
            if item.get('disposition') == 'UNRESOLVED':
                item['disposition'] = 'EXCLUDE_INSUFFICIENT_EVIDENCE'
                item['target_concept_ids'] = []
                item['reason'] = ('Excluded from this candidate under terminal review policy: '
                    + item['reason'])
        targets = sorted({cid for item in occurrences
            if item.get('disposition') == 'CONTEXTUAL_ALIGNMENT'
            for cid in item.get('target_concept_ids', [])})
        current.update(status='RESOLVED_CONDITIONAL' if targets else 'RESOLVED',
            action='CONTEXTUAL_ALIGNMENT' if targets else 'EXCLUDE_INSUFFICIENT_EVIDENCE',
            target_concept_ids=targets, unresolved_evidence_ids=[],
            semantic_reason=('Final disposition: keep only previously resolved occurrences; '
                'exclude the unsupported remainder from this release. Prior findings: '
                + old['semantic_reason']),
            review_method='TERMINAL_DISPOSITION_OF_PREVIOUS_CONTEXT_REVIEW',
            completed_at=recorded_at(), human_approved=False,
            supersedes_review_sha256=hashlib.sha256(json.dumps(old, sort_keys=True,
                ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest())
        current.pop('concept_change', None)
        current['runtime_alias_changes'] = []
        current['relation_change'] = 'NONE'
        if not targets:
            current['resolved_entity_type'] = None
            current['group'] = []
            current['relations_reviewed'] = {}
        decisions.append(current)
    if not decisions:
        return checkpoint['proposal_review']['remaining_unseen']
    return commit_semantic_batch(folder, batch_id, decisions)
DECISIONS = {'ACCEPT', 'REJECT', 'MERGE', 'NEEDS_FIX'}
ERROR_COUNTERS = ('canonical_collision', 'alias_collision', 'invalid_merge', 'invalid_group', 'tampered_row',
                  'missing_proposal', 'extra_proposal', 'duplicate_proposal', 'invalid_decision', 'invalid_entity_type',
                  'invalid_canonical', 'invalid_reject_fields', 'invalid_review_schema')


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        return reader.fieldnames or [], list(reader)


def verify_mining(folder):
    import pyarrow.parquet as pq

    manifest_path = folder / 'summary.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest.get('status') != 'completed' or manifest.get('step') != 'phase4d':
        raise PipelineError('Completed Phase 4D manifest required')
    hashes = {'summary.json': file_sha256(manifest_path)}
    for name in INPUTS:
        hashes[name] = file_sha256(folder / name)
        if hashes[name] != manifest.get('output_hashes', {}).get(name):
            raise PipelineError(f'Phase 4D hash mismatch: {name}')
    fields, rows = read_csv(folder / 'review.csv')
    if len(fields) != len(set(fields)) or not set(REVIEW_FIELDS) <= set(fields):
        raise PipelineError('Phase 4D review schema mismatch')
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise PipelineError('Malformed Phase 4D review rows')
    if any(any(row[field].strip() for field in HUMAN_FIELDS) for row in rows):
        raise PipelineError('Phase 4D machine review must have blank human fields')
    baseline = {row['proposal_id']: row for row in rows}
    candidates_list = pq.read_table(folder / 'candidates.parquet').to_pylist()
    candidates = {row['proposal_id']: row for row in candidates_list}
    expected = manifest['proposal_count']
    if (len(rows) != expected or len(baseline) != expected or len(candidates_list) != expected
            or set(candidates) != set(baseline)):
        raise PipelineError('Phase 4D proposal IDs/count mismatch')
    for pid, candidate in candidates.items():
        if (not pid or candidate['suggested_entity_type'] not in ENTITY_TYPES or candidate.get('review_status') != 'PENDING'
                or not isinstance(candidate['observed_variants'], list)
                or any(not isinstance(v, str) for v in candidate['observed_variants'])):
            raise PipelineError(f'Invalid Phase 4D proposal: {pid}')
        for field in ('term', 'normalized_term', 'suggested_entity_type', 'document_frequency', 'occurrence_count'):
            if str(candidate[field]) != baseline[pid][field]:
                raise PipelineError(f'Phase 4D review/candidate mismatch: {pid}/{field}')
    evidence = pq.read_table(folder / 'evidence.parquet', columns=['proposal_id', 'job_id']).to_pylist()
    if len(evidence) != manifest['evidence_count']:
        raise PipelineError('Phase 4D evidence count mismatch')
    for row in evidence:
        if row['proposal_id'] not in candidates or not isinstance(row['job_id'], str) or not row['job_id']:
            raise PipelineError('Invalid Phase 4D evidence reference')
    return hashes, fields, baseline, candidates, evidence


def validate_review(fields, rows, baseline, source_fields, issues):
    if len(fields) != len(set(fields)) or set(fields) != set(source_fields):
        issues.add('invalid_review_schema', 'CSV columns differ from machine artifact')
    seen, valid_rows = set(), {}
    for index, row in enumerate(rows, 2):
        pid = row.get('proposal_id')
        if pid in seen:
            issues.add('duplicate_proposal', pid)
            continue
        seen.add(pid)
        if pid not in baseline:
            issues.add('extra_proposal', pid or f'blank ID at CSV line {index}')
            continue
        if None in row or any(row.get(field) is None for field in source_fields):
            issues.add('tampered_row', f'{pid}: malformed CSV row')
            continue
        changed = [field for field in source_fields if field not in HUMAN_FIELDS and row.get(field) != baseline[pid][field]]
        if changed:
            issues.add('tampered_row', f'{pid}: {", ".join(changed)}')
        valid_rows[pid] = row
    for pid in sorted(set(baseline) - seen):
        issues.add('missing_proposal', pid)
    counts = Counter((row['decision'].strip() or 'PENDING') for row in valid_rows.values())
    statistics = {'input_proposals': len(baseline), 'reviewed_count': sum(counts[d] for d in DECISIONS),
                  'pending_count': counts['PENDING'], 'accepted_count': counts['ACCEPT'], 'merged_count': counts['MERGE'],
                  'rejected_count': counts['REJECT'], 'needs_fix_count': counts['NEEDS_FIX']}
    entries = {}
    for pid, row in sorted(valid_rows.items()):
        decision = row['decision'].strip()
        if not decision:
            continue
        if decision not in DECISIONS:
            issues.add('invalid_decision', f'{pid}: {decision}')
            continue
        confirmed = row['entity_type_confirmed'].strip()
        kind = confirmed or row['suggested_entity_type']
        if kind not in ENTITY_TYPES:
            issues.add('invalid_entity_type', f'{pid}: {kind}')
            continue
        if decision == 'NEEDS_FIX':
            continue
        canonical = row['canonical_name'].strip() or (row['term'] if decision == 'ACCEPT' else '')
        if decision == 'REJECT':
            if any(row[f].strip() for f in ('canonical_name', 'aliases', 'group')):
                issues.add('invalid_reject_fields', f'{pid}: REJECT canonical/aliases/group must be blank')
        elif not normalize_term(canonical):
            issues.add('invalid_merge' if decision == 'MERGE' else 'invalid_canonical', f'{pid}: canonical is required')
            continue
        group = row['group'].strip()
        # TaxonomyConcept.group is an optional string, with no non-ROLE registry.
        # Preserve explicit reviewer labels; never invent or infer group values.
        if group and ((kind == 'ROLE' and group not in GROUPS) or '|' in group
                      or any(unicodedata.category(c) == 'Cc' for c in group)):
            issues.add('invalid_group', f'{pid}: {group}')
        aliases = [value.strip() for value in row['aliases'].split('|') if value.strip()]
        entries[pid] = {**row, 'decision': decision, 'entity_type': kind, 'canonical': canonical,
                        'group': group, 'aliases': aliases}
    return entries, statistics


@contextmanager
def review_lock(data):
    data.mkdir(parents=True, exist_ok=True)
    path = data / '.phase4e.lock'
    try:
        stream = path.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise PipelineError(f'Phase 4E lock exists: {path}') from exc
    try:
        with stream:
            stream.write(f'pid={os.getpid()}\n')
        yield
    finally:
        path.unlink(missing_ok=True)


def review_report(summary):
    lines = ['# Phase 4E — Human review and taxonomy draft', '', f"Status: {summary['status']}",
             'Human-reviewed draft only; no taxonomy version, publish, MongoDB or runtime cache.', '']
    for key in ('input_proposals', 'reviewed_count', 'pending_count', 'accepted_count', 'merged_count', 'rejected_count',
                'needs_fix_count', 'taxonomy_concept_count', 'alias_count', 'concepts_with_group', 'concepts_without_group',
                'cross_type_canonical_count'):
        lines.append(f'- {key}: {summary.get(key, 0)}')
    lines += ['', '## Review instructions', '', 'Edit only: ' + ', '.join(HUMAN_FIELDS) + '.',
              'Decisions: ACCEPT / REJECT / MERGE / NEEDS_FIX; blank is PENDING.',
              'ACCEPT defaults: type = suggested_entity_type; canonical = term.',
              'MERGE needs the canonical of a same-type ACCEPT target; chains are forbidden.',
              'Manual aliases use |. REJECT canonical/aliases/group must be blank.',
              'ROLE group, if supplied: ' + ', '.join(GROUPS) + '.',
              'Other group values are optional explicit reviewer labels, consistent with the existing string model; no registry is inferred.',
              'Blank group remains unset. Phase 4F must validate runtime group references.',
              'Do not edit machine columns. Rows may be reordered.',
              'Pending/NEEDS_FIX/conflicts block build. Existing draft files on a blocked/failed run are previous artifacts, not current results.',
              'Document frequency uses unique job IDs across source proposals; evidence count counts physical evidence rows.',
              '', '## Counts by type', '']
    lines += [f'- {kind}: {count}' for kind, count in summary.get('counts_by_type', {}).items()]
    lines += ['', '## Validation errors (at most 20 examples/category)', '']
    for category, samples in summary.get('error_samples', {}).items():
        lines += [f"### {category}: {summary.get(category + '_count', 0)}", '']
        lines += ['- ' + value.replace('\n', ' ').replace('\r', ' ') for value in samples]
    if summary.get('error'):
        lines += ['', 'Error: ' + summary['error']]
    lines += ['', '## Cross-type canonical audit (not automatically merged)', '']
    lines += [f'- {key}: {", ".join(types)}' for key, types in list(summary.get('cross_type_samples', {}).items())[:20]]
    return '\n'.join(lines) + '\n'


def publish_summary(destination, summary):
    atomic_text(destination / 'REPORT.md', review_report(summary))
    summary['output_hashes'] = {name: file_sha256(destination / name) for name in
                              ('review_working.csv', 'taxonomy_draft.parquet', 'rejected_proposals.parquet', 'REPORT.md')
                              if (destination / name).exists()}
    atomic_json(destination / 'summary.json', summary)


def run_taxonomy_review(data, *, build=False, progress=lambda message: None):
    import pyarrow as pa
    import pyarrow.parquet as pq

    data = Path(data).resolve()
    source, destination = data / 'taxonomy_mining', data / 'taxonomy_review'
    working = destination / 'review_working.csv'
    summary_path = destination / 'summary.json'
    with review_lock(data):
        summary = {'step': 'phase4e', 'status': 'reviewing', 'recorded_at': recorded_at(),
                   **{name + '_count': 0 for name in ERROR_COUNTERS},
                   'input_proposals': 0, 'reviewed_count': 0, 'pending_count': 0, 'accepted_count': 0,
                   'merged_count': 0, 'rejected_count': 0, 'needs_fix_count': 0, 'cross_type_canonical_count': 0,
                   **concept_statistics([]), 'input_hashes': {}, 'review_working_hash': None, 'output_hashes': {},
                   'code_fingerprint': {}}
        try:
            previous = json.loads(summary_path.read_text(encoding='utf-8')) if summary_path.exists() else None
            if previous:
                summary.update(previous)
            summary.update(status='reviewing', recorded_at=recorded_at(), code_fingerprint=code_fingerprint())
            progress('[4E] verifying Phase 4D artifacts...')
            hashes, fields, baseline, candidates, evidence = verify_mining(source)
            if working.exists():
                if not previous or previous.get('input_hashes') != hashes:
                    raise PipelineError('Review workspace stale: Phase 4D identity changed or workspace manifest missing; human CSV preserved')
                if not build:
                    progress('[4E] existing workspace preserved; no files overwritten')
                    return previous
            elif build:
                raise PipelineError('Initialize review workspace before building')
            elif previous and previous.get('input_hashes') and previous['input_hashes'] != hashes:
                raise PipelineError('Workspace stale: Phase 4D identity changed')
            summary['input_hashes'] = hashes
            destination.mkdir(parents=True, exist_ok=True)
            if build:
                # Invalidate an old completion marker before touching new outputs.
                # Existing draft files remain on disk but are not a current build.
                summary['status'] = 'reviewing'
                summary['review_working_hash'] = file_sha256(working)
                publish_summary(destination, summary)
            if not working.exists():
                with TemporaryDirectory(prefix='.review-init-', dir=destination) as temporary:
                    copied = Path(temporary) / 'review_working.csv'
                    copied.write_bytes((source / 'review.csv').read_bytes())
                    if file_sha256(copied) != hashes['review.csv']:
                        raise PipelineError('Phase 4D review changed during initialization')
                    if working.exists():
                        raise PipelineError('Working review appeared during init; refusing overwrite')
                    os.replace(copied, working)
            review_hash = file_sha256(working)
            issues = Issues()
            try:
                working_fields, rows = read_csv(working)
            except (csv.Error, UnicodeError) as exc:
                working_fields, rows = [], []
                issues.add('invalid_review_schema', str(exc))
            entries, statistics = validate_review(working_fields, rows, baseline, fields, issues)
            progress('[4E] validating canonical, alias and merge conflicts...')
            draft, rejected, cross_type = structure_taxonomy(entries, candidates, evidence, issues)
            blocked = bool(issues) or statistics['pending_count'] > 0 or statistics['needs_fix_count'] > 0
            status = ('blocked' if blocked else 'completed') if build else 'reviewing'
            summary.update(statistics)
            summary.update({name + '_count': 0 for name in ERROR_COUNTERS})
            summary.update(issues.counts())
            summary.update(status=status, review_working_hash=review_hash,
                           error_samples=issues.samples(), cross_type_canonical_count=len(cross_type),
                           cross_type_samples=dict(list(cross_type.items())[:20]))
            summary.pop('error', None)
            summary.update(concept_statistics(draft if status == 'completed' else []))
            with TemporaryDirectory(prefix='.review-build-', dir=destination) as temporary:
                stage = Path(temporary)
                if status == 'completed':
                    schemas = output_schemas()
                    pq.write_table(pa.Table.from_pylist(draft, schema=schemas[0]), stage / 'taxonomy_draft.parquet')
                    pq.write_table(pa.Table.from_pylist(rejected, schema=schemas[1]), stage / 'rejected_proposals.parquet')
                if file_sha256(working) != review_hash or any(file_sha256(source / name) != value for name, value in hashes.items()):
                    raise PipelineError('Review/input changed while validating; retry after saving edits')
                if status == 'completed':
                    for name in ('taxonomy_draft.parquet', 'rejected_proposals.parquet'):
                        os.replace(stage / name, destination / name)
                publish_summary(destination, summary)
            progress('[4E] ' + status)
            return summary
        except BaseException as exc:
            summary.update(status='interrupted' if isinstance(exc, (KeyboardInterrupt, SystemExit)) else 'failed',
                           recorded_at=recorded_at(), error=str(exc))
            summary['review_working_hash'] = file_sha256(working) if working.exists() else None
            publish_summary(destination, summary)
            raise



def corpus_review_decision(proposal, index, explicit, metadata_terms):
    """Resolve identities conservatively; absent semantic decisions stay pending."""
    import re
    key = proposal['suggested_entity_type'], normalize_term(proposal['term'])
    if key in explicit:
        return dict(explicit[key])
    if key in index:
        return {'decision': 'COVERED_EXISTING', 'concept_ids': [index[key]['concept_id']],
                'reason': 'Same typed canonical/alias identity in pinned baseline; baseline group/relations reused.',
                'review_method': 'TYPED_EXACT_ALIGNMENT'}
    if normalize_term(proposal['term']) in metadata_terms:
        return {'decision': 'REJECT_METADATA', 'concept_ids': [],
                'reason': metadata_terms[normalize_term(proposal['term'])], 'review_method': 'EXPLICIT_METADATA_DECISION'}
    # Only fully resolved lists are decomposed; no substring/fuzzy alias merge.
    parts = [part.strip() for part in re.split(r'\s*(?:/|,|;|\|| & | và | or | hoặc )\s*', proposal['term'])]
    if len(parts) > 1 and all((key[0], normalize_term(part)) in index for part in parts):
        return {'decision': 'DECOMPOSED',
                'concept_ids': sorted({index[(key[0], normalize_term(part))]['concept_id'] for part in parts}),
                'reason': 'Every list item resolves within the proposed entity type; list is not a canonical or alias.',
                'review_method': 'COMPLETE_TYPED_LIST_ALIGNMENT'}
    other = sorted({c['concept_id'] for (kind, term), c in index.items() if term == key[1] and kind != key[0]})
    return {'decision': 'PENDING_ENTITY_REVIEW' if other else 'PENDING_SEMANTIC_REVIEW', 'concept_ids': [],
            'possible_concept_ids': other,
            'reason': 'Surface exists in another entity type; contextual retyping required.' if other else
                      'No approved atomic semantic decision; preserve term and contexts for review, including rare terms.',
            'review_method': 'TRIAGE_ONLY'}


def build_corpus_taxonomy_review(data, base_path, decisions_path, output, *, progress=print):
    """Evidence-backed draft extension; never edits mining review or database."""
    import copy
    import re
    import pyarrow as pa
    import pyarrow.parquet as pq
    from .hashing import digest
    from .taxonomy_release import release_lock
    from .taxonomy_release_validation import validate_artifact, validate_concepts, validate_version, concept_id

    data, base_path, decisions_path, output = map(Path, (data, base_path, decisions_path, output))
    base_hash, decisions_hash = file_sha256(base_path), file_sha256(decisions_path)
    base = json.loads(base_path.read_text(encoding='utf-8'))
    validate_artifact(base)
    decisions = json.loads(decisions_path.read_text(encoding='utf-8'))
    version = decisions['version']
    validate_version(version)
    if version == base['version'] or decisions['base_runtime_hash'] != base['runtime_hash']:
        raise PipelineError('New version and pinned baseline runtime hash required')
    hashes, _, _, proposals, _ = verify_mining(data / 'taxonomy_mining')
    if hashes['summary.json'] != decisions['mining_manifest_sha256']:
        raise PipelineError('Semantic decisions refer to a different mining run')
    registry_path = Path(decisions['group_registry_path'])
    registry_hash = file_sha256(registry_path)
    if registry_hash != decisions['group_registry_sha256']:
        raise PipelineError('Group registry changed')
    registry = json.loads(registry_path.read_text(encoding='utf-8'))
    corpus_path = data / 'corpus/cleaned_jobs.parquet'
    corpus_manifest_path = data / 'corpus/summary.json'
    corpus_manifest_hash = file_sha256(corpus_manifest_path)
    corpus_manifest = json.loads(corpus_manifest_path.read_text(encoding='utf-8'))
    corpus_hash = file_sha256(corpus_path)
    if corpus_manifest.get('status') != 'completed' or corpus_manifest['output_hashes']['cleaned_jobs.parquet'] != corpus_hash:
        raise PipelineError('Completed, pinned canonical corpus required')
    mining_manifest = json.loads((data / 'taxonomy_mining/summary.json').read_text(encoding='utf-8'))
    if mining_manifest['input_hashes']['cleaned_jobs.parquet'] != corpus_hash:
        raise PipelineError('Mining and corpus snapshots differ')
    jobs = {r['job_id']: r for r in pq.read_table(corpus_path).to_pylist()}
    evidence = pq.read_table(data / 'taxonomy_mining/evidence.parquet').to_pylist()
    by_proposal, partial = {}, Counter()
    for row in evidence:
        job = jobs.get(row['job_id'])
        field = row['field']
        value = job.get(field) if job and field in {'title_clean', 'description_clean', 'requirements_clean'} else None
        if (not isinstance(value, str) or type(row['start']) is not int or type(row['end']) is not int
                or not 0 <= row['start'] < row['end'] <= len(value)
                or value[row['start']:row['end']] != row['surface']):
            raise PipelineError('Evidence span differs from pinned canonical JD')
        if (row['source_id'], row['source_row_index'], row['source_record_id']) != (
                job['source_id'], job['source_row_index'], job['source_record_id']):
            raise PipelineError('Evidence source lineage mismatch')
        by_proposal.setdefault(row['proposal_id'], []).append(row)
        left, right = value[:row['start']], value[row['end']:]
        if ((left and re.search(r'[\w.+#]$', left)) or
                (right and re.match(r'[\w+#]|\.[\w]', right))):
            partial[row['proposal_id']] += 1
    checkpoint_records = {}
    checkpoint_path = decisions.get('semantic_checkpoint_path')
    if checkpoint_path:
        checkpoint_records = verified_semantic_checkpoint(checkpoint_path,
            decisions['semantic_checkpoint_sha256'], by_proposal)
        if not set(checkpoint_records) <= set(proposals):
            raise PipelineError('Semantic checkpoint belongs to a different proposal inventory')
    rows = copy.deepcopy(base['concepts'])
    index = {(c['entity_type'], normalize_term(t)): c for c in rows for t in [c['canonical'], *c['aliases']]}
    by_key = {(c['entity_type'], normalize_term(c['canonical'])): c for c in rows}
    proposal_by_key = {(p['suggested_entity_type'], normalize_term(p['term'])): p for p in proposals.values()}
    explicit, changes, new_ids = {}, [], set()
    transfer_audit = []
    for transfer in decisions.get('alias_transfers', []):
        kind, alias = transfer['entity_type'], transfer['alias']
        source = by_key.get((kind, normalize_term(transfer['source'])))
        target = by_key.get((kind, normalize_term(transfer['target'])))
        owner = index.get((kind, normalize_term(alias)))
        supporting = [proposal_by_key.get((k, normalize_term(t))) for k, t in transfer['supporting_proposals']]
        if (source is None or target is None or source is target or owner is not source
                or not transfer.get('reason') or not transfer.get('sources')
                or not supporting or any(p is None or partial[p['proposal_id']] for p in supporting)):
            raise PipelineError('Alias transfer requires existing ownership, explicit meaning and complete-token corpus evidence')
        moved = [a for a in source['aliases'] if normalize_term(a) == normalize_term(alias)]
        if not moved:
            raise PipelineError('Canonical identities cannot be transferred as aliases')
        source['aliases'] = [a for a in source['aliases'] if normalize_term(a) != normalize_term(alias)]
        target['aliases'].extend(moved)
        index[(kind, normalize_term(alias))] = target
        for p in supporting:
            key = p['suggested_entity_type'], normalize_term(p['term'])
            if key in explicit:
                raise PipelineError('Duplicate alias transfer review')
            explicit[key] = {'decision': 'CORRECTED_ALIAS_OWNER', 'concept_ids': [target['concept_id']],
                             'reason': transfer['reason'], 'review_method': 'EXPLICIT_ALIAS_SEMANTIC_TRANSFER'}
        transfer_audit.append({**transfer, 'source_concept_id': source['concept_id'],
                               'target_concept_id': target['concept_id'], 'moved_aliases': moved})
    for change in decisions.get('concept_changes', []):
        key = change['entity_type'], normalize_term(change['canonical'])
        if change['action'] not in {'ADD', 'ALIAS'} or not change.get('definition') or not change.get('group_reason'):
            raise PipelineError('Change needs an explicit atomic definition and group reason')
        group = registry.get(change['group'], {})
        if change['entity_type'] not in group.get('entity_types', []) or not group.get('definition'):
            raise PipelineError('Changed concept requires registered entity-appropriate group')
        supporting = [proposal_by_key.get((kind, normalize_term(term))) for kind, term in change['supporting_proposals']]
        if not supporting or any(p is None for p in supporting):
            raise PipelineError('Concept change must reference existing proposals')
        if not change.get('sources') or any(partial[p['proposal_id']]
                and p['proposal_id'] not in checkpoint_records for p in supporting):
            raise PipelineError('Approved concept changes need verified definitions and complete-token evidence')
        if change['action'] == 'ADD':
            if key in index:
                raise PipelineError('New concept duplicates a baseline canonical/alias')
            concept = {'concept_id': concept_id(key[0], change['canonical']), 'entity_type': key[0],
                       'canonical': change['canonical'], 'aliases': [], 'group': change['group'], 'relations': []}
            rows.append(concept)
            by_key[key] = concept
            index[key] = concept
            new_ids.add(concept['concept_id'])
        else:
            concept = by_key.get(key)
            if concept is None or concept['group'] != change['group']:
                raise PipelineError('Alias target canonical/group mismatch')
        observed = {normalize_term(p['term']) for p in supporting}
        for alias in change.get('aliases', []):
            alias_key = key[0], normalize_term(alias)
            if alias_key[1] not in observed:
                raise PipelineError('Alias needs a directly reviewed proposal surface')
            if alias_key in index and index[alias_key]['concept_id'] != concept['concept_id']:
                raise PipelineError('Alias belongs to another concept')
            if alias_key not in index:
                concept['aliases'].append(alias)
                index[alias_key] = concept
        for p in supporting:
            pk = p['suggested_entity_type'], normalize_term(p['term'])
            if pk in explicit:
                reviewed = checkpoint_records.get(p['proposal_id'], {})
                if (reviewed.get('action') != 'DECOMPOSED'
                        or concept['concept_id'] not in reviewed.get('target_concept_ids', [])
                        or not set(explicit[pk]['concept_ids']) <= set(reviewed.get('target_concept_ids', []))):
                    raise PipelineError('Conflicting semantic decisions for proposal')
                explicit[pk]['concept_ids'].append(concept['concept_id'])
                continue
            explicit[pk] = {'decision': 'APPROVED_NEW_CONCEPT' if change['action'] == 'ADD' else 'APPROVED_ALIAS',
                            'concept_ids': [concept['concept_id']], 'reason': change['definition'],
                            'review_method': 'AGENT_CONTEXT_AND_PRIMARY_SOURCE_REVIEW'}
        changes.append({**change, 'concept_id': concept['concept_id'],
                        'supporting_proposal_ids': [p['proposal_id'] for p in supporting]})
    relation_audit = []
    for change in changes:
        concept = next(c for c in rows if c['concept_id'] == change['concept_id'])
        for edge in change.get('relations', []):
            target = index.get((edge['target_entity_type'], normalize_term(edge['target'])))
            if target is None or not edge.get('reason') or edge['type'] != 'RELATED_TO':
                raise PipelineError('Explicit reviewed RELATED_TO target/reason required; no inferred equivalence')
            forward = {'type': 'RELATED_TO', 'target_concept_id': target['concept_id']}
            backward = {'type': 'RELATED_TO', 'target_concept_id': concept['concept_id']}
            if forward not in concept.setdefault('relations', []):
                concept['relations'].append(forward)
            if backward not in target.setdefault('relations', []):
                target['relations'].append(backward)
            relation_audit.append({'source_concept_id': concept['concept_id'], 'target_concept_id': target['concept_id'],
                                   'type': 'RELATED_TO', 'reason': edge['reason'], 'sources': change['sources']})
        if concept['concept_id'] in new_ids and not concept['relations']:
            raise PipelineError('New concept relation decision required')
    for decision in decisions.get('proposal_decisions', []):
        pk = decision['proposed_entity_type'], normalize_term(decision['term'])
        if pk not in proposal_by_key or pk in explicit or not decision.get('reason'):
            raise PipelineError('Invalid or duplicate explicit proposal decision')
        targets = []
        for kind, term in decision.get('targets', []):
            if (kind, normalize_term(term)) not in index:
                raise PipelineError('Explicit semantic target missing')
            targets.append(index[(kind, normalize_term(term))]['concept_id'])
        if decision['decision'] not in {'REJECT_METADATA', 'REJECT_FRAGMENT', 'ALIGNED_OTHER_ENTITY', 'PENDING_CONTEXT_REVIEW', 'DECOMPOSED', 'CONTEXTUAL_ALIGNMENT'}:
            raise PipelineError('Unknown semantic disposition')
        if decision['decision'] in {'ALIGNED_OTHER_ENTITY', 'DECOMPOSED', 'CONTEXTUAL_ALIGNMENT'} and not targets:
            raise PipelineError('Semantic alignment requires a target')
        explicit[pk] = {'decision': decision['decision'], 'concept_ids': targets, 'reason': decision['reason'],
                        'review_method': decision.get('review_method', 'EXPLICIT_AGENT_SEMANTIC_DECISION')}
    update_audit = apply_reviewed_concept_updates(rows, decisions.get('concept_updates', []), registry)
    replacements = decisions.get('concept_identity_replacements', [])
    redirects = apply_reviewed_identity_replacements(rows, replacements)
    merge_audit = decisions.get('concept_merges', [])
    redirects.update(apply_reviewed_concept_merges(rows, merge_audit))
    exclusion_audit = apply_reviewed_concept_exclusions(rows, decisions.get('concept_exclusions', []))
    excluded_ids = {r['concept_id'] for r in exclusion_audit}
    exclusion_reasons = {r['concept_id']: r['reason'] for r in exclusion_audit}
    new_ids = {redirects.get(cid, cid) for cid in new_ids} - excluded_ids
    relation_audit = [e for e in relation_audit
                      if not excluded_ids.intersection((redirects.get(e['source_concept_id'], e['source_concept_id']),
                                                        redirects.get(e['target_concept_id'], e['target_concept_id'])))]
    index = {(c['entity_type'], normalize_term(t)): c for c in rows for t in [c['canonical'], *c['aliases']]}
    for result in explicit.values():
        result['concept_ids'] = sorted({redirects.get(cid, cid) for cid in result['concept_ids']})
        removed = excluded_ids.intersection(result['concept_ids'])
        if removed:
            result['concept_ids'] = [cid for cid in result['concept_ids'] if cid not in excluded_ids]
            result['final_semantic_exclusions'] = {cid: exclusion_reasons[cid] for cid in sorted(removed)}
            if not result['concept_ids']:
                result['decision'] = 'EXCLUDE_FINAL_SEMANTIC'
    concepts = validate_concepts(rows)
    project_reviewed_relation_audit(relation_audit, concepts, redirects)
    semantic_reviews = {}
    if 'concept_semantic_audit' in decisions:
        semantic_reviews = verify_whole_concept_semantic_audit(concepts, decisions['concept_semantic_audit'])
    concept_audit = []
    baseline_ids = {c['concept_id'] for c in base['concepts']}
    reviewed_ids = {c['concept_id'] for c in changes} | {t['target_concept_id'] for t in transfer_audit}
    incoming = Counter(edge['target_concept_id'] for c in concepts for edge in c.get('relations', []))
    for concept in concepts:
        definition = registry.get(concept['group'], {})
        if concept['entity_type'] not in definition.get('entity_types', []) or not definition.get('definition'):
            raise PipelineError('Whole-taxonomy audit: unregistered or entity-inappropriate group')
        concept_audit.append({'concept_id': concept['concept_id'], 'canonical': concept['canonical'],
            'entity_type': concept['entity_type'], 'aliases': concept['aliases'], 'group': concept['group'],
            'group_definition': definition['definition'], 'relations': concept.get('relations', []),
            'incoming_relation_count': incoming[concept['concept_id']], 'technical_validation': 'PASSED',
            'semantic_review_scope': 'EXPLICIT_CORPUS_CHANGE' if concept['concept_id'] in reviewed_ids
                else 'BASELINE_SEMANTICS_INHERITED_NOT_FRESHLY_APPROVED',
            'baseline_identity_retained': concept['concept_id'] in baseline_ids,
            'reason': 'Identity collisions, entity type, registered group, edge targets and hierarchy validated. '
                'This structural audit is not a new individual semantic approval of every baseline concept.'})
        if concept['concept_id'] in semantic_reviews:
            concept_audit[-1].update(semantic_review_scope='EXPLICIT_WHOLE_CONCEPT_SEMANTIC_REVIEW',
                semantic_review=semantic_reviews[concept['concept_id']])
    ledger = []
    metadata = {normalize_term(k): v for k, v in decisions.get('metadata_terms', {}).items()}
    final_by_id = {c['concept_id']: c for c in concepts}
    from .taxonomy_mining import compile_corpus_term_pattern
    technical_pattern = compile_corpus_term_pattern([term for (kind, term) in index if kind == 'TECHNICAL_SKILL'])
    for p in sorted(proposals.values(), key=lambda r: (-r['document_frequency'], r['proposal_id'])):
        result = corpus_review_decision(p, index, explicit, metadata)
        context = by_proposal.get(p['proposal_id'], [])
        repairs = []
        if (partial[p['proposal_id']] and p['suggested_entity_type'] == 'TECHNICAL_SKILL'
                and not result['decision'].startswith(('REJECT', 'EXCLUDE_FINAL_SEMANTIC'))):
            for mention in context:
                text = jobs[mention['job_id']][mention['field']]
                start = mention['start']
                while start > 0 and re.match(r'[\w.+#]', text[start - 1]):
                    start -= 1
                match = technical_pattern.match(text, start) if technical_pattern else None
                if match is None or not match.start() <= mention['start'] < mention['end'] <= match.end():
                    repairs = []
                    break
                target = index.get(('TECHNICAL_SKILL', normalize_term(match.group())))
                if target is None:
                    repairs = []
                    break
                repairs.append({'job_id': mention['job_id'], 'field': mention['field'],
                                'mined_start': mention['start'], 'mined_end': mention['end'],
                                'repaired_start': match.start(), 'repaired_end': match.end(),
                                'repaired_surface': match.group(), 'concept_id': target['concept_id']})
        exclusions = []
        identity_key = p['suggested_entity_type'], normalize_term(p['term'])
        # Identity review does not authorize a malformed occurrence. Preserve the
        # known concept and explicitly quarantine partial spans per occurrence.
        if partial[p['proposal_id']] and identity_key in index and result['decision'] == 'COVERED_EXISTING':
            for mention in context:
                text = jobs[mention['job_id']][mention['field']]
                left, right = text[:mention['start']], text[mention['end']:]
                if ((left and re.search(r'[\w.+#]$', left)) or (right and re.match(r'[\w+#]|\.[\w]', right))):
                    exclusions.append({'job_id': mention['job_id'], 'field': mention['field'],
                                       'start': mention['start'], 'end': mention['end'],
                                       'surface': mention['surface'], 'decision': 'EXCLUDE_PARTIAL_TOKEN',
                                       'reason': 'Known label identity does not validate this cropped occurrence.'})
        if repairs and len(repairs) == len(context):
            result = {'decision': 'CONTEXTUAL_ALIGNMENT', 'concept_ids': sorted({r['concept_id'] for r in repairs}),
                      'reason': 'Every occurrence resolves to a full bounded technology surface in the pinned JD; cropped label is not added as a global alias.',
                      'review_method': 'VERIFIED_FULL_SPAN_REPAIR'}
        elif partial[p['proposal_id']] and not result['decision'].startswith(('PENDING', 'REJECT', 'EXCLUDE_FINAL_SEMANTIC')) and not exclusions:
            result = {'decision': 'PENDING_CONTEXT_REVIEW', 'concept_ids': [],
                      'reason': 'Some mined spans end inside another technology token; identity alignment is unsafe.',
                      'review_method': 'EVIDENCE_BOUNDARY_GUARD'}
        targets = [final_by_id[cid] for cid in result['concept_ids']]
        ledger.append({**p, **result, 'evidence_count': len(context), 'partial_token_evidence_count': partial[p['proposal_id']],
                       'group_decision': [c['group'] for c in targets],
                       'relation_decision': {c['concept_id']: c.get('relations', []) for c in targets},
                       'context_samples': context[:3], 'evidence_span_repairs': repairs,
                       'excluded_evidence': exclusions,
                       'admissible_evidence_count': 0 if result['decision'].startswith(('PENDING', 'REJECT', 'EXCLUDE_FINAL_SEMANTIC')) else
                           len(context) if len(repairs) == len(context) else len(context) - len(exclusions)})
        if p['proposal_id'] in checkpoint_records:
            record = checkpoint_records[p['proposal_id']]
            occurrences = record['occurrence_decisions']
            for occurrence in occurrences:
                occurrence['target_concept_ids'] = sorted({redirects.get(cid, cid)
                    for cid in occurrence.get('target_concept_ids', [])})
                removed = excluded_ids.intersection(occurrence['target_concept_ids'])
                if removed:
                    occurrence['original_projected_target_concept_ids'] = occurrence['target_concept_ids'][:]
                    occurrence['target_concept_ids'] = [cid for cid in occurrence['target_concept_ids']
                                                        if cid not in excluded_ids]
                    occurrence['final_semantic_exclusions'] = {
                        cid: exclusion_reasons[cid] for cid in sorted(removed)}
                    if not occurrence['target_concept_ids']:
                        occurrence['disposition'] = 'EXCLUDE_FINAL_SEMANTIC'
            ids = sorted({cid for o in occurrences for cid in o.get('target_concept_ids', [])})
            if any(cid not in final_by_id for cid in ids):
                raise PipelineError('Reviewed occurrence target missing from new taxonomy')
            admitted = [o for o in occurrences if o.get('target_concept_ids')]
            excluded = [o for o in occurrences if not o.get('target_concept_ids')]
            corrected_action = ('EXCLUDE_FINAL_SEMANTIC' if not ids and any(
                o.get('final_semantic_exclusions') for o in occurrences) else record['action'])
            ledger[-1].update({'decision': corrected_action, 'concept_ids': ids,
                'reason': record['semantic_reason'], 'review_method': record['review_method'],
                'occurrence_decisions': occurrences, 'evidence_span_repairs': [],
                'excluded_evidence': excluded, 'admissible_evidence_count': len(admitted),
                'group_decision': [final_by_id[cid]['group'] for cid in ids],
                'relation_decision': {cid: final_by_id[cid].get('relations', []) for cid in ids},
                'review_actor': record['review_actor'], 'human_approved': False})
    pending = [row for row in ledger if row['decision'].startswith('PENDING')]
    artifact = {'version': version, 'status': 'DRAFT', 'concept_count': len(concepts),
                'alias_count': sum(len(c['aliases']) for c in concepts), 'source_hash': decisions_hash,
                'runtime_hash': digest(concepts), 'concepts': concepts}
    validate_artifact({**artifact, 'status': 'VALIDATED'})  # Technical check, not release authorization.
    with release_lock(output):
        destination = output / 'taxonomy_review'
        destination.mkdir(parents=True, exist_ok=True)
        names = ('candidate_review.json', 'semantic_review_queue.json', 'changes.json', f'taxonomy_v{version}_draft.json', 'concept_audit.json')
        values = (ledger, pending, {'concept_changes': changes, 'relation_decisions': relation_audit,
            'alias_transfers': transfer_audit, 'concept_updates': update_audit,
            'concept_identity_replacements': replacements,
            'concept_merges': merge_audit, 'concept_id_redirects': redirects,
            'concept_exclusions': exclusion_audit}, artifact, concept_audit)
        for name, value in zip(names, values):
            path = destination / name
            if name.endswith('_draft.json') and path.exists() and json.loads(path.read_text(encoding='utf-8')) != value:
                raise PipelineError('Draft version content is immutable; use a new version/output')
        if (file_sha256(base_path) != base_hash or file_sha256(decisions_path) != decisions_hash
                or checkpoint_path and file_sha256(checkpoint_path) != decisions['semantic_checkpoint_sha256']
                or file_sha256(corpus_path) != corpus_hash or file_sha256(corpus_manifest_path) != corpus_manifest_hash
                or file_sha256(registry_path) != registry_hash
                or any(file_sha256(data / 'taxonomy_mining' / name) != sha for name, sha in hashes.items())):
            raise PipelineError('Review input changed')
        for name, value in zip(names, values):
            atomic_json(destination / name, value)
        counts = Counter(row['decision'] for row in ledger)
        summary = {'status': 'completed', 'step': 'corpus_semantic_review', 'version': version,
                   'base_version': base['version'], 'review_actor': 'AGENT_NOT_HUMAN', 'input_proposals': len(proposals),
                   'accounted_proposals': len(ledger), 'pending_semantic_review': len(pending),
                   'decision_counts': dict(counts), 'added_concepts': len(new_ids),
                   'added_aliases': artifact['alias_count'] - base['alias_count'], 'alias_owner_corrections': len(transfer_audit),
                   'added_directed_relations': sum(len(c.get('relations', [])) for c in concepts) -
                                               sum(len(c.get('relations', [])) for c in base['concepts']),
                   'technical_validation': 'PASSED', 'release_ready': False, 'database_modified': False,
                   'whole_concept_semantic_audit_complete': len(semantic_reviews) == len(concepts),
                   'concepts_structurally_audited': len(concept_audit),
                   'quarantined_partial_mentions': sum(len(r['excluded_evidence']) for r in ledger),
                   'pending_by_entity_type': dict(Counter(r['suggested_entity_type'] for r in pending)),
                   'baseline_concepts_requiring_fresh_semantic_review': sum(c['semantic_review_scope'].startswith('BASELINE') for c in concept_audit),
                   'base_sha256': base_hash, 'mining_hashes': hashes, 'corpus_sha256': corpus_hash,
                   'decisions_sha256': decisions_hash, 'group_registry_sha256': registry_hash,
                   'code_fingerprint': code_fingerprint(), 'recorded_at': recorded_at(),
                   'output_hashes': {name: file_sha256(destination / name) for name in names}}
        report = ['# Đối chiếu taxonomy corpus IT — ' + version, '',
                  'Đã đối chiếu toàn bộ proposal; không coi triage hoặc exact identity là kiểm duyệt semantic thủ công đầy đủ.', '',
                  *[f'- {k}: {v}' for k, v in summary.items() if k in ('input_proposals', 'accounted_proposals', 'pending_semantic_review',
                    'added_concepts', 'added_aliases', 'added_directed_relations', 'technical_validation', 'release_ready')],
                  '', '## Quyết định', '', *[f'- {k}: {v}' for k, v in counts.items()], '',
                  'Canonical/alias trùng kiểu dùng lại group/relation baseline. Nhãn ghép chỉ tách khi tất cả thành phần được nhận diện. '
                  'Khác entity type hoặc thiếu quyết định nghĩa vẫn chờ duyệt; không tự sinh equivalence hoặc relation từ đồng xuất hiện.',
                  '', '## Concept đã bổ sung', '']
        report += [f"- {c['canonical']} ({c['entity_type']}, {c['group']}): {c['definition']}" for c in changes if c['action'] == 'ADD']
        report += ['', '## Kiểm tra toàn bộ concept', '',
                   f"Đã kiểm tra cấu trúc {len(concept_audit)} concept: canonical/alias theo entity type, group trong registry, target relation và chu trình hierarchy.",
                   'concept_audit.json lưu từng concept. Baseline vẫn cần duyệt nghĩa lại từng concept; không gắn nhãn APPROVED chỉ từ kiểm tra cấu trúc.',
                   '', '## Bằng chứng bị cắt sai', '',
                   'excluded_evidence ghi từng mention không được dùng để chứng minh skill. admissible_evidence_count tách số bằng chứng dùng được khỏi tổng mention; nhận diện canonical không đồng nghĩa mọi mention đều đúng.',
                   '', '## Nguồn xác minh', '']
        report += sorted({f'- [{url}]({url})' for c in changes for url in c['sources']})
        report += ['', 'Draft giữ trạng thái DRAFT; runtime 3.3.0 và staging Nguyen 3.4.0 không thay đổi. '
                   'Danh sách chờ giữ mọi nhãn hiếm; chưa tuyên bố toàn bộ group/relation của baseline được tái kiểm duyệt trong lượt này.', '']
        atomic_text(destination / 'REPORT.md', '\n'.join(report))
        summary['output_hashes']['REPORT.md'] = file_sha256(destination / 'REPORT.md')
        atomic_json(destination / 'summary.json', summary)
    progress(f"[Semantic] {len(ledger)} accounted; {len(new_ids)} new concepts; {len(pending)} pending")
    return summary
