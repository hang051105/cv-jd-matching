"""Real Mongo/HTTP F04 regression; DTO fixtures avoid parser/model nondeterminism."""
import asyncio
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from beanie import PydanticObjectId

from app.core.exceptions import WorkflowError
from app.domain.entity import CandidateMention, EntityMention
from app.domain.evidence import Evidence
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression, NumericComparator
from app.domain.scoring import ScoringConfig as DomainConfig
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import Candidate, CVExtraction
from app.models.company import Company
from app.models.base import utc_now
from app.models.document import StoredDocument
from app.models.job import Job, JobVersion, JobVersionStatus
from app.models.scoring_config import ScoringConfig
from app.models.taxonomy import TaxonomyVersion
from app.repositories.workflow_repository import WorkflowRepository
from app.repositories.matching_repository import MatchingResultRepository
from app.services.applications.queries import ApplicationQueries
from app.services.jobs.job_version_service import JobWorkflowService
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.services.explanation import ExplanationService
from app.services.ranking import RankingService
from app.services.processing.engine_pipeline import EnginePipeline
from app.services.processing.application_processor import ApplicationProcessor
from app.services.processing.scoring_workflow import ScoringWorkflow
from app.services.processing.snapshots import exact_scoring
from app.services.workflow.access import Actor
from app.services.workflow.coordination import job_guard
from app.api.application import create_http_app
from tests.unit.temporal_engine.conftest import taxonomy as taxonomy_fixture, make_cv, requirement
from tests.integration.test_persistence import isolated_db
from app.services.cv_extractor.structure import EXTRACTOR_VERSION as CV_VERSION

pytestmark = pytest.mark.integration


def test_f04_fixed_scope_lifecycle_and_fail_closed_http(mongo_uri):
    taxonomy = taxonomy_fixture.__wrapped__()
    async def run():
        async with isolated_db(mongo_uri):
            taxonomy.by_id['Python'] = dict(concept_id='Python', entity_type='TECHNICAL_SKILL',
                canonical='Python', aliases=[], group=None)
            constraint, _ = requirement()
            repo, matching_repo = WorkflowRepository(), MatchingResultRepository()
            await repo.insert(TaxonomyVersion(version=taxonomy.version, status='PUBLISHED',
                fingerprint='synthetic-f04', concept_count=len(taxonomy.by_id)))
            company = await repo.insert(Company(name='F04 test'))
            actor = Actor(str(PydanticObjectId()), 'RECRUITER', str(company.id))
            matcher = MatchingEngine(taxonomy, language_table=dict(status='PUBLISHED',
                version='f04-language-fixture', source='synthetic test', mappings=[]))
            async def load_match(version):
                return matcher
            async def load_tax(version):
                return taxonomy
            runtime = SimpleNamespace(matcher=load_match, taxonomy=load_tax, scorer=ScoringEngine(),
                language_version='f04-language-fixture',
                explainer=ExplanationService(), ranker=RankingService())
            pipeline = EnginePipeline(runtime)
            scoring = ScoringWorkflow(repo, matching_repo, pipeline, runtime.ranker)
            processor = ApplicationProcessor(repo, matching_repo, runtime, pipeline, scoring, None)
            jobs = JobWorkflowService(repo, runtime, None)
            queries = ApplicationQueries(repo, matching_repo, None, runtime=runtime)
            class Auth:
                async def current_user(self, token):
                    return actor
                def actor(self, user):
                    return user
            api = create_http_app(SimpleNamespace(auth=Auth(), jobs=jobs, queries=queries, scoring=scoring))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='http://test',
                    headers={'Authorization': 'Bearer fixture'}) as client:
                async def make_job(label):
                    job = await repo.insert(Job(company_id=company.id, created_by=actor.id,
                        title=label, public_slug='f04-' + label))
                    doc = await repo.insert(StoredDocument(document_type='JD', raw_text='Python BA',
                        canonical_text='Python BA', parsing_method='TEXT', parser_version='fixture'))
                    def evidence(text, start):
                        return Evidence(document_id=str(doc.id), text=text, start=start, end=start+len(text))
                    mentions = [EntityMention(id='python', entity_type='TECHNICAL_SKILL', surface='Python',
                        concept_id='Python', normalization_method='EXACT', evidence=evidence('Python', 0)),
                        EntityMention(id='role', entity_type='ROLE', surface='BA', concept_id='BA',
                            normalization_method='EXACT', evidence=evidence('BA', 7))]
                    atoms = [RequirementAtom(id='tech', category='technical', mention_ids=['python'], evidence=[evidence('Python', 0)]),
                        RequirementAtom(id='exp', category='experience', mention_ids=['role'],
                            experience_constraint=constraint.model_copy(update={'role_mention_id': 'role'}), evidence=[evidence('BA', 7)])]
                    clauses = [RequirementClause(id='c-'+atom.id, requiredness='REQUIRED',
                        expression=RequirementExpression(type='ATOM', atom_id=atom.id), evidence=atom.evidence) for atom in atoms]
                    version = await repo.insert(JobVersion(job_id=job.id, version_number=1, source_type='TEXT',
                        raw_jd_text='Python BA', source_document_id=doc.id, taxonomy_version=taxonomy.version,
                        extractor_version='fixture-jd', mentions=mentions, requirement_atoms=atoms,
                        requirement_clauses=clauses, status='NEEDS_REVIEW'))
                    config = await repo.insert(ScoringConfig(job_id=job.id, version=1, created_by=actor.id, is_active=True))
                    await jobs.confirm(actor, job.id, 1, expected_revision=version.content_revision)
                    version = await jobs.publish(actor, job.id, 1)
                    return await repo.get(Job, job.id), version, config

                async def add_candidate(job, version, config, label, specs):
                    candidate = await repo.insert(Candidate(full_name=label, email=label+'@example.test', phone='000', address='test'))
                    app = await repo.insert(Application(job_id=job.id, candidate_id=candidate.id))
                    cv = make_cv(*specs)
                    # Newly generated fixture runs the current implementation;
                    # historical snapshots elsewhere remain deliberately stale.
                    cv.extractor_version = CV_VERSION
                    evidence_objects = {id(e): e for e in [*(m.evidence for m in cv.mentions),
                        *(e for fact in cv.employments for e in fact.evidence)]}
                    for ev in evidence_objects.values():
                        ev.start += 100
                        ev.end += 100
                    chars = [' '] * max([6, *[ev.end for ev in evidence_objects.values()]])
                    chars[:6] = list('Python')
                    for ev in evidence_objects.values():
                        chars[ev.start:ev.end] = list(ev.text)
                    canonical = ''.join(chars)
                    doc = await repo.insert(StoredDocument(document_type='CV', raw_text=canonical,
                        canonical_text=canonical, parsing_method='PDF_TEXT', parser_version='fixture'))
                    cv.document_id = str(doc.id)
                    for ev in evidence_objects.values():
                        ev.document_id = str(doc.id)
                    cv.mentions.append(CandidateMention(id='skill', entity_type='TECHNICAL_SKILL', surface='Python',
                        concept_id='Python', normalization_method='EXACT', assertion='STATED',
                        evidence=Evidence(document_id=str(doc.id), text='Python', start=0, end=6)))
                    extraction = await repo.insert(CVExtraction(**(cv.model_dump() | dict(document_id=doc.id, candidate_id=candidate.id))))
                    sub = await repo.insert(ApplicationSubmission(application_id=app.id, version_number=1,
                        job_version_id=version.id, cv_document_id=doc.id, cv_extraction_id=extraction.id,
                        submitted_profile=candidate.model_dump(include={'full_name', 'email', 'phone', 'address'}),
                        processing_status='PROCESSING'))
                    result = await processor.build_result(app, sub, version, extraction, config)
                    result = await matching_repo.activate_new_matching_result(result, expected_active_id=None)
                    async with job_guard(repo, job.id) as locked:
                        await processor.promote_locked(locked, app, sub, config)
                    return await matching_repo.get_active_matching_result(sub.id, version.id)

                job, version, config = await make_job('normal')
                full = await add_candidate(job, version, config, 'full', [dict()])
                partial = await add_candidate(job, version, config, 'partial', [dict(start='2024-01-01', end='2025-01-01'), dict(start=None, end=None)])
                absent = await add_candidate(job, version, config, 'absent', [])
                refreshed = await matching_repo.get_active_matching_results_for_job(job.id, job.company_id)
                assert {row.submission_id: row.rank for row in refreshed} == {full.submission_id: 1, partial.submission_id: 2, absent.submission_id: 3}
                scopes = [{c.category: c.effective_weight for c in exact_scoring(row).category_scores if c.active} for row in refreshed]
                assert scopes[0] == scopes[1] == scopes[2]
                assert next(u.score for u in exact_scoring(partial).requirement_scores if u.category == 'experience') == Decimal('.5')
                assert (await client.get('/jobs/'+str(job.id)+'/ranking')).status_code == 200
                before = [(row.id, row.scoring_snapshot, row.rank) for row in refreshed]
                with pytest.raises(WorkflowError) as rejected:
                    await scoring.update(actor, job.id, config=DomainConfig(role_weights={'related': .2}))
                assert rejected.value.code == 'ROLE_WEIGHTS_CHANGE_UNSUPPORTED'
                assert (await repo.active_scoring(job.id)).id == config.id
                unchanged = await matching_repo.get_active_matching_results_for_job(job.id, job.company_id)
                assert [(row.id, row.scoring_snapshot, row.rank) for row in unchanged] == before
                assert (await repo.get(Job, job.id)).ranking_ready
                http_rejected = await client.put('/jobs/'+str(job.id)+'/scoring-config',
                    json={'config': {'role_weights': {'related': .2}}})
                assert http_rejected.status_code == 422
                assert http_rejected.json()['error']['code'] == 'ROLE_WEIGHTS_CHANGE_UNSUPPORTED'
                zero_config = await client.put('/jobs/'+str(job.id)+'/scoring-config',
                    json={'config': {'importance_weights': {'high': 0, 'normal': 0, 'low': 0}}})
                assert zero_config.status_code == 422
                assert zero_config.json()['error']['code'] == 'ZERO_IMPORTANCE_DENOMINATOR'
                assert (await repo.active_scoring(job.id)).id == config.id
                updated = await scoring.update(actor, job.id, config=DomainConfig(evidence_weights={'stated_technical': .8}))
                assert updated.version == 2 and (await repo.get(Job, job.id)).ranking_ready
                assert all(row.matching_snapshot == old.matching_snapshot for row, old in zip(
                    await matching_repo.get_active_matching_results_for_job(job.id, job.company_id), unchanged))

                failed_job, failed_version, failed_config = await make_job('technical')
                await add_candidate(failed_job, failed_version, failed_config, 'good', [dict()])
                original_score = pipeline.score
                async def broken_score(*args, **kwargs):
                    scores = await original_score(*args, **kwargs)
                    unit = next(u for u in scores.requirement_scores if u.category == 'experience')
                    unit.score = None
                    unit.diagnostics = ['TEMPORAL_METADATA_MISSING']
                    return scores
                pipeline.score = broken_score
                broken = await add_candidate(failed_job, failed_version, failed_config, 'broken', [dict()])
                assert broken.final_score is None and broken.rank is None
                assert (await repo.get(Job, failed_job.id)).ranking_ready
                view = await client.get('/jobs/'+str(failed_job.id)+'/ranking')
                assert view.status_code == 200 and view.json()['status']=='PARTIAL'
                assert view.json()['counts']['ranked']==1 and view.json()['counts']['unranked']==1
                assert view.json()['ranked'][0]['candidate_name']=='good'
                assert 'final_score' not in view.json()['unranked'][0]
                pipeline.score = original_score

                # Both lifecycle routes reject unsupported JD rules before state changes.
                for offset, (kind, code) in enumerate((
                        ('AMBIGUOUS', 'AMBIGUOUS_REQUIREMENT'),
                        ('ANY_OF', 'CROSS_CATEGORY_CHOICE_UNSUPPORTED'),
                        ('DAY', 'EXPERIENCE_UNIT_UNSUPPORTED'),
                        ('EQ', 'EXPERIENCE_COMPARATOR_UNSUPPORTED'),
                        ('EMPTY', 'NO_POSITIVE_SCORING_CRITERIA')), 2):
                    invalid = version.model_copy(deep=True, update={'id': None, 'version_number': offset,
                        'status': JobVersionStatus.NEEDS_REVIEW, 'confirmed_by': None, 'confirmed_at': None})
                    if kind == 'AMBIGUOUS':
                        invalid.requirement_clauses[0].expression = RequirementExpression(type='AMBIGUOUS', source_text='Python')
                    elif kind == 'ANY_OF':
                        invalid.requirement_clauses[0].expression = RequirementExpression(type='ANY_OF', children=[
                            RequirementExpression(type='ALL_OF', children=[
                                RequirementExpression(type='ATOM', atom_id='tech'),
                                RequirementExpression(type='ATOM', atom_id='exp')]),
                            RequirementExpression(type='ATOM', atom_id='tech')])
                    elif kind == 'DAY':
                        invalid.requirement_atoms[1].experience_constraint.duration.unit = 'DAY'
                    elif kind == 'EQ':
                        invalid.requirement_atoms[1].experience_constraint.duration.comparator = NumericComparator.EQ
                    else:
                        invalid.requirement_clauses = []
                    invalid = await repo.insert(invalid)
                    url = '/jobs/'+str(job.id)+'/versions/'+str(offset)
                    confirmation = await client.post(url+'/confirm', json={'expected_revision': invalid.content_revision})
                    assert confirmation.status_code == 422
                    assert confirmation.json()['error']['code'] == code
                    assert (await repo.get(JobVersion, invalid.id)).status == 'NEEDS_REVIEW'
                    # Simulate an already-confirmed legacy record to test publish's independent guard.
                    invalid = await repo.transition(invalid, {}, {'status': 'CONFIRMED',
                        'confirmed_by': actor.id, 'confirmed_at': utc_now()})
                    publication = await client.post(url+'/publish')
                    assert publication.status_code == 422
                    assert publication.json()['error']['code'] == code
                    assert (await repo.get(JobVersion, invalid.id)).status == 'CONFIRMED'
                    assert (await repo.get(Job, job.id)).active_version_id == version.id
                history = await repo.get(JobVersion, version.id)
                history = await repo.transition(history, {}, {'requirement_clauses': [history.requirement_clauses[0].model_copy(
                    update={'expression': RequirementExpression(type='AMBIGUOUS', source_text='Python')})]})
                snapshot = history.model_dump()
                with pytest.raises(WorkflowError) as ambiguous:
                    async with job_guard(repo, job.id) as locked:
                        await scoring.rerank_locked(locked, updated)
                assert ambiguous.value.code == 'AMBIGUOUS_REQUIREMENT'
                assert (await repo.get(JobVersion, version.id)).model_dump() == snapshot
                unavailable = await client.get('/jobs/'+str(job.id)+'/ranking')
                assert unavailable.status_code == 200 and unavailable.json()['status']=='UNAVAILABLE'
                assert unavailable.json()['ranked']==[]
    asyncio.run(run())
