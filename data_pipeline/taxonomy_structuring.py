

from collections import Counter, defaultdict

from .hashing import digest
from .taxonomy_mining_rules import ENTITY_TYPES, normalize_term


class Issues:
    def __init__(self):
        self.items = defaultdict(set)

    def add(self, category, detail):
        self.items[category].add(str(detail))

    def __bool__(self):
        return any(self.items.values())

    def counts(self):
        return {key + '_count': len(values) for key, values in sorted(self.items.items())}

    def samples(self):
        return {key: sorted(values)[:20] for key, values in sorted(self.items.items())}


def structure_taxonomy(entries, candidates, evidence, issues):
    """Entries already contain validated human decisions; collect conflicts, never repair."""
    accepted = defaultdict(list)
    rejected = []
    for pid, row in sorted(entries.items()):
        if row['decision'] == 'ACCEPT':
            accepted[(row['entity_type'], normalize_term(row['canonical']))].append(pid)
        elif row['decision'] == 'REJECT':
            rejected.append({key: row[key] for key in ('proposal_id', 'term', 'normalized_term', 'suggested_entity_type', 'decision', 'note')})
    concepts, proposal_target, alias_values = {}, {}, defaultdict(list)
    for key, ids in sorted(accepted.items()):
        if len(ids) != 1:
            issues.add('canonical_collision', f'{key}: {", ".join(ids)}')
            continue
        pid = ids[0]
        row = entries[pid]
        concept = {'concept_id': 'taxonomy_' + digest(list(key)), 'entity_type': key[0],
                   'canonical': row['canonical'], 'normalized_canonical': key[1],
                   'aliases': [], 'group': row['group'] or None, 'source_proposal_ids': [pid],
                   'document_frequency': 0, 'evidence_count': 0}
        concepts[key] = concept
        proposal_target[pid] = key
        alias_values[key].extend([row['term'], *candidates[pid]['observed_variants'], *row['aliases']])
    for pid, row in sorted(entries.items()):
        if row['decision'] != 'MERGE':
            continue
        key = row['entity_type'], normalize_term(row['canonical'])
        target = concepts.get(key)
        if target is None:
            issues.add('invalid_merge', f'{pid}: target must resolve to one ACCEPT canonical of the same type: {key}')
            continue
        if row['group'] and row['group'] != target['group']:
            issues.add('invalid_group', f'{pid}: MERGE group differs from ACCEPT target group')
            continue
        target['source_proposal_ids'].append(pid)
        proposal_target[pid] = key
        alias_values[key].extend([row['term'], *candidates[pid]['observed_variants'], *row['aliases']])
    owners = {}
    for key, concept in sorted(concepts.items()):
        unique = {}
        for value in sorted(alias_values[key], key=lambda v: (normalize_term(v), v.strip())):
            value = value.strip()
            normalized = normalize_term(value)
            if not normalized or normalized == key[1]:
                continue
            unique.setdefault(normalized, value)
        for normalized, value in sorted(unique.items()):
            alias_key = key[0], normalized
            if alias_key in accepted and alias_key != key:
                issues.add('alias_collision', f'{alias_key}: alias of {key} collides with another canonical')
            if alias_key in owners and owners[alias_key] != key:
                issues.add('alias_collision', f'{alias_key}: alias owned by {owners[alias_key]} and {key}')
            owners[alias_key] = key
            concept['aliases'].append(value)
    jobs = defaultdict(set)
    for item in evidence:
        key = proposal_target.get(item['proposal_id'])
        if key is not None:
            jobs[key].add(item['job_id'])
            concepts[key]['evidence_count'] += 1
    cross_types = defaultdict(set)
    for key, concept in concepts.items():
        concept['document_frequency'] = len(jobs[key])
        concept['source_proposal_ids'].sort()
        cross_types[key[1]].add(key[0])
    cross_type = {name: sorted(types) for name, types in sorted(cross_types.items()) if len(types) > 1}
    draft = sorted(concepts.values(), key=lambda c: (ENTITY_TYPES.index(c['entity_type']), c['normalized_canonical'], c['concept_id']))
    return draft, rejected, cross_type


def output_schemas():
    import pyarrow as pa

    draft = pa.schema([('concept_id', pa.string()), ('entity_type', pa.string()), ('canonical', pa.string()),
                       ('normalized_canonical', pa.string()), ('aliases', pa.list_(pa.string())), ('group', pa.string()),
                       ('source_proposal_ids', pa.list_(pa.string())), ('document_frequency', pa.int64()), ('evidence_count', pa.int64())])
    rejected = pa.schema([(name, pa.string()) for name in
                         ('proposal_id', 'term', 'normalized_term', 'suggested_entity_type', 'decision', 'note')])
    return draft, rejected


def concept_statistics(draft):
    counts = Counter(row['entity_type'] for row in draft)
    return {'taxonomy_concept_count': len(draft), 'alias_count': sum(len(row['aliases']) for row in draft),
            'counts_by_type': {kind: counts[kind] for kind in ENTITY_TYPES},
            'concepts_with_group': sum(bool(row['group']) for row in draft),
            'concepts_without_group': sum(not row['group'] for row in draft)}
