"""Version-pinned, in-memory exact/alias taxonomy lookup. No mining or semantic calls."""
import copy
import logging
import re
from collections import deque

from data_pipeline.errors import PipelineError
from data_pipeline.taxonomy_release_validation import cross_entity_related_allowed
from data_pipeline.taxonomy_release_validation import normalize_term  # Legacy context/release utility; unchanged.
from app.services.taxonomy_normalization import normalize_taxonomy_text, NORMALIZATION_VERSION
from app.services.taxonomy_acronyms import ACRONYM_POLICY_VERSION

logger = logging.getLogger(__name__)


class TaxonomyGraph:
    """Reviewed equivalence and directed specialization; relatedness is never transitive."""
    def __init__(self, concepts):
        self.concepts = copy.deepcopy(concepts)
        self.equivalent = {cid: set() for cid in concepts}
        self.parents = {cid: set() for cid in concepts}
        self.related = {cid: set() for cid in concepts}
        for cid, concept in concepts.items():
            for edge in concept.get('relations', []):
                target = edge['target_concept_id']
                if target not in concepts or target == cid:
                    raise PipelineError('Invalid runtime relation target')
                if edge['type'] == 'EQUIVALENT_TO':
                    self.equivalent[cid].add(target)
                    self.equivalent[target].add(cid)
                elif edge['type'] == 'RELATED_TO':
                    self.related[cid].add(target)
                    self.related[target].add(cid)
                elif edge['type'] == 'SPECIALIZATION_OF':
                    self.parents[cid].add(target)
                elif edge['type'] == 'PARENT_OF':
                    self.parents[target].add(cid)

    def _path(self, start, target, *, hierarchy=False):
        queue, seen = deque([(start, [start], False)]), {(start, False)}
        while queue:
            current, path, specialized = queue.popleft()
            if current == target and len(path) > 1:
                return path, specialized
            steps = [(cid, specialized) for cid in sorted(self.equivalent[current])]
            if hierarchy:
                steps += [(cid, True) for cid in sorted(self.parents[current])]
            for cid, flag in steps:
                if (cid, flag) not in seen:
                    seen.add((cid, flag))
                    queue.append((cid, path + [cid], flag))
        return None

    def resolve(self, candidate_id, required_id):
        c, r = self.concepts.get(candidate_id), self.concepts.get(required_id)
        if not c or not r or c['entity_type'] != r['entity_type'] or candidate_id == required_id:
            return None
        path = self._path(candidate_id, required_id)
        if path:
            return {'type': 'EQUIVALENT_TO', 'direction': 'SYMMETRIC', 'path': path[0], 'equivalent': True}
        path = self._path(candidate_id, required_id, hierarchy=True)
        if path and path[1]:
            return {'type': 'SPECIALIZATION_OF', 'direction': 'NARROWER', 'path': path[0], 'equivalent': False}
        path = self._path(required_id, candidate_id, hierarchy=True)
        if path and path[1]:
            return {'type': 'PARENT_OF', 'direction': 'BROADER', 'path': list(reversed(path[0])), 'equivalent': False}
        if required_id in self.related[candidate_id]:
            return {'type': 'RELATED_TO', 'direction': 'SYMMETRIC', 'path': [candidate_id, required_id], 'equivalent': False}
        return None

    def direct_evidence(self, source_id, target_id):
        """Inspect a direct association, including approved cross-type evidence.

        Matching uses resolve(), which deliberately excludes cross-type pairs.
        This separate result never authorizes satisfaction or a scoring tier.
        """
        left, right = self.concepts.get(source_id), self.concepts.get(target_id)
        if not left or not right or target_id not in self.related.get(source_id, ()):
            return None
        cross_type = left['entity_type'] != right['entity_type']
        if cross_type and not cross_entity_related_allowed(left['entity_type'], right['entity_type']):
            return None
        return {'type': 'RELATED_TO', 'direction': 'SYMMETRIC', 'path': [source_id, target_id],
                'equivalent': False, 'cross_entity_type': cross_type, 'evidence_only': True,
                'authorizes_requirement_satisfaction': False}


class TaxonomyService:
    normalization_version = NORMALIZATION_VERSION
    acronym_policy_version = ACRONYM_POLICY_VERSION

    def __init__(self, repository):
        self.repository = repository
        self.version = None
        self.by_id = {}
        self.by_canonical = {}
        self.by_alias = {}
        self.by_group = {}
        self.derived_alias_sources = {}
        self.ambiguous_derived_aliases = {}

    async def refresh(self, version: str | None = None) -> None:
        if version is None:
            version = await self.repository.default_version()
        metadata = await self.repository.get_version(version)
        if not metadata or metadata['status'] != 'PUBLISHED':
            raise PipelineError('Runtime only loads PUBLISHED taxonomy')
        rows = await self.repository.verify(metadata)
        current = await self.repository.get_version(version)
        if not current or current['status'] != 'PUBLISHED' or current.get('runtime_hash') != metadata.get('runtime_hash'):
            raise PipelineError('Taxonomy changed while loading; refresh was not installed')
        by_id, canonical, aliases, groups = {}, {}, {}, {}
        owners = {}

        def register(kind, text, concept, target):
            key = kind, normalize_taxonomy_text(text)
            previous = owners.get(key)
            if previous is not None and previous != concept['concept_id']:
                ids = sorted([previous, concept['concept_id']])
                message = f'Taxonomy normalization collision: version={version}, key={key!r}, concepts={ids!r}'
                logger.error(message)
                raise PipelineError(message)
            owners[key] = concept['concept_id']
            target[key] = concept  # Duplicate spellings owned by the same concept are safe.

        for c in rows:
            by_id[c['concept_id']] = c
            register(c['entity_type'], c['canonical'], c, canonical)
            for alias in c['aliases']:
                register(c['entity_type'], alias, c, aliases)
            if c['group'] is not None:
                groups.setdefault(c['group'], []).append(c)
        # Derive only abbreviations explicitly written in a verified canonical.
        # Never infer every possible initialism or replace a reviewed alias.
        from .taxonomy_acronyms import parenthetical_acronym
        proposed = {}
        for c in by_id.values():
            short = parenthetical_acronym(c['canonical'])
            if short:
                key = c['entity_type'], normalize_taxonomy_text(short)
                proposed.setdefault(key, {})[c['concept_id']] = c
        derived, ambiguous = {}, {}
        for key, choices in proposed.items():
            existing = owners.get(key)
            ids = set(choices) | ({existing} if existing else set())
            if len(ids) != 1:
                ambiguous[key] = sorted(ids)
                continue
            if existing is None:
                concept = next(iter(choices.values()))
                aliases[key] = concept
                derived[key] = {'concept_id': concept['concept_id'], 'canonical': concept['canonical'],
                                'policy': self.acronym_policy_version}
        from .source_skill_labels import LABELS
        for label, name in LABELS.items():
            key = ('TECHNICAL_SKILL', normalize_taxonomy_text(label))
            concept = canonical.get(('TECHNICAL_SKILL', normalize_taxonomy_text(name)))
            if concept and key not in owners and key not in aliases:
                aliases[key] = concept
                derived[key] = {'concept_id': concept['concept_id'], 'canonical': concept['canonical'],
                                'policy': 'REVIEWED_VI_SKILL_LABEL_V1'}
        # A failed refresh leaves the previous complete pinned snapshot intact.
        self.by_id, self.by_canonical, self.by_alias, self.by_group = by_id, canonical, aliases, groups
        self.version = version
        self.derived_alias_sources, self.ambiguous_derived_aliases = derived, ambiguous

    def lookup(self, text: str, entity_type: str) -> dict | None:
        key = entity_type, normalize_taxonomy_text(text)
        return copy.deepcopy(self.by_canonical.get(key) or self.by_alias.get(key))

    def get_concept(self, concept_id: str) -> dict | None:
        return copy.deepcopy(self.by_id.get(concept_id))

    def concepts_in_group(self, group: str, entity_type: str | None = None) -> list[dict]:
        return copy.deepcopy([r for r in self.by_group.get(group, [])
                              if entity_type is None or r['entity_type'] == entity_type])

    def scan_text(self, text: str, entity_type: str | None = None) -> list[dict]:
        """Return matching concepts, not Evidence offsets on normalized text."""
        from .taxonomy_normalization import (normalized_spans, contextual_concept, contextual_alias_is_safe,
            independent_technical_anchors,taxonomy_context_anchor)
        normalized, offsets = normalized_spans(text)
        found = {};hits=[]
        for (kind, term), concept in (*self.by_canonical.items(), *self.by_alias.items()):
            if entity_type is not None and kind != entity_type:
                continue
            for match in re.finditer(r'(?<![\w.+#])' + re.escape(term) + r'(?![\w+#]|\.[\w])', normalized):
                a, b = offsets[match.start()][0], offsets[match.end() - 1][1]
                resolved = contextual_concept(text[a:b], concept, self.by_canonical, text, a, b)
                hits.append((a,b,kind,resolved,'EXACT' if (kind,term) in self.by_canonical else 'ALIAS'))
        anchors=independent_technical_anchors(text,hits)
        for a,b,kind,resolved,method in hits:
            if resolved:
                anchor=taxonomy_context_anchor(text,a,b,resolved,anchors)
                if contextual_alias_is_safe(text[a:b],resolved['canonical'],text,a,b,
                        concept_group=resolved.get('group'),context_anchor=anchor):
                    found[resolved['concept_id']] = resolved
        return copy.deepcopy([found[k] for k in sorted(found)])
