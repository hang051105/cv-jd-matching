"""Immutable derived mention mappings. Never parse, extract, or rewrite sources."""
from types import SimpleNamespace
from pymongo import ASCENDING
from pymongo.errors import DuplicateKeyError
from app.models.base import utc_now
from app.services.taxonomy_normalization import normalize_taxonomy_text, NORMALIZATION_VERSION, contextual_alias_is_safe, contextual_concept, CONTEXTUAL_ALIAS_KEYS
from app.domain.entity import EntityMention, CandidateMention, EntityType, NormalizationMethod


def normalize_mentions(mentions, taxonomy, categories=None, selections=None, contexts=None, *, source_taxonomy_version=None):
    categories = categories or {}
    selections = dict(selections or {})
    # A recruiter's choice stored on the mention itself (manual review rows such as
    # JD072 'Data Engineering' -> Data Engineer) is a selection too; a lexical
    # re-normalization for a new taxonomy must not silently drop it (20/11/2026).
    for original in mentions:
        if (original.normalization_method == NormalizationMethod.RECRUITER_SELECTED
                and original.concept_id and original.id not in selections):
            selections[original.id] = original.concept_id
    contexts = contexts or {}
    output = []
    for original in mentions:
        mention = original.model_copy(deep=True)
        kinds = [mention.entity_type.value]
        if mention.entity_type == 'CAPABILITY':
            category = categories.get(mention.id)
            kinds = [{'technical': 'TECHNICAL_SKILL', 'soft_skill': 'SOFT_SKILL'}[category]] if category in ('technical', 'soft_skill') else ['TECHNICAL_SKILL', 'SOFT_SKILL']
        # Semantic decisions are already typed extraction output. A lexical
        # lookup cannot revalidate their meaning. Preserve only on the pinned
        # release; a release change needs a fresh decision, never relabelling.
        same_release = source_taxonomy_version is None or source_taxonomy_version == getattr(taxonomy, 'version', None)
        semantic = getattr(taxonomy, 'by_id', {}).get(mention.concept_id)
        if (mention.normalization_method == NormalizationMethod.SEMANTIC
                and same_release and semantic and semantic['entity_type'] in kinds
                and mention.normalization_score is not None and mention.id not in selections):
            mention.canonical_name = semantic['canonical']
            output.append(mention)
            continue
        if mention.normalization_method == NormalizationMethod.SEMANTIC:
            mention.detection_reasons.append('SEMANTIC_MAPPING_REVALIDATION_REQUIRED')
        matches = [c for kind in kinds if (c := taxonomy.lookup(mention.surface, kind))]
        concept = matches[0] if len(matches) == 1 else None
        if concept is None and mention.entity_type=='ROLE':
            from app.services.jd_extractor.role_alternatives import expanded_alternatives
            proven={}
            for ev in contexts.get(mention.id,[]):
                a,b=mention.evidence.start-ev.start,mention.evidence.end-ev.start
                if (ev.document_id!=mention.evidence.document_id or not 0<=a<b<=len(ev.text)
                        or ev.text[a:b]!=mention.surface):continue
                for _,_,parts in expanded_alternatives(ev.text,getattr(taxonomy,'by_canonical',{}),getattr(taxonomy,'by_alias',{})):
                    for left,right,target in parts:
                        if (left,right)==(a,b):proven[target['concept_id']]=target
            if len(proven)==1:concept=next(iter(proven.values()))
        if concept is None and mention.entity_type=='ROLE':
            # Same rule as CV extraction: a pure seniority grade qualifies the
            # base role ('Senior Frontend Developer' → Frontend Developer).
            from app.services.cv_extractor.structural import split_seniority
            base, grade = split_seniority(mention.surface)
            if grade:
                concept = taxonomy.lookup(base, 'ROLE')
        if concept is None:
            # Extraction and matching must share the same unique, typed initial
            # expansion. Never enumerate language-specific abbreviations here.
            from app.services.source_candidates import acronym_matches
            expanded = [c for c in getattr(taxonomy, 'by_id', {}).values() if c['entity_type'] in kinds
                and acronym_matches(mention.surface, c['canonical'])]
            if len(expanded) == 1:
                concept = expanded[0]
        if concept and normalize_taxonomy_text(mention.surface) in ('lora', 'csv', 'ios'):
            evidence = [mention.evidence, *contexts.get(mention.id, [])]
            resolved = {}
            for ev in evidence:
                a, b = mention.evidence.start - ev.start, mention.evidence.end - ev.start
                if (ev.document_id != mention.evidence.document_id or not 0 <= a < b <= len(ev.text)
                        or ev.text[a:b] != mention.surface):
                    continue
                target = contextual_concept(mention.surface, concept, taxonomy.by_canonical, ev.text, a, b)
                if target:
                    resolved[target['concept_id']] = target
            concept = next(iter(resolved.values())) if len(resolved) == 1 else None
        if (concept and normalize_taxonomy_text(mention.surface) in CONTEXTUAL_ALIAS_KEYS
                and normalize_taxonomy_text(mention.surface) != normalize_taxonomy_text(concept['canonical'])):
            evidence = [mention.evidence, *contexts.get(mention.id, [])]
            safe = any(ev.document_id == mention.evidence.document_id
                       and ev.start <= mention.evidence.start and mention.evidence.end <= ev.end
                       and ev.text[mention.evidence.start - ev.start:mention.evidence.end - ev.start] == mention.surface
                       and contextual_alias_is_safe(mention.surface, concept['canonical'], ev.text,
                           mention.evidence.start - ev.start, mention.evidence.end - ev.start) for ev in evidence)
            if not safe:
                concept = None
        selected = False
        if concept is None and mention.id in selections:
            concept = taxonomy.get_concept(selections[mention.id])
            selected = concept is not None and concept['entity_type'] in kinds
            if not selected:
                concept = None
        mention.concept_id = concept['concept_id'] if concept else None
        mention.canonical_name = concept['canonical'] if concept else None
        mention.normalization_method = NormalizationMethod(('EXACT' if normalize_taxonomy_text(mention.surface) == normalize_taxonomy_text(concept['canonical']) else 'ALIAS') if concept else 'UNRESOLVED')
        mention.normalization_score = 1.0 if concept else None
        if selected:
            mention.normalization_method = NormalizationMethod.RECRUITER_SELECTED
        if concept:
            mention.entity_type = EntityType(concept['entity_type'])
        output.append(mention)
    return output


class NormalizationSnapshots:
    def __init__(self, database, runtime):
        self.rows = database['normalization_snapshots']
        self.runtime = runtime

    async def get(self, kind, source, taxonomy_version):
        await self.rows.create_index([('kind', ASCENDING), ('source_id', ASCENDING),
            ('taxonomy_version', ASCENDING), ('normalizer_version', ASCENDING)], unique=True,
            name='uq_normalization_source_taxonomy')
        key = dict(kind=kind, source_id=str(source.id), taxonomy_version=taxonomy_version,
                   normalizer_version=NORMALIZATION_VERSION)
        row = await self.rows.find_one(key)
        if row is None:
            taxonomy = await self.runtime.taxonomy(taxonomy_version)
            categories = {mid: a.category.value for a in source.requirement_atoms for mid in a.mention_ids} if kind == 'JD' else {}
            selections = {mid: a.selected_concept_id for a in source.requirement_atoms if a.selected_concept_id for mid in a.mention_ids} if kind == 'JD' else {}
            evidence = [ev for field in ('requirement_atoms', 'employments', 'projects', 'educations', 'certifications', 'languages')
                        for fact in getattr(source, field, []) for ev in getattr(fact, 'evidence', [])]
            contexts = {m.id: [ev for ev in evidence if ev.document_id == m.evidence.document_id
                         and ev.start <= m.evidence.start and m.evidence.end <= ev.end]
                        for m in source.mentions if m.entity_type=='ROLE' or normalize_taxonomy_text(m.surface) in (CONTEXTUAL_ALIAS_KEYS | {'lora', 'csv', 'ios'})}
            mentions = normalize_mentions(source.mentions, taxonomy, categories, selections, contexts,
                source_taxonomy_version=getattr(source, 'taxonomy_version', None))
            row = {**key, 'mentions': [m.model_dump(mode='json') for m in mentions],
                   'extractor_version': source.extractor_version, 'created_at': utc_now()}
            try:
                await self.rows.insert_one(row)
            except DuplicateKeyError:
                row = await self.rows.find_one(key)
        cls = EntityMention if kind == 'JD' else CandidateMention
        mentions = [cls.model_validate(m) for m in row['mentions']]
        if kind == 'JD':
            atoms = [a.model_copy(deep=True) for a in source.requirement_atoms]
            mapped = {m.id: m for m in mentions}
            for atom in atoms:
                if atom.mention_ids and all(mapped[mid].concept_id for mid in atom.mention_ids):
                    atom.resolution_status = 'RESOLVED'
            return source.model_copy(update={'taxonomy_version': taxonomy_version, 'mentions': mentions,
                'requirement_atoms': atoms}), str(row['_id'])
        return source.model_copy(update={'taxonomy_version': taxonomy_version, 'mentions': mentions}), str(row['_id'])
