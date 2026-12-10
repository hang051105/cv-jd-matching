"""Pure runtime contract. Reuses the reviewed taxonomy normalization and ID convention."""
import re
import unicodedata

from .errors import PipelineError
from .hashing import digest
from .taxonomy_mining_rules import ENTITY_TYPES, normalize_term
from .role_discovery import GROUPS

FIELDS = ('concept_id', 'entity_type', 'canonical', 'aliases', 'group', 'relations')
DEFAULT_VERSION = '1.0.0'
# Taxonomy classifications are broader than the corpus-routing role families.
# Keep the routing registry unchanged: these labels never imply equivalence.
ROLE_TAXONOMY_GROUPS = set(GROUPS) | {
    'ROLE_BUSINESS_ANALYST',
    'ROLE_CULINARY', 'ROLE_ADMINISTRATION', 'ROLE_ENGINEERING', 'ROLE_SECURITY',
    'ROLE_CUSTOMER_SERVICE', 'ROLE_RESEARCH',
    'ROLE_SOFTWARE_DEVELOPMENT', 'ROLE_DATA_AI', 'ROLE_ARCHITECTURE',
    'ROLE_ANALYTICS', 'ROLE_PRODUCT', 'ROLE_PROJECT_DELIVERY',
    'ROLE_ENGINEERING_MANAGEMENT', 'ROLE_DEVOPS', 'ROLE_CONSULTING',
    'ROLE_MANAGEMENT',
    'ROLE_INFRASTRUCTURE', 'ROLE_FINANCE', 'ROLE_HR', 'ROLE_SALES_MARKETING',
    'ROLE_DESIGN_CONTENT', 'ROLE_OPERATIONS', 'ROLE_HEALTHCARE', 'ROLE_LEGAL',
    'ROLE_EDUCATION_RESEARCH',
    'ROLE_TEAM_LEADERSHIP', 'ROLE_SYSTEMS_ENGINEERING',
}

# Direct evidence only: these pairs never authorize cross-type matching/scoring.
# Direction is normalized because RELATED_TO is symmetric at runtime.
CROSS_ENTITY_RELATED_PAIRS = frozenset(frozenset(pair) for pair in (
    ('CERTIFICATION', 'TECHNICAL_SKILL'), ('CERTIFICATION', 'LANGUAGE'),
    ('ROLE', 'TECHNICAL_SKILL'), ('ROLE', 'INDUSTRY'),
    ('INDUSTRY', 'TECHNICAL_SKILL'), ('MAJOR', 'TECHNICAL_SKILL'),
    ('MAJOR', 'INDUSTRY'), ('MAJOR', 'LANGUAGE'),
    ('TECHNICAL_SKILL', 'SOFT_SKILL'),
))


def cross_entity_related_allowed(left: str, right: str) -> bool:
    return frozenset((left, right)) in CROSS_ENTITY_RELATED_PAIRS


def validate_version(version: str) -> None:
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise PipelineError('Version must be numeric major.minor.patch')


def concept_id(kind: str, canonical: str) -> str:
    return 'taxonomy_' + digest([kind, normalize_term(canonical)])


def validate_concepts(rows: list[dict], *, stable_ids: bool = False) -> list[dict]:
    if not rows:
        raise PipelineError('Empty taxonomy is not releasable')
    concepts, ids, owners = [], set(), {}
    for row in rows:
        if not set(FIELDS[:-1]) <= set(row) <= set(FIELDS):
            raise PipelineError('Runtime concept must contain the five base fields and optional relations')
        kind, canonical = row['entity_type'], row['canonical']
        if kind not in ENTITY_TYPES:
            raise PipelineError(f'Invalid entity type: {kind}')
        def clean_string(value):
            return isinstance(value, str) and bool(normalize_term(value)) and value == value.strip()
        if not clean_string(canonical):
            raise PipelineError('Canonical must be nonblank and trimmed')
        cid = row['concept_id']
        valid_id = (clean_string(cid) and not any(c.isspace() or unicodedata.category(c) == 'Cc' for c in cid)) if stable_ids else cid == concept_id(kind, canonical)
        if not valid_id or cid in ids:
            raise PipelineError('Invalid, duplicate or nondeterministic concept_id')
        ids.add(cid)
        key = kind, normalize_term(canonical)
        if key in owners:
            raise PipelineError('Canonical collision')
        owners[key] = cid
        group = row['group']
        if group is not None and (not clean_string(group) or '|' in group
                or any(unicodedata.category(c) == 'Cc' for c in group)
                or (kind == 'ROLE' and group not in ROLE_TAXONOMY_GROUPS)):
            raise PipelineError('Invalid group; explicit non-ROLE groups have no registry')
        if not isinstance(row['aliases'], list) or not all(clean_string(a) for a in row['aliases']):
            raise PipelineError('Aliases must be a list of trimmed nonblank strings')
        relations = row.get('relations', [])
        if not isinstance(relations, list) or any(not isinstance(r, dict) or
                set(r) != {'type', 'target_concept_id'} or
                r['type'] not in ('RELATED_TO', 'SPECIALIZATION_OF', 'PARENT_OF', 'EQUIVALENT_TO') or
                not clean_string(r['target_concept_id']) for r in relations):
            raise PipelineError('Invalid taxonomy relation')
        concept = {**row, 'aliases': sorted(row['aliases'], key=lambda a: (normalize_term(a), a))}
        # Empty relations have no semantic content: preserve legacy five-field hashes.
        concept.pop('relations', None)
        if relations:
            concept['relations'] = sorted([dict(r) for r in relations], key=lambda r: (r['type'], r['target_concept_id']))
        concepts.append(concept)
    for row in concepts:
        if any(r['target_concept_id'] not in ids for r in row.get('relations', [])):
            raise PipelineError('Relation target must belong to the same taxonomy snapshot')
        for alias in row['aliases']:
            key = row['entity_type'], normalize_term(alias)
            if key in owners:
                raise PipelineError('Alias collision (including self-canonical/duplicate alias)')
            owners[key] = row['concept_id']
    by_id = {row['concept_id']: row for row in concepts}
    representatives = {cid: cid for cid in ids}
    def representative(cid):
        while representatives[cid] != cid:
            representatives[cid] = representatives[representatives[cid]]
            cid = representatives[cid]
        return cid
    for row in concepts:
        for relation in row.get('relations', []):
            if relation['type'] == 'EQUIVALENT_TO':
                left, right = representative(row['concept_id']), representative(relation['target_concept_id'])
                representatives[left] = right
    hierarchy = {cid: set() for cid in ids}
    for row in concepts:
        seen = set()
        for relation in row.get('relations', []):
            target, kind = relation['target_concept_id'], relation['type']
            if target == row['concept_id']:
                raise PipelineError('Relation cannot reference its own concept')
            if (kind, target) in seen:
                raise PipelineError('Duplicate taxonomy relation')
            seen.add((kind, target))
            if kind != 'RELATED_TO' and by_id[target]['entity_type'] != row['entity_type']:
                raise PipelineError('Equivalent and hierarchy relations require the same entity type')
            if (kind == 'RELATED_TO' and by_id[target]['entity_type'] != row['entity_type']
                    and not cross_entity_related_allowed(row['entity_type'], by_id[target]['entity_type'])):
                raise PipelineError('Cross-entity RELATED_TO pair is not approved by evidence policy')
            if kind == 'SPECIALIZATION_OF':
                hierarchy[row['concept_id']].add(target)
            elif kind == 'PARENT_OF':
                hierarchy[target].add(row['concept_id'])
    # Equivalence classes cannot be their own ancestor, even via multiple edges.
    collapsed = {representative(cid): set() for cid in ids}
    for cid, targets in hierarchy.items():
        for target in targets:
            left, right = representative(cid), representative(target)
            if left == right:
                raise PipelineError('Equivalent concepts cannot have a hierarchy relation')
            collapsed[left].add(right)
    hierarchy = collapsed
    indegree = {cid: 0 for cid in hierarchy}
    for targets in hierarchy.values():
        for target in targets:
            indegree[target] += 1
    ready = [cid for cid, count in indegree.items() if not count]
    visited = 0
    while ready:
        cid = ready.pop()
        visited += 1
        for target in hierarchy[cid]:
            indegree[target] -= 1
            if not indegree[target]:
                ready.append(target)
    if visited != len(hierarchy):
        raise PipelineError('Taxonomy hierarchy contains a cycle')
    return sorted(concepts, key=lambda c: (c['entity_type'], normalize_term(c['canonical']), c['concept_id']))


def runtime_hash(concepts: list[dict]) -> str:
    return digest(validate_concepts(concepts))


def validate_artifact(artifact: dict) -> list[dict]:
    validate_version(artifact['version'])
    if artifact.get('status') != 'VALIDATED':
        raise PipelineError('Import requires a VALIDATED export artifact')
    concepts = validate_concepts(artifact['concepts'])
    if (artifact['concept_count'] != len(concepts)
            or artifact['alias_count'] != sum(len(c['aliases']) for c in concepts)
            or artifact['runtime_hash'] != digest(concepts)):
        raise PipelineError('Runtime count/hash mismatch')
    if not re.fullmatch('[0-9a-f]{64}', artifact.get('source_hash', '')):
        raise PipelineError('Invalid source hash')
    return concepts


def validate_transition(before: str, after: str) -> None:
    if (before, after) not in {('DRAFT', 'VALIDATED'), ('VALIDATED', 'PUBLISHED'), ('PUBLISHED', 'DEPRECATED')}:
        raise PipelineError(f'Invalid taxonomy transition: {before} -> {after}')
