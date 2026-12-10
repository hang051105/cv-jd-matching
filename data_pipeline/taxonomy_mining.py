"""Phase 4D: mine auditable taxonomy proposals from the Phase 4C canonical corpus."""

from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .errors import PipelineError
from .hashing import code_fingerprint, file_sha256, stable_json, digest
from .reporting import atomic_json, atomic_text, recorded_at
from .role_discovery import GROUPS, scope_groups
from .taxonomy_mining_rules import ENTITY_TYPES, extract_record, proposal_id

EXPECTED_JOBS = 6694


def compile_corpus_term_pattern(terms):
    """Literal term trie with technology-aware boundaries and original offsets."""
    import re
    trie = {}
    for term in terms:
        node = trie
        for char in term.casefold():
            node = node.setdefault(char, {})
        node[''] = {}
    if not trie:
        return None
    # A dirty source label can be much longer than Python's recursion limit.
    # Build the same longest-first trie expression iteratively; do not truncate
    # the vocabulary or change technology-aware boundaries to avoid the error.
    expressions, stack = {}, [(trie, False)]
    while stack:
        node, visited = stack.pop()
        if not visited:
            stack.append((node, True))
            stack.extend((child, False) for char, child in node.items() if char)
            continue
        values = [re.escape(char) + expressions.pop(id(child))
                  for char, child in sorted(node.items()) if char]
        if '' in node:
            values.append('')
        expressions[id(node)] = '(?:' + '|'.join(values) + ')' if len(values) > 1 else values[0] if values else ''
    return re.compile(r'(?<![\w.+#])' + expressions[id(trie)] + r'(?![\w+#]|\.[\w])', re.I)


def validate_supplemental_review(decisions, base, concepts, candidate_keys):
    """Check review coverage, not semantic truth; reasons remain inspectable.

    Legacy supplemental releases may omit the complete-review contract. A release
    opting in must account for every base concept, final concept and vocabulary
    entry. Matching counts alone cannot substitute for identity/content checks.
    """
    if not decisions.get('require_complete_review'):
        return
    from .taxonomy_mining_rules import normalize_taxonomy_text as normalize_term
    def indexed(records, field, label):
        result = {}
        for record in records:
            key = record.get(field)
            if not isinstance(key, str) or not key or key in result:
                raise PipelineError(f'{label}: missing or duplicate review identity')
            if not record.get('reason'):
                raise PipelineError(f'{label}: review reason required')
            result[key] = record
        return result
    old = indexed(decisions.get('concept_reviews', []), 'concept_id', 'Base concepts')
    if set(old) != {c['concept_id'] for c in base['concepts']}:
        raise PipelineError('Complete review must account for every base concept')
    for row in base['concepts']:
        if any(old[row['concept_id']].get(field) != row[field] for field in ('canonical', 'entity_type')):
            raise PipelineError('Base concept review does not match the pinned base identity')
    final = indexed(decisions.get('runtime_concept_reviews', []), 'concept_id', 'Final concepts')
    if set(final) != {c['concept_id'] for c in concepts}:
        raise PipelineError('Complete review must account for every final concept')
    registry = decisions.get('group_registry', {})
    for row in concepts:
        review = final[row['concept_id']]
        if review.get('status') != 'APPROVED':
            raise PipelineError('Final concept semantic review is not approved')
        if any(review.get(field) != row[field] for field in ('canonical', 'entity_type', 'group')):
            raise PipelineError('Final concept review does not match runtime content')
        if sorted(review.get('aliases', [])) != sorted(row['aliases']):
            raise PipelineError('Final alias review does not match runtime content')
        edges = sorted(row.get('relations', []), key=lambda r: (r['type'], r['target_concept_id']))
        reviewed_edges = sorted(review.get('relations', []), key=lambda r: (r['type'], r['target_concept_id']))
        if review.get('relation_review_status') != 'REVIEWED' or edges != reviewed_edges:
            raise PipelineError('Final relation review does not match runtime content')
        group = registry.get(row['group'], {})
        if not group.get('definition') or row['entity_type'] not in group.get('entity_types', []):
            raise PipelineError('Final group requires a reviewed definition and entity scope')
    candidates = indexed(decisions.get('candidate_reviews', []), 'normalized_term', 'Vocabulary')
    if set(candidates) != set(candidate_keys):
        raise PipelineError('Complete review must account for every source vocabulary entry')
    closed = {'COVERED', 'DECOMPOSED', 'DECLINED_METADATA', 'DECLINED_AMBIGUOUS',
              'DECLINED_OUT_OF_SCOPE', 'DECLINED_UNSUPPORTED', 'DECLINED_NONATOMIC'}
    ids = set(final)
    for key, record in candidates.items():
        if normalize_term(record.get('term', '')) != key or record.get('decision') not in closed:
            raise PipelineError('Vocabulary review has a pending or inconsistent decision')
        targets = record.get('concept_ids', [])
        if any(cid not in ids for cid in targets):
            raise PipelineError('Vocabulary review references a missing final concept')
        if record['decision'] in {'COVERED', 'DECOMPOSED'} and not targets:
            raise PipelineError('Covered vocabulary review requires actual concept references')


def build_supplemental_taxonomy(source, base_path, decisions_path, output, version, *, progress=print):
    """Build an offline extension from explicit decisions, never auto-approve raw terms.

    JD text files are evidence units (physical lines), not assumed document labels.
    Sentence derivatives and crawl sources are deliberately not counted twice.
    """
    import copy
    import re
    import pyarrow as pa
    import pyarrow.parquet as pq
    from .taxonomy_release import release_lock, write_report
    from .taxonomy_release_validation import validate_artifact, validate_concepts, validate_version, concept_id
    from .taxonomy_mining_rules import normalize_taxonomy_text as normalize

    source, base_path, decisions_path, output = map(Path, (source, base_path, decisions_path, output))
    validate_version(version)
    base_hash, decisions_hash = file_sha256(base_path), file_sha256(decisions_path)
    builder_hash = file_sha256(Path(__file__))
    pipeline_code = code_fingerprint()
    base = json.loads(base_path.read_text(encoding='utf-8'))
    validate_artifact(base)
    if version == base['version']:
        raise PipelineError('Supplemental release must use a new version')
    decisions = json.loads(decisions_path.read_text(encoding='utf-8'))
    if decisions.get('base_runtime_hash') != base['runtime_hash']:
        raise PipelineError('Review decisions do not match the base snapshot')
    rows = copy.deepcopy(base['concepts'])
    known = {normalize(term) for c in rows for term in [c['canonical'], *c['aliases']]}
    files = sorted(p for folder in source.iterdir() if folder.is_dir()
                   and folder.name.casefold() in {'ai', 'ba', 'be', 'data', 'devops', 'game', 'pm', 'qa', 'qc'}
                   for p in folder.glob('*.txt') if 'skill' in p.name.casefold() or p.name.casefold().endswith('_jd.txt'))
    if not files:
        raise PipelineError('No occupation skill/JD files found')
    hashes = {p.relative_to(source).as_posix(): file_sha256(p) for p in files}
    encoding_repairs = Counter()
    encoding_scanned = set()

    def source_lines(path):
        # Preserve valid UTF-8; recover legacy single bytes without replacing data.
        # Every recovered byte is counted by file; original file hashes are retained.
        count_repairs = path not in encoding_scanned
        encoding_scanned.add(path)
        with path.open(encoding='utf-8-sig', errors='surrogateescape') as stream:
            for line in stream:
                if any(0xDC80 <= ord(char) <= 0xDCFF for char in line):
                    chars = []
                    for char in line:
                        if 0xDC80 <= ord(char) <= 0xDCFF:
                            byte = bytes([ord(char) - 0xDC00])
                            try:
                                char = byte.decode('cp1252')
                            except UnicodeDecodeError:
                                char = byte.decode('latin-1')
                            if count_repairs:
                                encoding_repairs[path.relative_to(source).as_posix()] += 1
                        chars.append(char)
                    line = ''.join(chars)
                yield line

    counts, variants, sources = Counter(), defaultdict(Counter), defaultdict(set)
    for path in files:
        if 'skill' not in path.name.casefold():
            continue
        for line in source_lines(path):
            term = ' '.join(line.split())
            if not term:
                continue
            key = normalize(term)
            counts[key] += 1
            variants[key][term] += 1
            sources[key].add(path.relative_to(source).as_posix())
    changes = decisions.get('changes', [])
    alias_transfers = {}
    base_by_key = {(c['entity_type'], normalize(c['canonical'])): c for c in base['concepts']}
    for transfer in decisions.get('alias_transfers', []):
        key = transfer['entity_type'], normalize(transfer['source'])
        original = base_by_key.get(key)
        alias = normalize(transfer['alias'])
        if not transfer.get('reason') or not original or alias not in {normalize(a) for a in original['aliases']}:
            raise PipelineError('Alias transfer requires an existing base alias and explicit semantic reason')
        target = transfer['entity_type'], normalize(transfer['target'])
        remove = next((c for c in changes if (c['entity_type'], normalize(c['canonical'])) == key), {})
        if alias not in {normalize(a) for a in remove.get('remove_aliases', [])}:
            raise PipelineError('Transferred alias must be removed from its original concept')
        transfer_key = (*target, alias)
        if transfer_key in alias_transfers:
            raise PipelineError('Duplicate alias transfer decision')
        alias_transfers[transfer_key] = transfer
    allowed = {'ADD', 'UPDATE', 'MERGE'}
    decision_keys = set()
    for change in changes:
        if change.get('action') not in allowed or not change.get('reason'):
            raise PipelineError('Each change requires ADD/UPDATE/MERGE and a review reason')
        key = change['entity_type'], normalize(change['canonical'])
        if key in decision_keys:
            raise PipelineError('Duplicate review decision')
        decision_keys.add(key)
    # Group-only reviews do not introduce lexical identities requiring evidence.
    terms = {normalize(term): term for change in changes
             for term in ([change['canonical']] if change['action'] == 'ADD' else [])
             + change.get('aliases', [])}
    # Scan raw evidence with punctuation-aware boundaries and preserve source offsets.
    pattern = compile_corpus_term_pattern(terms.values())
    # Reviewed atomic terms may occur inside a composite skill-list entry.
    # Preserve the matching source span; the composite line is never a concept.
    skill_evidence = defaultdict(list)
    for path in files:
        if 'skill' not in path.name.casefold():
            continue
        for number, raw in enumerate(source_lines(path), 1):
            for match in pattern.finditer(raw) if pattern else ():
                term_key = normalize(match.group())
                if len(skill_evidence[term_key]) < 3:
                    skill_evidence[term_key].append({'source_file': path.relative_to(source).as_posix(),
                        'line': number, 'start': match.start(), 'end': match.end(), 'surface': match.group(),
                        'context': raw.rstrip('\r\n')})
    evidence, frequency, seen_units, unit_count = defaultdict(list), Counter(), set(), 0
    for path in files:
        if not path.name.casefold().endswith('_jd.txt'):
            continue
        progress(f'[Nguyen] evidence: {path.relative_to(source)}')
        for number, raw in enumerate(source_lines(path), 1):
            text = raw.rstrip('\r\n')
            if not text.strip():
                continue
            unit_count += 1
            key = digest(normalize(text))
            duplicate = key in seen_units
            seen_units.add(key)
            found = set()
            for match in pattern.finditer(text) if pattern else ():
                term_key = normalize(match.group())
                found.add(term_key)
                if len(evidence[term_key]) < 3:
                    evidence[term_key].append({'source_file': path.relative_to(source).as_posix(),
                        'line': number, 'start': match.start(), 'end': match.end(), 'surface': match.group(),
                        'context': text[max(0, match.start()-100):match.end()+150], 'unit_hash': key})
            if not duplicate:
                frequency.update(found)
    by_key = {(c['entity_type'], normalize(c['canonical'])): c for c in rows}
    applied, unsupported, removals, merged_ids, renamed_ids = [], [], [], {}, {}
    # Explicit semantic merges run before additions so aliases resolve to their survivor.
    for change in changes:
        if change['action'] != 'MERGE':
            continue
        key = change['entity_type'], normalize(change['canonical'])
        target_key = change['entity_type'], normalize(change['target_canonical'])
        removed, survivor = by_key.get(key), by_key.get(target_key)
        if not removed or not survivor or key == target_key:
            raise PipelineError('MERGE must reference two distinct existing concepts of the same type')
        owners = {normalize(term): term for term in survivor['aliases']}
        for term in [removed['canonical'], *removed['aliases']]:
            if normalize(term) != target_key[1]:
                owners.setdefault(normalize(term), term)
        survivor['aliases'] = list(owners.values())
        survivor['relations'] = survivor.get('relations', []) + removed.get('relations', [])
        rows.remove(removed)
        by_key.pop(key)
        merged_ids[removed['concept_id']] = survivor['concept_id']
        applied.append({**change, 'removed_concept_id': removed['concept_id'], 'concept_id': survivor['concept_id'],
                        'added_aliases': [], 'evidence': {}, 'review_basis': 'Explicit semantic review of base concepts'})
    for change in changes:
        if change['action'] == 'MERGE':
            continue
        key = change['entity_type'], normalize(change['canonical'])
        legacy_source = change.get('base_alias_source')
        if legacy_source:
            original_key = change['entity_type'], normalize(legacy_source['canonical'])
            original = base_by_key.get(original_key)
            original_change = next((c for c in changes if (c['entity_type'], normalize(c['canonical'])) == original_key), {})
            alias_key = normalize(legacy_source['alias'])
            if (change['action'] != 'ADD' or not original
                    or alias_key not in {normalize(a) for a in original['aliases']}
                    or alias_key not in {normalize(a) for a in original_change.get('remove_aliases', [])}
                    or not legacy_source.get('reason')):
                raise PipelineError('Base alias decomposition requires an existing removed alias and semantic reason')
        def admitted(term):
            term_key = normalize(term)
            skill = counts[term_key] or skill_evidence[term_key]
            jd = evidence[term_key]
            return ((skill and (jd or change.get('skill_only_reason')))
                    or (jd and change.get('jd_only_reason')))
        observed = [term for term in [change['canonical'], *change.get('aliases', [])] if admitted(term)]
        if change['action'] == 'ADD':
            exact_owner = next((row for row in rows if row['entity_type'] == change['entity_type'] and
                               any(normalize(term) == key[1] for term in [row['canonical'], *row['aliases']])), None)
            if exact_owner:
                raise PipelineError('ADD duplicates an existing canonical/alias; use UPDATE')
            if not observed and not legacy_source:
                unsupported.append({**change, 'reason_not_applied': 'No evidence meeting the declared admission policy',
                    'skill_evidence': {t: skill_evidence[normalize(t)] for t in [change['canonical'], *change.get('aliases', [])]},
                    'jd_evidence': {t: evidence[normalize(t)] for t in [change['canonical'], *change.get('aliases', [])]}})
                continue
            row = dict(concept_id=concept_id(change['entity_type'], change['canonical']),
                       entity_type=change['entity_type'], canonical=change['canonical'], aliases=[], group=None)
            rows.append(row)
            by_key[key] = row
        else:
            row = by_key.get(key)
            if row is None:
                raise PipelineError('UPDATE canonical not found')
        alias_map = {normalize(alias): alias for alias in row['aliases']}
        added_aliases = []
        transferred_aliases = []
        for alias in change.get('aliases', []):
            alias_key = normalize(alias)
            if alias_key != key[1] and alias_key not in alias_map:
                transfer = alias_transfers.get((*key, alias_key))
                inherited = legacy_source and alias_key == normalize(legacy_source['alias'])
                spelling = next((c for c in change.get('alias_spelling_corrections', [])
                                 if c.get('alias') == alias), None)
                if spelling:
                    original = base_by_key.get(key)
                    old_alias = spelling.get('original_alias', '')
                    if (change['action'] != 'UPDATE' or not spelling.get('reason') or not original
                            or old_alias not in original['aliases']
                            or old_alias not in change.get('remove_aliases', [])
                            or old_alias not in (alias + '.', alias + '/')
                            or alias.endswith(('.', '/'))):
                        raise PipelineError('Alias spelling correction must remove one reviewed trailing punctuation character')
                if not transfer and not inherited and not spelling and not admitted(alias):
                    continue
                alias_map[alias_key] = alias
                added_aliases.append(alias)
                if transfer:
                    transferred_aliases.append(transfer)
        for alias in change.get('remove_aliases', []):
            if normalize(alias) in alias_map:
                removals.append({'concept_id': row['concept_id'], 'alias': alias, 'reason': change['reason']})
                alias_map.pop(normalize(alias))
        row['aliases'] = sorted(alias_map.values(), key=lambda t: (normalize(t), t))
        # A corrected canonical gets its deterministic new identity. Prior
        # snapshots remain immutable; record this separately from identity merges.
        replacement = change.get('canonical_name')
        if replacement:
            if change['action'] != 'UPDATE' or not change.get('canonical_review_reason'):
                raise PipelineError('Canonical correction requires an UPDATE and explicit semantic reason')
            previous_id = row['concept_id']
            row['canonical'] = replacement
            row['concept_id'] = concept_id(row['entity_type'], replacement)
            renamed_ids[previous_id] = row['concept_id']
            by_key.pop(key)
            by_key[(row['entity_type'], normalize(replacement))] = row
        # Broad classification groups are not invented for new concepts.
        if 'group' in change:
            row['group'] = change['group']
        applied.append({**change, 'concept_id': row['concept_id'], 'added_aliases': added_aliases,
                        'transferred_aliases': transferred_aliases,
                        'skill_only_terms': [term for term in observed if not evidence[normalize(term)]],
                        'jd_only_terms': [term for term in observed if not (counts[normalize(term)] or skill_evidence[normalize(term)])],
                        'base_alias_source': legacy_source,
                        'unique_unit_frequency': {term: frequency[normalize(term)] for term in observed},
                        'skill_evidence': {term: skill_evidence[normalize(term)] for term in observed},
                        'evidence': {term: evidence[normalize(term)] for term in observed}})
    # Broken crawl fragments are not lexical aliases. Retain every removal in the audit.
    for row in rows:
        if row.get('group') and '_UNIQUE_' in row['group']:
            row['group'] = None  # Generated singleton labels have no classification meaning.
        kept = []
        for alias in row['aliases']:
            unbalanced = any(alias.count(a) != alias.count(b) for a, b in [('(', ')'), ('[', ']')])
            if unbalanced or '\ufffd' in alias or re.search(r'\.\.\.|…', alias):
                removals.append({'concept_id': row['concept_id'], 'alias': alias, 'reason': 'Malformed/truncated source fragment'})
            else:
                kept.append(alias)
        row['aliases'] = kept
        redirected = set()
        for edge in row.get('relations', []):
            target = edge['target_concept_id']
            visited = set()
            redirects = {**merged_ids, **renamed_ids}
            while target in redirects:
                if target in visited:
                    raise PipelineError('Cyclic merge redirects')
                visited.add(target)
                target = redirects[target]
            if target != row['concept_id']:
                redirected.add((edge['type'], target))
        row['relations'] = [{'type': kind, 'target_concept_id': target} for kind, target in sorted(redirected)]
    by_key = {(row['entity_type'], normalize(row['canonical'])): row for row in rows}
    relation_reviews = []
    removed_relation_keys = set()
    for relation in decisions.get('relation_removals', []):
        if not relation.get('reason'):
            raise PipelineError('Relation removal requires a review reason')
        kind = relation['entity_type']
        left = by_key.get((kind, normalize(relation['source'])))
        right = by_key.get((relation.get('target_entity_type', kind), normalize(relation['target'])))
        if not left or not right:
            raise PipelineError('Relation removal references a missing reviewed concept')
        edge = {'type': relation['type'], 'target_concept_id': right['concept_id']}
        key = left['concept_id'], relation['type'], right['concept_id']
        if key in removed_relation_keys or edge not in left.get('relations', []):
            raise PipelineError('Relation removal must reference a unique existing direct edge')
        removed_relation_keys.add(key)
        left['relations'].remove(edge)
        relation_reviews.append({**relation, 'action': 'REMOVE', 'source_concept_id': left['concept_id'],
                                 'target_concept_id': right['concept_id']})
    for relation in decisions.get('relations', []):
        if not relation.get('reason'):
            raise PipelineError('Relation review requires a reason')
        kind = relation['entity_type']
        left = by_key.get((kind, normalize(relation['source'])))
        right = by_key.get((relation.get('target_entity_type', kind), normalize(relation['target'])))
        if not left or not right:
            raise PipelineError('Relation references a missing reviewed concept')
        edge = {'type': relation['type'], 'target_concept_id': right['concept_id']}
        if edge not in left['relations']:
            left['relations'].append(edge)
        relation_reviews.append({**relation, 'source_concept_id': left['concept_id'], 'target_concept_id': right['concept_id']})
    concepts = validate_concepts(rows)
    validate_supplemental_review(decisions, base, concepts, counts)
    # The same shared normalization used by runtime must also be collision free.
    owners = {}
    for row in concepts:
        for term in [row['canonical'], *row['aliases']]:
            key = row['entity_type'], normalize(term)
            if key in owners and owners[key] != row['concept_id']:
                raise PipelineError(f'Runtime normalization collision: {key}')
            owners[key] = row['concept_id']
    if any(file_sha256(p) != hashes[p.relative_to(source).as_posix()] for p in files):
        raise PipelineError('Corpus changed while building')
    if file_sha256(base_path) != base_hash or file_sha256(decisions_path) != decisions_hash:
        raise PipelineError('Base snapshot or decisions changed while building')
    if file_sha256(Path(__file__)) != builder_hash:
        raise PipelineError('Builder changed while building; retry with a stable code snapshot')
    if code_fingerprint() != pipeline_code:
        raise PipelineError('Pipeline code changed while building; retry with a stable code snapshot')
    provenance = {'base_sha256': base_hash, 'decisions_sha256': decisions_hash,
                  'source_files': hashes, 'builder_sha256': builder_hash, 'pipeline_code': pipeline_code}
    artifact = dict(version=version, status='VALIDATED', concept_count=len(concepts),
                    alias_count=sum(len(c['aliases']) for c in concepts), source_hash=digest(provenance),
                    runtime_hash=digest(concepts), concepts=concepts)
    validate_artifact(artifact)
    with release_lock(output):
        destination = output / 'taxonomy_runtime'
        target = destination / f'taxonomy_v{version}.json'
        if target.exists() and json.loads(target.read_text(encoding='utf-8')) != artifact:
            raise PipelineError('Version artifact is immutable; use a new version')
        atomic_json(target, artifact)
        parquet = target.with_suffix('.parquet')
        temporary = parquet.with_suffix('.parquet.tmp')
        try:
            schema = pa.schema([('concept_id', pa.string()), ('entity_type', pa.string()),
                ('canonical', pa.string()), ('aliases', pa.list_(pa.string())), ('group', pa.string())])
            if any(row.get('relations') for row in concepts):
                schema = schema.append(pa.field('relations', pa.list_(pa.struct([
                    ('type', pa.string()), ('target_concept_id', pa.string())]))))
            pq.write_table(pa.Table.from_pylist([{**row, 'relations': row.get('relations', [])}
                                               for row in concepts] if 'relations' in schema.names else concepts,
                                              schema=schema), temporary)
            temporary.replace(parquet)
        finally:
            temporary.unlink(missing_ok=True)
        audit = output / f'taxonomy_nguyen_v{version}'
        reviewed_terms = {normalize(term) for change in applied
                          for term in [change['canonical'], *change.get('aliases', [])]}
        candidates = [{'term': variants[k].most_common(1)[0][0], 'normalized_term': k,
            'occurrence_count': counts[k], 'source_files': sorted(sources[k]), 'known_in_base': k in known,
            'atomic_candidate_eligible': 2 <= len(k) <= 100 and len(k.split()) <= 12,
            'decision': 'REVIEWED' if k in reviewed_terms else 'PENDING'}
            for k in sorted(counts, key=lambda k: (-counts[k], k))]
        if decisions.get('require_complete_review'):
            dispositions = {r['normalized_term']: r for r in decisions['candidate_reviews']}
            for candidate in candidates:
                candidate['decision'] = dispositions[candidate['normalized_term']]['decision']
            atomic_json(audit / 'candidate_review.json', decisions['candidate_reviews'])
            atomic_json(audit / 'concept_review.json', decisions['runtime_concept_reviews'])
            atomic_json(audit / 'base_concept_review.json', decisions['concept_reviews'])
            atomic_json(audit / 'group_registry.json', decisions['group_registry'])
        atomic_json(audit / 'candidates.json', candidates)
        atomic_json(audit / 'changes.json', {'applied': applied, 'unsupported': unsupported, 'removed_aliases': removals,
                                          'merged_concept_ids': merged_ids, 'renamed_concept_ids': renamed_ids,
                                          'relations': relation_reviews})
        atomic_json(audit / 'group_review.json', [{'concept_id': row['concept_id'], 'entity_type': row['entity_type'],
            'canonical': row['canonical'], 'group': row['group'], 'policy': 'Classification only; never equivalence',
            'changed': next((c.get('group') for c in base['concepts'] if c['concept_id'] == row['concept_id']), None) != row['group']}
            for row in concepts])
        summary = {'version': version, 'status': 'VALIDATED', 'base_version': base['version'],
            'concept_count': len(concepts), 'added_concepts': len(concepts)-len(base['concepts']),
            'new_concepts': sum(change['action'] == 'ADD' for change in applied),
            'merged_concepts': len(merged_ids), 'relation_count': sum(len(c.get('relations', [])) for c in concepts),
            'renamed_concepts': len(renamed_ids),
            'alias_count': artifact['alias_count'], 'removed_alias_count': len(removals),
            'skill_vocabulary_size': len(counts), 'raw_evidence_units': unit_count,
            'source_skill_line_count': sum(counts.values()),
            'eligible_skill_vocabulary_size': sum(2 <= len(k) <= 100 and len(k.split()) <= 12 for k in counts),
            'unique_evidence_units': len(seen_units), 'unsupported_decisions': len(unsupported),
            'complete_review_contract': bool(decisions.get('require_complete_review')),
            'encoding_recovered_bytes': dict(encoding_repairs),
            'provenance': provenance, 'runtime_hash': artifact['runtime_hash'],
            'artifact_sha256': file_sha256(target), 'parquet_sha256': file_sha256(parquet)}
        atomic_json(audit / 'summary.json', summary)
        runtime_summary = {**summary, 'step': 'phase4f', 'source_hash': artifact['source_hash'],
            'source_artifact': decisions_path.name, 'validated_at': recorded_at(), 'published_at': None,
            'mongo_import_count': None, 'mongo_verified_count': None, 'validation_error_count': 0,
            'counts_by_type': dict(sorted(Counter(c['entity_type'] for c in concepts).items())),
            'output_hashes': {target.name: file_sha256(target), parquet.name: file_sha256(parquet)}}
        write_report(destination, runtime_summary)
        atomic_text(audit / 'REPORT.md', '# Nguyen supplemental taxonomy '+version+'\n\n'+
            '\n'.join(f'- {k}: {v}' for k,v in summary.items() if k != 'provenance')+
            '\n\nExplicit agent-reviewed decisions with corpus evidence; no claim of human annotation.\n'
            'Raw JD lines are evidence units, not verified document counts. Unknown terms remain proposals.\n'
            'Groups are classification only. Relations and merges require explicit decisions. Database publication is separate.\n')
    progress(f'[Nguyen] VALIDATED: {len(concepts)} concepts (+{summary["added_concepts"]})')
    return artifact
HUMAN_FIELDS = ("decision", "entity_type_confirmed", "canonical_name", "aliases", "group", "note")
REVIEW_FIELDS = (
    "proposal_id", "term", "normalized_term", "suggested_entity_type",
    "document_frequency", "occurrence_count", "near_cluster_frequency",
    "source_counts", "role_counts", "example_1", "example_2", "example_3",
    *HUMAN_FIELDS,
)


class DSU:
    def __init__(self, values):
        self.parent = {value: value for value in values}
        self.rank = dict.fromkeys(values, 0)

    def find(self, value):
        parent = self.parent[value]
        if parent != value:
            self.parent[value] = self.find(parent)
        return self.parent[value]

    def union(self, left, right):
        a, b = self.find(left), self.find(right)
        if a == b:
            return
        if self.rank[a] < self.rank[b]:
            a, b = b, a
        self.parent[b] = a
        if self.rank[a] == self.rank[b]:
            self.rank[a] += 1


def protect_review(path):
    path = Path(path)
    if not path.exists():
        return
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(HUMAN_FIELDS) <= set(reader.fieldnames or []):
            raise PipelineError("Existing taxonomy review CSV has an unknown schema; refusing to overwrite")
        for row in reader:
            if any((row.get(field) or "").strip() for field in HUMAN_FIELDS):
                raise PipelineError("Human taxonomy review already contains decisions/notes; refusing to overwrite")


def _representative(variants: Counter):
    if not variants:
        raise PipelineError("Proposal without observed variants")
    return min(variants, key=lambda value: (-variants[value], len(value), value.casefold(), value))


def _proposal_sort_key(row):
    return (ENTITY_TYPES.index(row["suggested_entity_type"]), row["normalized_term"], row["proposal_id"])


def _review_sort_key(row):
    return (-row["document_frequency"], -row["occurrence_count"],
            ENTITY_TYPES.index(row["suggested_entity_type"]), row["normalized_term"], row["proposal_id"])


def build_near_clusters(job_ids, pairs):
    job_ids = tuple(job_ids)
    known = set(job_ids)
    dsu = DSU(job_ids)
    seen = set()
    for pair in pairs:
        a, b = pair["job_id_a"], pair["job_id_b"]
        if a not in known or b not in known or a == b:
            raise PipelineError("Near-duplicate artifact references an invalid canonical job")
        key = tuple(sorted((a, b)))
        if key in seen:
            raise PipelineError("Duplicate near-duplicate pair")
        seen.add(key)
        dsu.union(a, b)
    roots = {job_id: dsu.find(job_id) for job_id in job_ids}
    return roots, len(set(roots.values()))


def aggregate_proposals(evidence, job_to_cluster, role_groups=GROUPS):
    buckets = {}
    for item in evidence:
        key = (item["suggested_entity_type"], item["normalized_term"])
        bucket = buckets.setdefault(key, {
            "variants": Counter(), "documents": set(), "clusters": set(),
            "source_documents": defaultdict(set), "role_documents": defaultdict(set),
            "field_counts": Counter(), "section_counts": Counter(), "evidence": [],
        })
        bucket["variants"][item["surface"]] += 1
        bucket["documents"].add(item["job_id"])
        bucket["clusters"].add(job_to_cluster[item["job_id"]])
        bucket["source_documents"][item["source_id"]].add(item["job_id"])
        for group in item["role_groups"]:
            bucket["role_documents"][group].add(item["job_id"])
        bucket["field_counts"][item["field"]] += 1
        bucket["section_counts"][item["section"]] += 1
        bucket["evidence"].append(item)

    proposals = []
    for (entity_type, normalized), bucket in buckets.items():
        term = _representative(bucket["variants"])
        source_counts = {key: len(values) for key, values in sorted(bucket["source_documents"].items())}
        role_counts = {group: len(bucket["role_documents"].get(group, ())) for group in role_groups}
        row = {
            "proposal_id": proposal_id(entity_type, normalized),
            "term": term,
            "normalized_term": normalized,
            "suggested_entity_type": entity_type,
            "occurrence_count": len(bucket["evidence"]),
            "document_frequency": len(bucket["documents"]),
            "near_cluster_frequency": len(bucket["clusters"]),
            "observed_variants": [value for value, _count in sorted(bucket["variants"].items(), key=lambda pair: (-pair[1], len(pair[0]), pair[0].casefold(), pair[0]))],
            "source_document_counts_json": stable_json(source_counts),
            "role_document_counts_json": stable_json(role_counts),
            "field_counts_json": stable_json(dict(sorted(bucket["field_counts"].items()))),
            "section_counts_json": stable_json(dict(sorted(bucket["section_counts"].items()))),
            "suggested_canonical": term,
            "review_status": "PENDING",
        }
        proposals.append(row)
    return sorted(proposals, key=_proposal_sort_key)


def _one_line(value):
    return " ".join((value or "").split())


def review_rows(proposals, evidence):
    by_proposal = defaultdict(list)
    for item in evidence:
        by_proposal[item["proposal_id"]].append(item)
    output = []
    for proposal in proposals:
        samples = sorted(by_proposal[proposal["proposal_id"]], key=lambda row: (row["job_id"], row["field"], row["start"], row["end"]))
        examples = []
        seen = set()
        for item in samples:
            example = f"[{item['source_id']} | {item['field']} | {item['section']}] {_one_line(item['context'])}"
            if example not in seen:
                examples.append(example)
                seen.add(example)
            if len(examples) == 3:
                break
        output.append({
            "proposal_id": proposal["proposal_id"],
            "term": proposal["term"],
            "normalized_term": proposal["normalized_term"],
            "suggested_entity_type": proposal["suggested_entity_type"],
            "document_frequency": proposal["document_frequency"],
            "occurrence_count": proposal["occurrence_count"],
            "near_cluster_frequency": proposal["near_cluster_frequency"],
            "source_counts": proposal["source_document_counts_json"],
            "role_counts": proposal["role_document_counts_json"],
            "example_1": examples[0] if len(examples) > 0 else "",
            "example_2": examples[1] if len(examples) > 1 else "",
            "example_3": examples[2] if len(examples) > 2 else "",
            **{field: "" for field in HUMAN_FIELDS},
        })
    return sorted(output, key=_review_sort_key)


def write_review(path, rows):
    path = Path(path)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=REVIEW_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        stream.flush()
        os.fsync(stream.fileno())


def output_schemas():
    import pyarrow as pa

    candidates = pa.schema([
        ("proposal_id", pa.string()), ("term", pa.string()), ("normalized_term", pa.string()),
        ("suggested_entity_type", pa.string()), ("occurrence_count", pa.int64()),
        ("document_frequency", pa.int64()), ("near_cluster_frequency", pa.int64()),
        ("observed_variants", pa.list_(pa.string())), ("source_document_counts_json", pa.string()),
        ("role_document_counts_json", pa.string()), ("field_counts_json", pa.string()),
        ("section_counts_json", pa.string()), ("suggested_canonical", pa.string()),
        ("review_status", pa.string()),
    ])
    evidence = pa.schema([
        ("proposal_id", pa.string()), ("job_id", pa.string()), ("source_id", pa.string()),
        ("source_row_index", pa.int64()), ("source_record_id", pa.int64()),
        ("field", pa.string()), ("section", pa.string()), ("start", pa.int64()), ("end", pa.int64()),
        ("surface", pa.string()), ("context", pa.string()), ("suggested_entity_type", pa.string()),
        ("rule_ids", pa.list_(pa.string())), ("role_groups", pa.list_(pa.string())),
    ])
    return candidates, evidence


def taxonomy_report(summary, proposals):
    lines = [
        "# Phase 4D — Taxonomy Candidate Mining", "",
        "Mining creates review proposals only; no taxonomy concept is approved in this phase.", "",
        f"- input_jobs: {summary['input_jobs']}",
        f"- near_duplicate_pairs: {summary['near_duplicate_pairs']}",
        f"- near_cluster_count: {summary['near_cluster_count']}",
        f"- evidence_count: {summary['evidence_count']}",
        f"- proposal_count: {summary['proposal_count']}",
        f"- single_document_proposals: {summary['single_document_proposals']}",
        f"- multi_document_proposals: {summary['multi_document_proposals']}",
        f"- cross_type_normalized_term_count: {summary['cross_type_normalized_term_count']}",
        "", "## proposal_counts_by_type", "",
    ]
    lines += [f"- {entity_type}: {summary['proposal_counts_by_type'][entity_type]}" for entity_type in ENTITY_TYPES]
    for entity_type in ENTITY_TYPES:
        rows = [row for row in proposals if row["suggested_entity_type"] == entity_type]
        rows.sort(key=lambda row: (-row["document_frequency"], -row["occurrence_count"], row["normalized_term"]))
        lines += ["", f"## Top {entity_type}", "", "| Term | Document frequency | Occurrences | Near clusters |", "|---|---:|---:|---:|"]
        if rows:
            for row in rows[:20]:
                term = row["term"].replace("|", "\\|").replace("\n", " ")
                lines.append(f"| {term} | {row['document_frequency']} | {row['occurrence_count']} | {row['near_cluster_frequency']} |")
        else:
            lines.append("| — | 0 | 0 | 0 |")
    lines += ["", "All proposals are PENDING. Frequency prioritizes review but never determines correctness.",
              "Near-duplicate components are an audit metric only; they do not merge or delete canonical jobs."]
    return "\n".join(lines) + "\n"


def run_taxonomy_mining(data, *, progress=lambda message: None, expected_jobs=None):
    import pyarrow as pa
    import pyarrow.parquet as pq

    data = Path(data).resolve()
    source_dir = data / "corpus"
    destination = data / "taxonomy_mining"
    destination.mkdir(parents=True, exist_ok=True)
    summary_path = destination / "summary.json"
    review_path = destination / "review.csv"
    lock = data / ".phase4d.lock"

    protect_review(review_path)
    try:
        stream = lock.open("x", encoding="utf-8")
    except FileExistsError as exc:
        raise PipelineError(f"Existing Phase 4D lock: {lock}") from exc

    try:
        with stream:
            stream.write(f"pid={os.getpid()}\n")
        atomic_json(summary_path, {"status": "running", "step": "phase4d", "recorded_at": recorded_at()})

        corpus_path = source_dir / "cleaned_jobs.parquet"
        near_path = source_dir / "near_duplicate_candidates.parquet"
        manifest_path = source_dir / "summary.json"
        for path in (corpus_path, near_path, manifest_path):
            if not path.exists():
                raise PipelineError(f"Missing Phase 4C artifact: {path}")

        input_hashes = {
            "cleaned_jobs.parquet": file_sha256(corpus_path),
            "near_duplicate_candidates.parquet": file_sha256(near_path),
            "summary.json": file_sha256(manifest_path),
        }
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("status") != "completed" or manifest.get("step") != "phase4c":
            raise PipelineError("Completed Phase 4C manifest required")
        allowed_groups = scope_groups(manifest)
        if expected_jobs is None:
            expected_jobs = manifest.get("unique_jobs_after_exact_dedup")
        if type(expected_jobs) is not int or expected_jobs <= 0:
            raise PipelineError("Invalid canonical job count")
        if manifest.get("unique_jobs_after_exact_dedup") != expected_jobs:
            raise PipelineError(f"Expected {expected_jobs} canonical Phase 4C jobs")
        for name in ("cleaned_jobs.parquet", "near_duplicate_candidates.parquet"):
            if manifest.get("output_hashes", {}).get(name) != input_hashes[name]:
                raise PipelineError(f"Phase 4C hash mismatch: {name}")

        columns = ["job_id", "source_id", "source_row_index", "source_record_id", "title_clean",
                   "description_clean", "requirements_clean", "role_groups"]
        rows = []
        job_ids = set()
        progress("[4D] loading canonical Phase 4C corpus...")
        with pq.ParquetFile(corpus_path) as parquet:
            if parquet.metadata.num_rows != expected_jobs or not set(columns) <= set(parquet.schema_arrow.names):
                raise PipelineError("Phase 4C canonical corpus schema/count mismatch")
            for batch in parquet.iter_batches(batch_size=512, columns=columns):
                for row in batch.to_pylist():
                    job_id = row["job_id"]
                    if not isinstance(job_id, str) or not job_id or job_id in job_ids:
                        raise PipelineError("Invalid or duplicate canonical job_id")
                    job_ids.add(job_id)
                    groups = row["role_groups"]
                    if not isinstance(groups, list) or not groups or len(groups) != len(set(groups)) or any(group not in allowed_groups for group in groups):
                        raise PipelineError("Invalid canonical role_groups")
                    for field in ("title_clean", "description_clean", "requirements_clean"):
                        if row[field] is not None and not isinstance(row[field], str):
                            raise PipelineError(f"Invalid clean text type: {field}")
                    rows.append(row)
        if len(rows) != expected_jobs:
            raise PipelineError("Canonical corpus row-count invariant failed")

        progress("[4D] loading report-only near-duplicate graph...")
        near_columns = ["job_id_a", "job_id_b", "similarity"]
        near_pairs = []
        with pq.ParquetFile(near_path) as parquet:
            expected_pairs = manifest.get("near_duplicate_candidate_pairs")
            if parquet.metadata.num_rows != expected_pairs or not set(near_columns) <= set(parquet.schema_arrow.names):
                raise PipelineError("Near-duplicate artifact schema/count mismatch")
            for batch in parquet.iter_batches(batch_size=4096, columns=near_columns):
                near_pairs.extend(batch.to_pylist())
        job_to_cluster, cluster_count = build_near_clusters(job_ids, near_pairs)

        progress("[4D] mining taxonomy proposals + exact evidence spans...")
        evidence = []
        evidence_keys = set()
        for index, row in enumerate(rows, start=1):
            for item in extract_record(row):
                field_text = row[item["field"]] or ""
                if field_text[item["start"]:item["end"]] != item["surface"]:
                    raise PipelineError("Evidence offset invariant failed")
                key = (row["job_id"], item["field"], item["start"], item["end"],
                       item["normalized_term"], item["suggested_entity_type"])
                if key in evidence_keys:
                    raise PipelineError("Duplicate evidence survived record-level deduplication")
                evidence_keys.add(key)
                evidence.append({
                    **item,
                    "job_id": row["job_id"],
                    "source_id": row["source_id"],
                    "source_row_index": row["source_row_index"],
                    "source_record_id": row["source_record_id"],
                    "role_groups": list(row["role_groups"]),
                })
            if index % 512 == 0 or index == expected_jobs:
                progress(f"[4D] {index:,}/{expected_jobs:,} canonical jobs mined")

        proposals = aggregate_proposals(evidence, job_to_cluster, allowed_groups)
        proposal_by_key = {(row["suggested_entity_type"], row["normalized_term"]): row["proposal_id"] for row in proposals}
        for item in evidence:
            item["proposal_id"] = proposal_by_key[(item["suggested_entity_type"], item["normalized_term"])]
        evidence.sort(key=lambda row: (row["proposal_id"], row["job_id"], row["field"], row["start"], row["end"]))
        reviews = review_rows(proposals, evidence)

        if any(row["review_status"] != "PENDING" for row in proposals):
            raise PipelineError("Phase 4D proposals must all remain PENDING")
        if any(row["occurrence_count"] < row["document_frequency"] or row["document_frequency"] < row["near_cluster_frequency"] for row in proposals):
            raise PipelineError("Proposal frequency invariant failed")

        schemas = output_schemas()
        with TemporaryDirectory(prefix=".taxonomy-mining-", dir=destination) as temporary:
            stage = Path(temporary)
            pq.write_table(pa.Table.from_pylist(proposals, schema=schemas[0]), stage / "candidates.parquet")
            pq.write_table(pa.Table.from_pylist(evidence, schema=schemas[1]), stage / "evidence.parquet")
            write_review(stage / "review.csv", reviews)

            type_counts = Counter(row["suggested_entity_type"] for row in proposals)
            normalized_types = defaultdict(set)
            for row in proposals:
                normalized_types[row["normalized_term"]].add(row["suggested_entity_type"])
            summary = {
                "status": "completed", "step": "phase4d", "recorded_at": recorded_at(),
                "role_scope_groups": list(allowed_groups), "input_jobs": expected_jobs, "near_duplicate_pairs": len(near_pairs),
                "near_cluster_count": cluster_count, "evidence_count": len(evidence),
                "proposal_count": len(proposals),
                "proposal_counts_by_type": {entity_type: type_counts[entity_type] for entity_type in ENTITY_TYPES},
                "single_document_proposals": sum(row["document_frequency"] == 1 for row in proposals),
                "multi_document_proposals": sum(row["document_frequency"] > 1 for row in proposals),
                "cross_type_normalized_term_count": sum(len(types) > 1 for types in normalized_types.values()),
                "input_hashes": input_hashes, "code_fingerprint": code_fingerprint(),
                "policy": {
                    "review_status": "PENDING",
                    "document_frequency": "primary review-priority metric; max one count per canonical JD",
                    "near_cluster_frequency": "secondary audit metric from Phase 4C near-duplicate connected components",
                    "raw_data_dependency": False,
                    "auto_alias_merge_group": False,
                },
            }
            atomic_text(stage / "REPORT.md", taxonomy_report(summary, proposals))

            # Freeze inputs again immediately before publication.
            if (file_sha256(corpus_path) != input_hashes["cleaned_jobs.parquet"]
                    or file_sha256(near_path) != input_hashes["near_duplicate_candidates.parquet"]
                    or file_sha256(manifest_path) != input_hashes["summary.json"]):
                raise PipelineError("Phase 4C input changed during taxonomy mining")
            protect_review(review_path)
            names = ("candidates.parquet", "evidence.parquet", "review.csv", "REPORT.md")
            summary["output_hashes"] = {name: file_sha256(stage / name) for name in names}
            for name in names:
                os.replace(stage / name, destination / name)
            atomic_json(summary_path, summary)
        progress("[4D] completed")
        return summary
    except BaseException as exc:
        atomic_json(summary_path, {
            "status": "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed",
            "step": "phase4d", "recorded_at": recorded_at(), "error": str(exc),
        })
        raise
    finally:
        lock.unlink(missing_ok=True)
