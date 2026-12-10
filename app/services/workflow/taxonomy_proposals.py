"""Source-backed review inbox; proposals never mutate published taxonomy."""
from hashlib import sha256
from bson import ObjectId

from app.core.exceptions import require, WorkflowError
from data_pipeline.errors import PipelineError
from app.models.base import utc_now
from app.services.taxonomy_normalization import normalize_taxonomy_text as normalize_term
from .access import require_admin
from .proposal_evidence import atomic_term, compact_candidates, source_sentence, unique_sources


def candidates(version):
    active = [c for c in version.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')]
    for mention in version.mentions:
        if (mention.concept_id and getattr(mention, 'normalization_method', None) != 'RECRUITER_SELECTED') or not any(any(e.start <= mention.evidence.start and e.end >= mention.evidence.end
                for e in c.evidence) for c in active):
            continue
        if mention.entity_type not in ('TECHNICAL_SKILL', 'SOFT_SKILL', 'ROLE', 'INDUSTRY',
                'MAJOR', 'DEGREE', 'CERTIFICATION', 'LANGUAGE', 'CAPABILITY'):
            continue
        clause = next(c for c in active if any(e.start <= mention.evidence.start and e.end >= mention.evidence.end for e in c.evidence))
        if atomic_term(mention.surface):
            yield mention.surface, mention.entity_type.value, clause.evidence
    for clause in active:
        if not any(any(e.start <= m.evidence.start and e.end >= m.evidence.end for e in clause.evidence) for m in version.mentions):
            # Unmatched prose belongs in requirement review, not vocabulary.
            for ev in clause.evidence:
                for a, b in compact_candidates(ev.text):
                    yield ev.text[a:b], None, [ev]


class TaxonomyProposalService:
    def __init__(self, database, taxonomy, semantic=None):
        self.database = database
        self.rows = database['taxonomy_proposals']
        self.taxonomy = taxonomy
        self.semantic = semantic

    async def collect(self, version):
        # A contextually unresolved known alias needs disambiguation, not a
        # duplicate concept. Check the pinned release, never a newer default.
        known=set()
        if self.taxonomy is not None and getattr(version,'taxonomy_version',None):
            for concept in await self.taxonomy.snapshot(version.taxonomy_version):
                known.update((concept['entity_type'],normalize_term(name))
                    for name in [concept['canonical'],*concept.get('aliases',[])])
        for surface, kind, evidence in candidates(version):
            term = ' '.join(surface.split())
            if not term or (kind,normalize_term(term)) in known:
                continue
            key = sha256(f'{kind}:{normalize_term(term)}'.encode()).hexdigest()
            source = {'source_type': 'JD', 'job_id': str(version.job_id), 'version_number': version.version_number,
                'document_id': str(version.source_document_id),
                'text': ' '.join(e.text for e in evidence),
                'start': min(e.start for e in evidence), 'end': max(e.end for e in evidence),
                'section': evidence[0].section, 'page': evidence[0].page}
            anchor = next((m for m in version.mentions if m.surface == surface and any(
                e.start <= m.evidence.start and e.end >= m.evidence.end for e in evidence)), None)
            if anchor:
                source.update(start=anchor.evidence.start, end=anchor.evidence.end)
            selected = next((m for m in version.mentions if m.surface == surface
                and getattr(m, 'normalization_method', None) == 'RECRUITER_SELECTED'
                and any(e.start <= m.evidence.start and e.end >= m.evidence.end for e in evidence)), None)
            if selected:
                source.update(selected_concept_id=selected.concept_id,
                    selected_concept_label=selected.canonical_name)
            await self.rows.update_one({'_id': key}, {'$setOnInsert': {
                'term': term, 'suggested_entity_type': kind, 'status': 'PENDING', 'created_at': utc_now()},
                '$set': {'last_seen_at': utc_now()}, '$addToSet': {'sources': source}}, upsert=True)

    async def collect_cv(self, extraction, document=None, *, known_term_names=None):
        known = set(known_term_names or ())
        if known_term_names is None and self.taxonomy is not None and getattr(extraction, 'taxonomy_version', None):
            for concept in await self.taxonomy.snapshot(extraction.taxonomy_version):
                known.update(normalize_term(n) for n in [concept['canonical'], *concept.get('aliases', [])])
        for mention in extraction.mentions:
            if mention.entity_type not in ('TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY', 'ROLE', 'INDUSTRY', 'MAJOR', 'DEGREE', 'CERTIFICATION', 'LANGUAGE'):
                continue
            if mention.concept_id or mention.assertion in ('NEGATED', 'ASPIRATIONAL'):
                continue
            # Old extractors emitted action sentences as CAPABILITY mentions.
            # Reuse the sentence only as evidence; emit compact unknown objects.
            narrative = mention.entity_type == 'CAPABILITY' and mention.evidence.section in ('WORK_EXPERIENCE', 'PROJECTS')
            spans = [(0, len(mention.surface))] if atomic_term(mention.surface) and not narrative else compact_candidates(mention.surface)
            for a, b in spans:
                term = ' '.join(mention.surface[a:b].split())
                if normalize_term(term) in known:
                    continue
                await self._collect_cv_term(extraction, mention, a, b, term, document)

    async def _collect_cv_term(self, extraction, mention, a, b, term, document):
        kind = 'TECHNICAL_SKILL' if not atomic_term(mention.surface) else mention.entity_type.value
        key = sha256(f'{kind}:{normalize_term(term)}'.encode()).hexdigest()
        ev = mention.evidence
        context = source_sentence(document.canonical_text, ev.start+a, ev.start+b, term) if document is not None else ev.text
        source = {'source_type': 'CV', 'document_id': str(extraction.document_id),
            'candidate_id': str(getattr(extraction, 'candidate_id', '') or ''),
            'text': mention.surface[a:b], 'context': context, 'start': ev.start+a, 'end': ev.start+b,
            'section': ev.section, 'page': ev.page}
        await self.rows.update_one({'_id': key}, {'$setOnInsert': {
            'term': term, 'suggested_entity_type': kind, 'status': 'PENDING', 'created_at': utc_now()},
            '$set': {'last_seen_at': utc_now()}, '$addToSet': {'sources': source}}, upsert=True)


    async def listing(self, actor, offset=0, limit=50):
        require_admin(actor)
        rows = await self.rows.find({'status': {'$in': ['PENDING', 'NEEDS_FIX']}}).sort('_id', 1).skip(offset).limit(limit).to_list(length=limit)
        codes = {}
        documents = {}
        for row in rows:
            # Prioritize recruiter decisions over earlier versions of the same source.
            row['sources'] = sorted(row.get('sources', []), key=lambda s:
                (bool(s.get('selected_concept_id')), s.get('version_number', 0)), reverse=True)
            for source in row.get('sources', []):
                doc_id = source.get('document_id')
                if doc_id and ObjectId.is_valid(doc_id):
                    if doc_id not in documents:
                        documents[doc_id] = await self.database['documents'].find_one(
                            {'_id': ObjectId(doc_id)}, {'canonical_text': 1})
                    text = (documents[doc_id] or {}).get('canonical_text') or ''
                    start, end = source.get('start', 0), source.get('end', 0)
                    if text and 0 <= start < end <= len(text):
                        source['context'] = source_sentence(text, start, end, row['term'])
                identifier = source.get('job_id')
                if not identifier:
                    continue
                if identifier not in codes:
                    job = await self.database['jobs'].find_one({'_id': ObjectId(identifier)}) if ObjectId.is_valid(identifier) else None
                    codes[identifier] = (job or {}).get('job_code') or identifier
                source['job_code'] = codes[identifier]
            row['sources'] = unique_sources(row.get('sources', []))
        return [{'id': r['_id'], 'status': r['status'], 'term': r['term'], 'suggested_entity_type': None if r['suggested_entity_type'] == 'CAPABILITY' else r['suggested_entity_type'],
                 'detected_entity_type': r['suggested_entity_type'],
                 'occurrence_count': len(r.get('sources', [])),
                 'document_count': len({(s.get('source_type', 'JD'), s.get('job_id') if s.get('source_type', 'JD') == 'JD' else s.get('document_id') or s.get('candidate_id')) for s in r.get('sources', [])}),
                 'source_types': sorted({s.get('source_type', 'JD') for s in r.get('sources', [])}),
                 'sources': r.get('sources', [])[:5]} for r in rows]

    async def suggestions(self, actor, identifier, version, kind=None):
        require_admin(actor)
        row = await self.rows.find_one({'_id': identifier})
        require(row is not None, 'NOT_FOUND', 'Proposal not found.', 404)
        from types import SimpleNamespace
        from app.domain.entity import EntityType
        from app.services.semantic.suggestions import ConceptSuggestions
        import asyncio
        concepts = await self.taxonomy.snapshot(version)
        index = SimpleNamespace(version=version, by_id={c['concept_id']: c for c in concepts})
        mention = SimpleNamespace(surface=row['term'], entity_type=EntityType(kind or row.get('suggested_entity_type') or 'CAPABILITY'))
        context = next((s.get('context') or s.get('text') for s in row.get('sources', []) if s.get('text')), '')
        hits = await asyncio.to_thread(ConceptSuggestions(index, self.semantic).suggest,
            mention, context=context, untyped=not kind and not row.get('suggested_entity_type'))
        return [s.model_dump(mode='json') for s in hits]

    async def upgrade_pending(self):
        """Rebuild only pending vocabulary candidates; retain original audit rows."""
        from types import SimpleNamespace
        from app.domain.entity import EntityType
        state = await self.taxonomy.overview()
        default = state.get('default')
        known = set()
        if default:
            for c in await self.taxonomy.snapshot(default['version']):
                known.update(normalize_term(n) for n in [c['canonical'], *c.get('aliases', [])])
        rows = await self.rows.find({'status': {'$in': ['PENDING', 'NEEDS_FIX']}}).to_list(length=None)
        replaced = 0
        for row in rows:
            if atomic_term(row['term']):
                continue
            for source in row.get('sources', []):
                if source.get('source_type') != 'CV':
                    continue  # JD clauses are rebuilt by collect(version).
                text = source.get('text') or row['term']
                doc_id = source.get('document_id', '')
                record = await self.database['documents'].find_one({'_id': ObjectId(doc_id)}) if ObjectId.is_valid(doc_id) else None
                document = SimpleNamespace(canonical_text=record['canonical_text']) if record and record.get('canonical_text') else None
                start = source.get('start', 0)
                if document is not None and document.canonical_text[start:start+len(text)] != text:
                    continue  # Do not invent offsets for historical malformed evidence.
                mention = SimpleNamespace(surface=text, entity_type=EntityType(row.get('suggested_entity_type') or 'CAPABILITY'),
                    concept_id=None, assertion='STATED', evidence=SimpleNamespace(start=start,
                    end=start+len(text), text=text, section=source.get('section'), page=source.get('page')))
                extraction = SimpleNamespace(mentions=[mention], document_id=doc_id, candidate_id=source.get('candidate_id'))
                await self.collect_cv(extraction, document, known_term_names=known)
            await self.rows.update_one({'_id': row['_id'], 'status': row['status']}, {'$set': {
                'status': 'SUPERSEDED', 'superseded_reason': 'NON_ATOMIC_VOCABULARY_V2', 'superseded_at': utc_now()}})
            replaced += 1
        return {'superseded_narratives': replaced}

    async def review(self, actor, identifier, payload):
        require_admin(actor)
        row = await self.rows.find_one({'_id': identifier})
        require(row is not None, 'NOT_FOUND', 'Proposal not found.', 404)
        require(row['status'] in ('PENDING', 'NEEDS_FIX'), 'ALREADY_REVIEWED', 'Proposal was already reviewed.')
        claimed = await self.rows.update_one({'_id': identifier, 'status': row['status']}, {'$set': {'status': 'REVIEWING'}})
        require(claimed.modified_count == 1, 'ALREADY_REVIEWED', 'Another admin is reviewing this proposal.')
        try:
            if payload.action == 'REJECT':
                decision = {'status': 'REJECTED'}
            else:
                require(payload.action != 'MERGE' or payload.target_concept_id is not None,
                        'MERGE_TARGET_REQUIRED', 'Choose a concept to merge into.', 422)
                require(payload.version is not None, 'DRAFT_REQUIRED', 'Choose an editable taxonomy draft.', 422)
                await self.taxonomy.draft(payload.version)
                if payload.target_concept_id:
                    rows = await self.taxonomy.snapshot(payload.version)
                    target = next((c for c in rows if c['concept_id'] == payload.target_concept_id), None)
                    require(target is not None, 'NOT_FOUND', 'Target concept not found.', 404)
                    # Linking is an explicit admin equivalence decision; preserve spelling as an alias.
                    known = {normalize_term(x) for x in [target['canonical'], *target['aliases']]}
                    if normalize_term(row['term']) not in known:
                        target['aliases'] = [*target['aliases'], row['term']]
                    edges = target.get('relations', [])
                    for relation in payload.relations:
                        edge = relation.model_dump(mode='json')
                        require(edge['target_concept_id'] != target['concept_id'], 'INVALID_RELATION', 'A concept cannot relate to itself.', 422)
                        if edge not in edges:
                            edges.append(edge)
                    target['relations'] = edges
                    await self.taxonomy.put_concept(payload.version, target, same_meaning=True)
                    concept_id = target['concept_id']
                else:
                    require(payload.concept is not None, 'CONCEPT_REQUIRED', 'Review the name and entity type.', 422)
                    concept_id = 'proposal_' + identifier
                    concept = payload.concept.model_dump(exclude={'same_meaning', 'review_status'})
                    concept.update(concept_id=concept_id, review={'status': 'ACCEPT'},
                        provenance={'source': 'taxonomy_proposal', 'proposal_id': identifier, 'reviewed_by': str(actor.id)})
                    existing = next((c for c in await self.taxonomy.snapshot(payload.version) if c['concept_id'] == concept_id), None)
                    await self.taxonomy.put_concept(payload.version, concept, create=existing is None, same_meaning=True)
                decision = {'status': 'STAGED', 'taxonomy_version': payload.version, 'concept_id': concept_id}
            result = await self.rows.update_one({'_id': identifier, 'status': 'REVIEWING'}, {'$set': {
                **decision, 'reviewed_by': str(actor.id), 'reviewed_at': utc_now()}})
            require(result.modified_count == 1, 'ALREADY_REVIEWED', 'Proposal was already reviewed.')
            return decision
        except PipelineError as exc:
            raise WorkflowError('INVALID_TAXONOMY', str(exc), 422) from exc
        finally:
            await self.rows.update_one({'_id': identifier, 'status': 'REVIEWING'}, {'$set': {'status': row['status']}})

