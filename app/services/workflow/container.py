"""Explicit production wiring. Construction itself does not connect or seed."""
from types import SimpleNamespace

from app.repositories.workflow_repository import WorkflowRepository
from app.repositories.matching_repository import MatchingResultRepository
from app.repositories.job_repository import JobRepository
from app.repositories.user_repository import UserRepository
from app.repositories.company_repository import CompanyRepository
from app.services.auth.service import AuthService
from app.services.jobs.job_version_service import JobWorkflowService
from app.services.applications.public_jobs import PublicJobService
from app.services.applications.apply import PublicApplyService
from app.services.applications.queries import ApplicationQueries
from app.services.processing.engine_pipeline import EnginePipeline
from app.services.processing.application_processor import ApplicationProcessor
from app.services.processing.scoring_workflow import ScoringWorkflow
from .runtime import RuntimeFactory
from .storage import LocalDocumentStorage
from .admin import AdminService
from .company_registration import CompanyRegistrationService
from .members import CompanyMembers
from .taxonomy_admin import TaxonomyAdminService
from .taxonomy_proposals import TaxonomyProposalService
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository


def create_services(database, settings):
    repo, matching = WorkflowRepository(), MatchingResultRepository()
    from app.services.semantic import runtime_provider
    semantic = runtime_provider(model_name=settings.semantic_model_name,
        min_similarity=settings.semantic_min_similarity, cache_dir=settings.semantic_cache_dir,
        offline=settings.semantic_offline,
        match_min_similarity=getattr(settings, 'semantic_match_min_similarity', .65),
        isolated=getattr(settings,'semantic_process_isolation',True),
        timeout_seconds=getattr(settings,'semantic_timeout_seconds',120),
        max_rss_mb=getattr(settings,'processing_task_max_rss_mb',1536)) if getattr(settings, 'semantic_enabled', False) else None
    runtime = RuntimeFactory(database, language_version=settings.language_conversion_version, semantic=semantic,
        ocr_enabled=getattr(settings,'ocr_enabled',True), automatic_jd=getattr(settings,'automatic_jd',False),
        ocr_tessdata_dir=getattr(settings,'ocr_tessdata_dir',None),
        parser_timeout_seconds=getattr(settings,'parser_timeout_seconds',60),
        parser_processes=getattr(settings,'processing_workers',4))
    storage = LocalDocumentStorage(settings.upload_dir, legacy_root=getattr(settings, 'legacy_upload_root', None))
    pipeline = EnginePipeline(runtime)
    from app.services.processing.normalization import NormalizationSnapshots
    normalizations = NormalizationSnapshots(database, runtime)
    scoring = ScoringWorkflow(repo, matching, pipeline, runtime.ranker, normalizations)
    taxonomy = TaxonomyLifecycleRepository(database)
    proposals = TaxonomyProposalService(database, taxonomy, semantic)
    public = PublicJobService(repo, JobRepository())
    jobs = JobWorkflowService(repo, runtime, storage, proposals)
    processor = ApplicationProcessor(repo, matching, runtime, pipeline, scoring, storage, proposals, normalizations)
    from app.services.processing.recovery import ProcessingRecovery
    return SimpleNamespace(
        members=CompanyMembers(repo),
        company_registration=CompanyRegistrationService(repo),
        auth=AuthService(UserRepository(), CompanyRepository(), secret=settings.jwt_secret.get_secret_value(),
            token_minutes=settings.jwt_expire_minutes),
        jobs=jobs, public_jobs=public,
        apply=PublicApplyService(repo, public, storage), queries=ApplicationQueries(repo, matching, storage, normalizations, runtime),
        scoring=scoring, admin=AdminService(repo), taxonomy_admin=TaxonomyAdminService(taxonomy), taxonomy_proposals=proposals,
        processor=processor, recovery=ProcessingRecovery(repo, processor, jobs))
