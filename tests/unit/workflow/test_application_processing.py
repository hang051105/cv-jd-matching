"""Offline workflow regressions: real DTOs and scoring/ranking, fake persistence."""
import asyncio
from datetime import date
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace

import pytest
from beanie import PydanticObjectId

from app.core.exceptions import WorkflowError, require
from app.domain.candidate import CVExtractionResult
from app.domain.document import ParsedDocument, DocumentType
from app.domain.entity import EntityMention
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import Candidate, CVExtraction
from app.models.document import StoredDocument
from app.models.job import Job, JobVersion
from app.models.matching_result import MatchingResult
from app.models.scoring_config import ScoringConfig
from app.schemas.workflow import ApplyProfile
from app.services.applications.apply import PublicApplyService
from app.services.document_parser.types import ParseResult
from app.services.explanation.models import ExplanationResult
from app.services.matching.models import MatchingDraft
from app.services.scoring.models import ScoringDraft, RequirementScoreDraft
from app.services.ranking import RankingService
from app.services.processing.application_processor import ApplicationProcessor
from app.services.processing.engine_pipeline import domain_config
from app.services.processing.scoring_workflow import ScoringWorkflow
from app.services.processing.snapshots import exact_matching, exact_scoring
from app.services.workflow.access import Actor
from app.services.workflow.coordination import job_guard
from app.services.workflow.storage import LocalDocumentStorage
from .fakes import MemoryRepository

pytestmark = pytest.mark.usefixtures('offline_documents')
PDF = b'%PDF-1.4 synthetic parser input'


class Matches:
    def __init__(self, repo):
        self.repo = repo

    async def get_active_matching_result(self, sub, version):
        rows = await self.repo.find(MatchingResult, {'submission_id': sub, 'job_version_id': version, 'is_active': True})
        require(len(rows) <= 1, 'CORRUPTION', 'Multiple active results.')
        return rows[0] if rows else None

    async def activate_new_matching_result(self, result, expected_active_id):
        old = await self.get_active_matching_result(result.submission_id, result.job_version_id)
        assert (old.id if old else None) == expected_active_id
        if old:
            await self.repo.transition(old, {'is_active': True}, {'is_active': False})
        return await self.repo.insert(result)

    async def get_active_matching_results_for_job(self, job_id, company_id):
        job = await self.repo.get(Job, job_id)
        rows = []
        for app, sub in await self.repo.current_submissions(job_id):
            result = await self.get_active_matching_result(sub.id, job.active_version_id)
            if result:
                rows.append(result)
        return rows


class Pipeline:
    def __init__(self):
        self.runtime = SimpleNamespace(language_version='lang-1')
        self.matches, self.scores, self.explanations = 0, [], 0
        self.hook = None
        self.fail = False

    async def match(self, version, cv, config, reference_date):
        self.matches += 1
        if self.fail:
            raise RuntimeError('sensitive parser/CV detail')
        if self.hook:
            await self.hook()
        return MatchingDraft(requirement_matches=[], requirement_clauses=[], requirement_tree=None, audit={},
            taxonomy_version=version.taxonomy_version, jd_extractor_version=version.extractor_version,
            cv_extractor_version=cv.extractor_version, reference_date=reference_date, language_conversion_version='lang-1')

    async def score(self, match, version, config, *, importance_overrides=None):
        self.scores.append(config.version)
        return ScoringDraft(requirement_scores=[RequirementScoreDraft(
            requirement_id='fixture-technical', path='root', category='technical',
            requiredness='REQUIRED', importance_weight=Decimal(1),
            score=Decimal('0.711234567890123456789'))], category_scores=[],
            final_score=Decimal('71.1234567890123456789'), required_score=None,
            active_scoring_config_version=str(config.version), scoring_config=domain_config(config),
            taxonomy_version=match.taxonomy_version, matcher_version=match.matcher_version,
            jd_extractor_version=match.jd_extractor_version, cv_extractor_version=match.cv_extractor_version,
            language_conversion_version=match.language_conversion_version, importance_overrides=importance_overrides or {})

    async def explain(self, *args):
        self.explanations += 1
        return ExplanationResult(requirement_explanations=[], evidence=[], versions={}, diagnostics=['POLICY_UNRESOLVED'])


async def setup(tmp_path):
    repo, pipeline = MemoryRepository(), Pipeline()
    actor = Actor(str(PydanticObjectId()), 'RECRUITER', str(PydanticObjectId()))
    job = await repo.insert(Job(company_id=actor.company_id, created_by=actor.id, title='Job', public_slug='job'))
    doc = await repo.insert(StoredDocument(document_type='JD', raw_text='JD', canonical_text='JD', parsing_method='TEXT', parser_version='p1'))
    version = await repo.insert(JobVersion(job_id=job.id, version_number=1, source_type='TEXT', raw_jd_text='JD',
        source_document_id=doc.id, taxonomy_version='t1', extractor_version='jd1', status='PUBLISHED',
        mentions=[EntityMention(id='target', entity_type='TECHNICAL_SKILL', surface='JD',
            normalization_method='EXACT', concept_id='fixture-skill',
            evidence={'document_id': str(doc.id), 'text': 'JD', 'start': 0, 'end': 2})],
        requirement_atoms=[RequirementAtom(id='fixture', category='technical', mention_ids=['target'], evidence=[{'document_id': str(doc.id), 'text': 'JD', 'start': 0, 'end': 2}])],
        requirement_clauses=[RequirementClause(id='fixture', requiredness='REQUIRED',
            expression=RequirementExpression(type='ATOM', atom_id='fixture'), evidence=[{'document_id': str(doc.id), 'text': 'JD', 'start': 0, 'end': 2}])]))
    job = await repo.transition(job, {}, {'active_version_id': version.id})
    await repo.insert(ScoringConfig(job_id=job.id, version=1, created_by=actor.id, is_active=True))
    class Public:
        async def resolve(self, slug):
            return await repo.get(Job, job.id), await repo.get(JobVersion, version.id)
    storage = LocalDocumentStorage(tmp_path)
    extraction_calls = []
    def extract(doc, document_id):
        extraction_calls.append(document_id)
        from app.services.cv_extractor.structure import EXTRACTOR_VERSION
        return CVExtractionResult(document_id=document_id, taxonomy_version='t1', extractor_version=EXTRACTOR_VERSION,
            profile={'full_name': 'Extracted must not overwrite form'}, warnings=['LOW_CONFIDENCE'])
    async def extractor(version):
        return SimpleNamespace(extract=extract)
    runtime = SimpleNamespace(language_version='lang-1', cv_extractor=extractor, parser=SimpleNamespace(parse_file=lambda data, **kwargs:
        ParseResult(ParsedDocument(raw_text='CV', canonical_text='CV', parsing_method='PDF_TEXT'),
            DocumentType.CV, file_hash=sha256(data).hexdigest(), original_filename=kwargs['original_filename'])))
    matching = Matches(repo)
    scoring = ScoringWorkflow(repo, matching, pipeline, RankingService())
    processor = ApplicationProcessor(repo, matching, runtime, pipeline, scoring, storage)
    apply = PublicApplyService(repo, Public(), storage)
    return SimpleNamespace(repo=repo, actor=actor, job=job, version=version, pipeline=pipeline, matching=matching,
        scoring=scoring, processor=processor, apply=apply, extraction_calls=extraction_calls)


async def submit(env, name='Form Name', email=' Person@Example.COM '):
    if not hasattr(env, 'update_codes'):
        env.update_codes = {}
    key = email.strip().lower()
    credentials = {}
    sub = await env.apply.submit('job', ApplyProfile(full_name=name, email=email, phone='123', address='Address'),
        PDF, 'cv.pdf', update_token=env.update_codes.get(key), credentials=credentials)
    env.update_codes[key] = credentials['update_token']
    return sub


def test_resubmit_current_and_profile_snapshot_success_then_failure(tmp_path):
    async def run():
        e = await setup(tmp_path)
        v1 = await submit(e)
        app = await e.repo.get(Application, v1.application_id)
        assert app.current_submission_id is None
        await e.processor.process(v1.id)
        assert (await e.repo.get(ApplicationSubmission, v1.id)).processing_status == 'PROCESSED'
        assert (await e.repo.get(Application, app.id)).current_submission_id == v1.id
        v2 = await submit(e, 'New Contact')
        assert v2.version_number == 2 and v2.application_id == v1.application_id
        assert (await e.repo.get(Application, app.id)).current_submission_id == v1.id
        async def while_processing():
            assert (await e.repo.get(Application, app.id)).current_submission_id == v1.id
            assert (await e.repo.get(ApplicationSubmission, v2.id)).processing_status == 'PROCESSING'
        e.pipeline.hook = while_processing
        await e.processor.process(v2.id)
        assert (await e.repo.get(Application, app.id)).current_submission_id == v2.id
        result = await e.matching.get_active_matching_result(v2.id, e.version.id)
        assert result.rank == 1 and result.explanation_snapshot['diagnostics'] == ['POLICY_UNRESOLVED']
        v3 = await submit(e, 'Latest Contact')
        e.pipeline.fail = True
        await e.processor.process(v3.id)
        failed = await e.repo.get(ApplicationSubmission, v3.id)
        assert failed.processing_status == 'FAILED' and failed.processing_error.stage == 'MATCHING'
        assert 'sensitive' not in failed.processing_error.message
        assert (await e.repo.get(Application, app.id)).current_submission_id == v2.id
        assert (await e.repo.get(Candidate, app.candidate_id)).full_name == 'Form Name'
        assert (await e.repo.get(ApplicationSubmission, v1.id)).submitted_profile.full_name == 'Form Name'
        assert (await e.repo.get(ApplicationSubmission, v2.id)).submitted_profile.full_name == 'New Contact'
        assert (await e.matching.get_active_matching_result(v2.id, e.version.id)).rank == 1
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
        assert (await e.repo.get(Job, e.job.id)).workflow_token is None
    asyncio.run(run())


def test_processing_config_pin_reconcile_without_rematch_and_exact_history(tmp_path):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        async def change_config():
            pinned = await e.repo.get(ApplicationSubmission, sub.id)
            assert pinned.processing_config_version == 1
            await e.scoring.update(e.actor, e.job.id, config=domain_config(await e.repo.active_scoring(e.job.id)))
        e.pipeline.hook = change_config
        await e.processor.process(sub.id)
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        assert e.pipeline.matches == 1 and e.pipeline.scores == [1, 2]
        assert len(e.extraction_calls) == 1
        assert result.active_scoring_config_version == 2 and result.rank == 1
        assert exact_scoring(result).final_score == Decimal('71.1234567890123456789')
        assert Decimal(result.scoring_history[0].scoring_snapshot['final_score']) == Decimal('71.1234567890123456789')
        assert result.scoring_history[0].scorer_version
        assert result.scoring_history[0].scoring_config_version == 1
        assert (await e.repo.get(ApplicationSubmission, sub.id)).processing_config_snapshot['version'] == 1
        previous = result.matching_snapshot
        await e.scoring.update(e.actor, e.job.id, config=domain_config(await e.repo.active_scoring(e.job.id)))
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        assert result.matching_snapshot == previous and len(result.scoring_history) == 2
        assert e.pipeline.matches == 1 and len(e.extraction_calls) == 1 and result.rank == 1
    asyncio.run(run())


def test_duplicate_dispatch_no_new_history_and_legacy_rescore_fails(tmp_path):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.processor.process(sub.id)
        await e.processor.process(sub.id)
        await e.processor.rematch_job(e.job.id, e.version.id)
        assert e.pipeline.matches == 1 and len(e.extraction_calls) == 1
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        assert not result.scoring_history
        await e.repo.transition(result, {}, {'matching_snapshot': None})
        with pytest.raises(WorkflowError, match='Legacy'):
            await e.scoring.update(e.actor, e.job.id, config=domain_config(await e.repo.active_scoring(e.job.id)))
        assert (await e.repo.active_scoring(e.job.id)).version == 1
        assert e.pipeline.matches == 1
        assert (await e.repo.get(Job, e.job.id)).workflow_token is None
    asyncio.run(run())


def test_authorized_reapply_restores_application_but_not_global_candidate(tmp_path):
    async def run():
        from app.models.base import utc_now
        e = await setup(tmp_path)
        v1 = await submit(e)
        app = await e.repo.get(Application, v1.application_id)
        candidate = await e.repo.get(Candidate, app.candidate_id)
        await e.repo.transition(app, {}, {'deleted_at': utc_now()})
        await e.repo.transition(candidate, {}, {'deleted_at': utc_now()})
        v2 = await submit(e)
        assert v2.application_id == app.id and v2.version_number == 2
        assert (await e.repo.get(Application, app.id)).deleted_at is None
        assert (await e.repo.get(Candidate, candidate.id)).deleted_at is not None
    asyncio.run(run())


def test_guard_releases_on_error_and_does_not_take_over(tmp_path):
    async def run():
        e = await setup(tmp_path)
        with pytest.raises(RuntimeError):
            async with job_guard(e.repo, e.job.id):
                with pytest.raises(WorkflowError):
                    async with job_guard(e.repo, e.job.id):
                        pytest.fail('Lock stolen')
                raise RuntimeError('expected')
        assert (await e.repo.get(Job, e.job.id)).workflow_token is None
    asyncio.run(run())


def test_late_older_success_cannot_replace_newer_current(tmp_path):
    async def run():
        e = await setup(tmp_path)
        older = await submit(e, 'Older')
        newer = await submit(e, 'Newer')
        await e.processor.process(newer.id)
        await e.processor.process(older.id)
        assert (await e.repo.get(Application, older.application_id)).current_submission_id == newer.id
        assert (await e.repo.get(ApplicationSubmission, older.id)).processing_status == 'PROCESSED'
        assert (await e.matching.get_active_matching_result(newer.id, e.version.id)).rank == 1
        assert (await e.matching.get_active_matching_result(older.id, e.version.id)).rank is None
    asyncio.run(run())


def test_importance_versions_rescore_rerank_without_mutating_published_jd(tmp_path):
    async def run():
        e = await setup(tmp_path)
        clause = RequirementClause(id='c', requiredness='REQUIRED',
            expression=RequirementExpression(type='ATOM', atom_id='a'),
            evidence=[{'document_id': str(e.version.source_document_id), 'text': 'JD', 'start': 0, 'end': 2}])
        await e.repo.transition(e.version, {}, {'requirement_clauses': [clause],
            'requirement_atoms': [RequirementAtom(id='a', category='technical', mention_ids=['target'], evidence=clause.evidence)]})
        sub = await submit(e)
        await e.processor.process(sub.id)
        first = await e.matching.get_active_matching_result(sub.id, e.version.id)
        config = await e.scoring.update(e.actor, e.job.id, importance={'c': 'HIGH'})
        updated = await e.matching.get_active_matching_result(sub.id, e.version.id)
        assert config.version == 2 and config.importance_overrides == {'c': 'HIGH'}
        assert updated.id == first.id and updated.requirement_matches == first.requirement_matches
        assert updated.matching_snapshot == first.matching_snapshot and updated.rank == 1
        assert exact_scoring(updated).importance_overrides == {'c': 'HIGH'}
        assert len(updated.scoring_history) == 1 and e.pipeline.matches == 1
        assert (await e.repo.get(JobVersion, e.version.id)).requirement_clauses[0].importance == 'NORMAL'
        with pytest.raises(WorkflowError, match='Importance keys'):
            await e.scoring.update(e.actor, e.job.id, importance={'unknown': 'HIGH'})
    asyncio.run(run())


def test_new_published_version_rematches_once_reusing_cv(tmp_path, monkeypatch):
    # Current extractor snapshots remain reusable; historical versions require re-extraction.
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.processor.process(sub.id)
        old = await e.matching.get_active_matching_result(sub.id, e.version.id)
        new = await e.repo.insert(JobVersion(**(e.version.model_dump(exclude={'id'}) | {'version_number': 2})))
        await e.repo.transition(e.job, {}, {'active_version_id': new.id})
        await e.processor.rematch_job(e.job.id, new.id)
        await e.processor.rematch_job(e.job.id, new.id)
        fresh = await e.matching.get_active_matching_result(sub.id, new.id)
        assert fresh.id != old.id and fresh.cv_extraction_id == old.cv_extraction_id
        assert e.pipeline.matches == 2 and len(e.extraction_calls) == 1
        assert await e.repo.get(MatchingResult, old.id) is not None
        assert (await e.repo.get(ApplicationSubmission, sub.id)).job_version_id == e.version.id
    asyncio.run(run())


def test_parser_failure_keeps_submission_and_original_file(tmp_path):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        def fail(*args, **kwargs):
            raise ValueError('PRIVATE CV DATA')
        e.processor.runtime.parser.parse_file = fail
        await e.processor.process(sub.id)
        result = await e.repo.get(ApplicationSubmission, sub.id)
        assert result.processing_status == 'FAILED' and result.processing_error.stage == 'PARSE_CV'
        assert 'PRIVATE' not in result.processing_error.message
        doc = await e.repo.get(StoredDocument, sub.cv_document_id)
        assert e.processor.storage.read(doc.storage_path) == PDF
        assert await e.repo.get(Application, sub.application_id)
    asyncio.run(run())


def test_failed_rank_promotion_restores_current_and_keeps_compatible_ranking(tmp_path):
    async def run():
        e = await setup(tmp_path)
        v1 = await submit(e)
        await e.processor.process(v1.id)
        v2 = await submit(e)
        original = e.scoring.rerank_locked
        calls = 0
        async def fail_once(job, config):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError('write failed')
            return await original(job, config)
        e.scoring.rerank_locked = fail_once
        await e.processor.process(v2.id)
        assert (await e.repo.get(ApplicationSubmission, v2.id)).processing_status == 'FAILED'
        assert (await e.repo.get(Application, v1.application_id)).current_submission_id == v1.id
        assert (await e.matching.get_active_matching_result(v1.id, e.version.id)).rank == 1
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
    asyncio.run(run())


def test_ranking_reads_require_ready_unlocked_job_and_current_config(tmp_path):
    async def run():
        from app.services.applications.queries import ApplicationQueries
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.processor.process(sub.id)
        queries = ApplicationQueries(e.repo, e.matching, e.processor.storage, runtime=e.pipeline.runtime)
        assert len((await queries.ranking(e.actor, e.job.id))['ranked']) == 1
        async with job_guard(e.repo, e.job.id):
            assert (await queries.ranking(e.actor, e.job.id))['status'] == 'UPDATING'
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        await e.repo.transition(result, {}, {'active_scoring_config_version': 99})
        view = await queries.ranking(e.actor, e.job.id)
        assert view['status'] == 'PARTIAL' and view['counts']['ranked'] == 0
        assert view['unranked'][0]['state'] == 'RECOVERY_REQUIRED'
    asyncio.run(run())


def test_exact_snapshot_survives_bson_without_decimal_rounding(tmp_path):
    async def run():
        from bson import BSON
        from bson.codec_options import CodecOptions
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.processor.process(sub.id)
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        restored = MatchingResult.model_validate(BSON.encode(result.model_dump(by_alias=True)).decode(codec_options=CodecOptions(tz_aware=True)))
        assert exact_matching(restored) == exact_matching(result)
        assert exact_scoring(restored).final_score == Decimal('71.1234567890123456789')
        assert restored.explanation_snapshot == result.explanation_snapshot
        broken = restored.model_copy(update={'active_scoring_config_version': 77})
        with pytest.raises(WorkflowError, match='provenance'):
            exact_scoring(broken)
    asyncio.run(run())


def test_engine_adapter_uses_real_scoring_and_explanation_contracts(tmp_path):
    async def run():
        from app.domain.evidence import Evidence
        from app.domain.requirement import RequirementAtom
        from app.domain.matching import RequirementMatch
        from app.services.matching.models import MatchAudit
        from app.services.scoring import ScoringEngine
        from app.services.explanation import ExplanationService
        from app.services.processing.engine_pipeline import EnginePipeline, legacy_scores
        e = await setup(tmp_path)
        evidence = Evidence(document_id=str(e.version.source_document_id), text='JD', start=0, end=2)
        atom = RequirementAtom(id='a', category='technical', evidence=[evidence])
        clause = RequirementClause(id='c', requiredness='REQUIRED',
            expression=RequirementExpression(type='ATOM', atom_id='a'), evidence=[evidence])
        version = await e.repo.transition(e.version, {}, {'requirement_atoms': [atom], 'requirement_clauses': [clause]})
        matching = MatchingDraft(requirement_matches=[RequirementMatch(requirement_id='a', status='MISSING')],
            requirement_clauses=[clause], requirement_tree=None, audit={'clause:c': MatchAudit(atom=atom, expression_type='ATOM')},
            taxonomy_version='t1', jd_extractor_version='jd1', cv_extractor_version='cv1',
            reference_date=date(2026, 9, 24), language_conversion_version='lang-1')
        pipeline = EnginePipeline(SimpleNamespace(scorer=ScoringEngine(), explainer=ExplanationService()))
        config = await e.repo.active_scoring(e.job.id)
        scores = await pipeline.score(matching, version, config, importance_overrides={})
        cv = CVExtractionResult(document_id='cv', taxonomy_version='t1', extractor_version='cv1')
        explanation = await pipeline.explain(matching, scores, version, cv)
        assert scores.final_score == Decimal('0') and legacy_scores(scores).final_score == 0
        assert explanation.requirement_explanations[0].metadata['matching_status'] == 'MISSING'
        assert explanation.requirement_explanations[0].text is None
        assert 'MISSING_WORDING_UNDEFINED' in explanation.requirement_explanations[0].diagnostics
    asyncio.run(run())


def test_concurrent_duplicate_processor_does_not_fail_owned_attempt(tmp_path):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        entered, release = asyncio.Event(), asyncio.Event()
        async def pause():
            entered.set()
            await release.wait()
        e.pipeline.hook = pause
        first = asyncio.create_task(e.processor.process(sub.id))
        await entered.wait()
        await e.processor.process(sub.id)
        assert (await e.repo.get(ApplicationSubmission, sub.id)).processing_status == 'PROCESSING'
        release.set()
        await first
        assert (await e.repo.get(ApplicationSubmission, sub.id)).processing_status == 'PROCESSED'
        assert e.pipeline.matches == 1 and len(e.extraction_calls) == 1
    asyncio.run(run())


def test_missing_active_version_result_cannot_publish_empty_ranking(tmp_path):
    async def run():
        e = await setup(tmp_path)
        sub = await submit(e)
        await e.processor.process(sub.id)
        await e.repo.transition(e.job, {}, {'active_version_id': PydanticObjectId()})
        with pytest.raises(WorkflowError, match='Active JD is unavailable'):
            async with job_guard(e.repo, e.job.id) as job:
                await e.scoring.rerank_locked(job, await e.repo.active_scoring(job.id))
        job = await e.repo.get(Job, e.job.id)
        assert not job.ranking_ready and job.workflow_token is None
        assert job.workflow_error['code'] == 'ACTIVE_VERSION_UNAVAILABLE'
    asyncio.run(run())




def test_unscorable_cv_keeps_processed_result_without_rank(tmp_path):
    async def run():
        e = await setup(tmp_path)
        original = e.pipeline.score
        async def uncertain(*args, **kwargs):
            scores = await original(*args, **kwargs)
            scores.requirement_scores[0].score = None
            scores.requirement_scores[0].diagnostics = ['TEMPORAL_METADATA_MISSING']
            scores.final_score = None
            return scores
        e.pipeline.score = uncertain
        sub = await submit(e)
        await e.processor.process(sub.id)
        saved = await e.repo.get(ApplicationSubmission, sub.id)
        assert saved.processing_status == 'PROCESSED'
        result = await e.matching.get_active_matching_result(sub.id, e.version.id)
        assert result.final_score is None and result.rank is None
        assert 'SCORING_INCOMPLETE' in result.scoring_snapshot['diagnostics']
        assert (await e.repo.get(Application, sub.application_id)).current_submission_id == sub.id
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
    asyncio.run(run())
