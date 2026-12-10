import asyncio
import logging
from dataclasses import replace
from app.domain.document import DocumentBlock
from app.services.workflow.identifiers import readable_code

from app.core.exceptions import WorkflowError, require
from app.models.base import utc_now
from app.models.job import Job, JobVersion
from app.models.document import StoredDocument
from app.models.scoring_config import ScoringConfig
from app.models.company import Company
from app.services.jd_extractor.structure import EXTRACTOR_VERSION
from app.services.document_parser.exceptions import DocumentParserError
from app.services.workflow.access import authorize_job, authorize_company, require_recruiter
from app.services.workflow.coordination import job_guard
from .review_validation import validate_interpretation, validate_positive_scoring_scope, validate_count_taxonomy_scope
from app.services.workflow.error_logging import log_background_failure


def compatible_overrides(version, config):
    ids = {clause.id for clause in version.requirement_clauses}
    return {key: value for key, value in config.importance_overrides.items() if key in ids}


def with_job_title(parsed, title):
    """Append explicit job metadata without shifting any original source spans."""
    if not title:
        return parsed
    text = '\nThông tin\nVị trí: ' + ' '.join(title.split())
    start = len(parsed.document.canonical_text)
    document = parsed.document.model_copy(update={
        'canonical_text': parsed.document.canonical_text + text,
        'blocks': [*parsed.document.blocks, DocumentBlock(id='job_title_metadata',
            text=text, start=start, end=start+len(text), section='job_title')]})
    return replace(parsed, document=document)


class JobWorkflowService:
    def __init__(self, repository, runtime, storage, proposals=None):
        self.repo, self.runtime, self.storage = repository, runtime, storage
        self.proposals = proposals

    async def preview(self, actor, taxonomy_version=None, *, raw_text=None, content=None, filename=None, title=None, input_context="AUTO"):
        """Parse/extract in memory only. No Job, version, document or file is saved."""
        from hashlib import sha256
        require_recruiter(actor)
        require((raw_text is not None) != (content is not None), 'INVALID_SOURCE', 'Choose TEXT or FILE.', 422)
        taxonomy_version = taxonomy_version or await self.runtime.default_taxonomy_version()
        extractor = await self.runtime.jd_extractor(taxonomy_version)
        # Review must retain source criteria, including unresolved concepts.
        # The automatic scoring projection is not a recruiter interpretation.
        extractor.automatic = False
        try:
            if raw_text is not None:
                parsed = await asyncio.to_thread(self.runtime.parser.parse_text, raw_text)
            else:
                parsed = await asyncio.to_thread(self.runtime.parser.parse_file, content,
                    document_type='JD', original_filename=filename)
        except DocumentParserError as exc:
            raise WorkflowError(exc.code, 'JD source could not be read. Check the source document.', 422) from exc
        parsed = with_job_title(parsed, title)
        preview_id = sha256(parsed.document.canonical_text.encode('utf-8')).hexdigest()[:24]
        extracted = await asyncio.to_thread(extractor.extract, parsed.document, document_id=preview_id, **({"input_context": input_context} if input_context != "AUTO" else {}))
        return extracted.model_dump(mode='json')

    async def job(self, actor, identifier):
        return authorize_job(actor, await self.repo.get(Job, identifier))

    async def search_concepts(self, actor, taxonomy_version, query='', category='technical', entity_type=None):
        require_recruiter(actor)
        from app.services.taxonomy_normalization import normalize_taxonomy_text
        taxonomy = await self.runtime.taxonomy(taxonomy_version)
        kinds = {'technical': {'TECHNICAL_SKILL', 'CAPABILITY'}, 'soft_skill': {'SOFT_SKILL'},
            'experience': {'ROLE', 'INDUSTRY'}, 'education': {'DEGREE', 'MAJOR'},
            'certification': {'CERTIFICATION'}, 'language': {'LANGUAGE'}}
        require(category in kinds, 'INVALID_CATEGORY', 'Unknown scoring category.', 422)
        if entity_type is not None:
            require(entity_type in kinds[category], 'INVALID_ENTITY_TYPE', 'Entity type does not belong to scoring category.', 422)
        selected_kinds = {entity_type} if entity_type else kinds[category]
        key = normalize_taxonomy_text(query)
        rows = [c for c in taxonomy.by_id.values() if c['entity_type'] in selected_kinds
                and any(key in normalize_taxonomy_text(t) for t in [c['canonical'], *c['aliases']])]
        return [{k: c[k] for k in ('concept_id', 'canonical', 'entity_type')} for c in sorted(rows, key=lambda c: c['canonical'])[:50]]

    async def create(self, actor, request):
        require_recruiter(actor)
        company = actor.company_id
        require(request.company_id is None or str(request.company_id) == str(company),
            'FORBIDDEN', 'Recruiter cannot create jobs for another company.', 403)
        authorize_company(actor, company)
        record = await self.repo.get(Company, company)
        require(record is not None and record.deleted_at is None, 'COMPANY_NOT_FOUND', 'Company not found.', 404)
        code = readable_code('VT', request.title)
        job = await self.repo.insert(Job(company_id=company, title=request.title,
            job_code=code, public_slug=code.lower(), created_by=actor.id))
        await self.repo.insert(ScoringConfig(job_id=job.id, version=1, created_by=actor.id, is_active=True))
        return job

    async def listing(self, actor, *, offset=0, limit=50):
        require_recruiter(actor)
        from app.repositories.base import object_id
        return await self.repo.find(Job, {'deleted_at': None, 'company_id': object_id(actor.company_id)},
            offset=offset, limit=limit)

    async def close(self, actor, identifier):
        job = await self.job(actor, identifier)
        async with job_guard(self.repo, job.id) as locked:
            require(locked.status == 'OPEN', 'INVALID_STATE', 'Only an open job can be closed.')
            return await self.repo.transition(locked, {'status': 'OPEN', 'deleted_at': None}, {'status': 'CLOSED'})

    async def delete(self, actor, identifier):
        job = await self.repo.get(Job, identifier)
        require(job is not None and job.deleted_at is None, 'NOT_FOUND', 'Job not found.', 404)
        authorize_job(actor, job)
        async with job_guard(self.repo, job.id) as locked:
            return await self.repo.transition(locked, {'deleted_at': None}, {'deleted_at': utc_now(), 'deleted_by': actor.id})

    async def version(self, actor, job_id, number):
        job = await self.job(actor, job_id)
        version = await self.repo.version(job.id, number)
        require(version is not None and version.deleted_at is None, 'NOT_FOUND', 'Job version not found.', 404)
        return job, version

    async def versions(self, actor, job_id, *, offset=0, limit=50):
        """Read-only navigation; active selection still uses Job.active_version_id."""
        job = await self.job(actor, job_id)
        rows = await self.repo.find(JobVersion, {'job_id': job.id, 'deleted_at': None}, offset=offset, limit=limit)
        return [{key: row.model_dump(mode='json')[key] for key in
            ('id', 'version_number', 'status', 'taxonomy_version', 'created_at')} for row in rows]

    async def delete_version(self, actor, job_id, number):
        job, version = await self.version(actor, job_id, number)
        def deletable(job, version):
            require(job.active_version_id != version.id and version.status != 'PUBLISHED',
                'ACTIVE_VERSION_DELETE_FORBIDDEN', 'Không thể xóa phiên bản JD đang dùng.')
            require(version.status != 'EXTRACTING', 'VERSION_PROCESSING',
                'Phiên bản đang được phân tích. Hãy thử lại sau khi hoàn tất.')
        deletable(job, version)
        async with job_guard(self.repo, job.id) as locked:
            current = await self.repo.get(JobVersion, version.id)
            require(current is not None and current.deleted_at is None, 'NOT_FOUND', 'Job version not found.', 404)
            deletable(locked, current)
            return await self.repo.transition(current, {'status': current.status, 'deleted_at': None},
                {'deleted_at': utc_now()})

    async def create_version(self, actor, job_id, taxonomy_version=None, *, raw_text=None, content=None, filename=None, input_context="AUTO"):
        require(input_context in ("AUTO", "REQUIREMENTS"), "INVALID_INPUT_CONTEXT", "Choose AUTO or REQUIREMENTS context.", 422)
        job = await self.job(actor, job_id)
        require((raw_text is not None) != (content is not None), 'INVALID_SOURCE', 'Choose TEXT or FILE.', 422)
        if taxonomy_version is None:
            taxonomy_version = await self.runtime.default_taxonomy_version()
        await self.runtime.taxonomy(taxonomy_version)
        source_id = None
        if content is not None:
            path, digest = await asyncio.to_thread(self.storage.save, content)
            document = await self.repo.insert(StoredDocument(document_type='JD', original_filename=filename,
                storage_path=path, file_hash=digest))
            source_id = document.id
        number = await self.repo.next_version(JobVersion, 'job_id', job.id)
        return await self.repo.insert(JobVersion(job_id=job.id, version_number=number,
            source_type='TEXT' if raw_text is not None else 'FILE', source_document_id=source_id,
            raw_jd_text=raw_text, input_context=input_context, taxonomy_version=taxonomy_version, extractor_version=EXTRACTOR_VERSION))

    async def save_preview(self, actor, job_id, taxonomy_version, interpretation, *, raw_text=None, content=None, filename=None, title=None, input_context="AUTO"):
        """Persist the edited preview once, validating all evidence before writes."""
        from hashlib import sha256
        from app.schemas.workflow import InterpretationPatch
        require(input_context in ("AUTO", "REQUIREMENTS"), "INVALID_INPUT_CONTEXT", "Choose AUTO or REQUIREMENTS context.", 422)
        job = await self.job(actor, job_id)
        require((raw_text is not None) != (content is not None), 'INVALID_SOURCE', 'Choose TEXT or FILE.', 422)
        taxonomy_version = taxonomy_version or await self.runtime.default_taxonomy_version()
        await self.runtime.taxonomy(taxonomy_version)
        if raw_text is not None:
            parsed = await asyncio.to_thread(self.runtime.parser.parse_text, raw_text)
        else:
            parsed = await asyncio.to_thread(self.runtime.parser.parse_file, content, document_type='JD', original_filename=filename)
        parsed = with_job_title(parsed, title)
        preview_id = sha256(parsed.document.canonical_text.encode('utf-8')).hexdigest()[:24]
        require(title is None or title == job.title, 'JOB_TITLE_CONFLICT', 'Job title differs from preview.', 422)
        validate_interpretation(interpretation, preview_id, parsed.document.canonical_text)
        path = None
        if content is not None:
            path, _ = await asyncio.to_thread(self.storage.save, content)
        document = await self.repo.insert(StoredDocument(**parsed.stored_document_fields(storage_path=path)))
        def rebind(value):
            if isinstance(value, dict):
                return {key: rebind(item) for key, item in value.items()}
            if isinstance(value, list):
                return [rebind(item) for item in value]
            return str(document.id) if value == preview_id else value
        edited = InterpretationPatch.model_validate(rebind(interpretation.model_dump(mode='json')))
        validate_interpretation(edited, document.id, parsed.document.canonical_text)
        from .custom_review import stamp_custom, partition_review, resolve_selections
        if any(a.selected_concept_id for a in edited.requirement_atoms):
            await resolve_selections(edited, await self.runtime.taxonomy(taxonomy_version))
        partition_review(edited)
        stamp_custom(edited, actor)
        version = await self.repo.insert(JobVersion(job_id=job.id,
            version_number=await self.repo.next_version(JobVersion, 'job_id', job.id),
            source_type='TEXT' if raw_text is not None else 'FILE', source_document_id=document.id,
            raw_jd_text=raw_text, input_context=input_context, taxonomy_version=taxonomy_version, extractor_version=EXTRACTOR_VERSION,
            status='NEEDS_REVIEW', **edited.model_dump()))
        if self.proposals:
            await self.proposals.collect(version)
        return version

    async def extract(self, version_id):
        version = await self.repo.get(JobVersion, version_id)
        require(version is not None, 'NOT_FOUND', 'Job version not found.', 404)
        if version.deleted_at is not None or version.status != 'DRAFT':
            return  # duplicate dispatch does not re-extract completed history
        version = await self.repo.transition(version, {'status': 'DRAFT', 'deleted_at': None}, {'status': 'EXTRACTING'})
        try:
            if version.source_type == 'TEXT':
                parsed = await asyncio.to_thread(self.runtime.parser.parse_text, version.raw_jd_text)
                job = await self.repo.get(Job, version.job_id)
                parsed = with_job_title(parsed, job.title)
                if version.source_document_id:
                    document = await self.repo.get(StoredDocument, version.source_document_id)
                    require(document is not None and document.canonical_text == parsed.document.canonical_text,
                        'DOCUMENT_HASH_CONFLICT', 'Text JD source changed during recovery.')
                else:
                    document = await self.repo.insert(StoredDocument(**parsed.stored_document_fields()))
                    version = await self.repo.transition(version, {'status': 'EXTRACTING', 'source_document_id': None},
                        {'source_document_id': document.id})
            else:
                document = await self.repo.get(StoredDocument, version.source_document_id)
                require(document is not None and document.document_type == 'JD', 'DOCUMENT_NOT_FOUND', 'JD source is unavailable.')
                content = await asyncio.to_thread(self.storage.read, document.storage_path)
                parsed = await asyncio.to_thread(self.runtime.parser.parse_file, content,
                    document_type='JD', original_filename=document.original_filename)
                require(parsed.file_hash == document.file_hash, 'DOCUMENT_HASH_CONFLICT', 'JD source bytes changed.')
                job = await self.repo.get(Job, version.job_id)
                parsed = with_job_title(parsed, job.title)
                fields = parsed.stored_document_fields(storage_path=document.storage_path)
                document = await self.repo.save_parsed(document, fields)
            extractor = await self.runtime.jd_extractor(version.taxonomy_version)
            extractor.automatic = False
            extracted = await asyncio.to_thread(extractor.extract, parsed.document, document_id=str(document.id), **({"input_context": version.input_context} if version.input_context != "AUTO" else {}))
            require(extracted.taxonomy_version == version.taxonomy_version and extracted.extractor_version == version.extractor_version,
                'EXTRACTOR_VERSION_CONFLICT', 'Pinned JD extractor version is unavailable.')
            values = {key: getattr(extracted, key) for key in ('mentions', 'requirement_atoms', 'requirement_clauses', 'requirement_tree', 'review_items')}
            values.update(status='NEEDS_REVIEW', source_document_id=document.id)
            if self.proposals:
                await self.proposals.collect(version.model_copy(update=values))
            await self.repo.transition(version, {'status': 'EXTRACTING'}, values)
        except Exception as exc:
            log_background_failure(logging.getLogger(__name__), exc, stage='EXTRACT_JD',
                job_id=version.job_id, version_id=version.id, document_id=version.source_document_id)
            await self.repo.transition(version, {'status': 'EXTRACTING'}, {'status': 'EXTRACTION_FAILED'})

    async def patch(self, actor, job_id, number, payload, *, expected_revision):
        _, version = await self.version(actor, job_id, number)
        require(version.status == 'NEEDS_REVIEW', 'IMMUTABLE_VERSION', 'Edit a reviewable new version; published content is immutable.')
        require(version.content_revision == expected_revision, 'STATE_CONFLICT', 'JD changed; reload and review again.')
        document = await self.repo.get(StoredDocument, version.source_document_id)
        require(document is not None and document.canonical_text is not None, 'DOCUMENT_NOT_FOUND', 'Canonical JD is unavailable.')
        validate_interpretation(payload, document.id, document.canonical_text)
        from .custom_review import stamp_custom, partition_review, resolve_selections
        if any(a.selected_concept_id for a in payload.requirement_atoms):
            await resolve_selections(payload, await self.runtime.taxonomy(version.taxonomy_version))
        partition_review(payload)
        stamp_custom(payload, actor, version)
        revision_guard = {'$or': [{'content_revision': 0}, {'content_revision': {'$exists': False}}]} if expected_revision == 0 else {'content_revision': expected_revision}
        updated = await self.repo.transition(version, {'status': 'NEEDS_REVIEW', 'deleted_at': None, **revision_guard},
            payload.model_dump() | {'content_revision': expected_revision + 1})
        if self.proposals:
            await self.proposals.collect(updated)
        return updated

    async def confirm(self, actor, job_id, number, *, expected_revision):
        _, version = await self.version(actor, job_id, number)
        require(version.status == 'NEEDS_REVIEW', 'INVALID_STATE', 'Only a reviewed interpretation can be confirmed.')
        require(version.content_revision == expected_revision, 'STATE_CONFLICT', 'JD changed; reload and review again.')
        document = await self.repo.get(StoredDocument, version.source_document_id)
        require(document is not None and document.canonical_text is not None, 'DOCUMENT_NOT_FOUND', 'Canonical JD is unavailable.')
        validate_interpretation(version, document.id, document.canonical_text, ready=True)
        validate_count_taxonomy_scope(version, await self.runtime.taxonomy(version.taxonomy_version))
        active = await self.repo.active_scoring(version.job_id)
        validate_positive_scoring_scope(version, active, compatible_overrides(version, active))
        reviews = [item.model_copy(update={'resolved': True})
            if item.message.startswith('RECRUITER_CONFIRMATION_REQUIRED') else item for item in version.review_items]
        revision_guard = {'$or': [{'content_revision': 0}, {'content_revision': {'$exists': False}}]} if expected_revision == 0 else {'content_revision': expected_revision}
        return await self.repo.transition(version, {'status': 'NEEDS_REVIEW', 'deleted_at': None, **revision_guard},
            {'status': 'CONFIRMED', 'confirmed_by': actor.id, 'confirmed_at': utc_now(), 'review_items': reviews})

    async def publish(self, actor, job_id, number):
        job, version = await self.version(actor, job_id, number)
        require(version.status == 'CONFIRMED' and version.confirmed_by is not None and version.confirmed_at is not None,
            'CONFIRMATION_REQUIRED', 'Recruiter confirmation is required before publish.')
        document = await self.repo.get(StoredDocument, version.source_document_id)
        require(document is not None and document.canonical_text is not None, 'DOCUMENT_NOT_FOUND', 'Canonical JD is unavailable.')
        validate_interpretation(version, document.id, document.canonical_text, ready=True)
        validate_count_taxonomy_scope(version, await self.runtime.taxonomy(version.taxonomy_version))
        active = await self.repo.active_scoring(version.job_id)
        validate_positive_scoring_scope(version, active, compatible_overrides(version, active))
        await self.runtime.taxonomy(version.taxonomy_version)
        async with job_guard(self.repo, job.id) as locked:
            require(locked.pending_publication_id is None, 'PUBLICATION_RECOVERY_REQUIRED',
                'Recover the exact pending publication before publishing another version.')
            active = await self.repo.active_scoring(job.id)
            overrides = compatible_overrides(version, active)
            validate_positive_scoring_scope(version, active, overrides)
            locked = await self.repo.transition(locked, {'workflow_token': locked.workflow_token}, {'ranking_ready': False})
            if overrides != active.importance_overrides:
                from app.services.processing.engine_pipeline import domain_config
                proposed = await self.repo.insert(ScoringConfig(**domain_config(active).model_dump(),
                    job_id=job.id, version=await self.repo.next_scoring_version(job.id),
                    created_by=actor.id, importance_overrides=overrides, is_active=False))
                from app.services.processing.config_activation import activate_config
                await activate_config(self.repo, locked, active, proposed, publication_id=version.id)
            published = await self.repo.publish(locked, version)
            await self.repo.transition(locked, {'workflow_token': locked.workflow_token}, {'pending_publication_id': None})
            return published

    async def taxonomy_upgrade(self, actor, job_id, taxonomy_version=None):
        job = await self.job(actor, job_id)
        old = await self.repo.get(JobVersion, job.active_version_id) if job.active_version_id else None
        require(old is not None and old.status == 'PUBLISHED', 'NO_PUBLISHED_VERSION', 'Publish a JD first.')
        if taxonomy_version is None:
            taxonomy_version = await self.runtime.default_taxonomy_version()
        await self.runtime.taxonomy(taxonomy_version)
        # Compatibility entry point: no content version is created by taxonomy changes.
        return {'job_version_id': str(old.id), 'version_number': old.version_number,
                'taxonomy_version': taxonomy_version, 'status': 'RECOMPUTE_REQUIRED'}
