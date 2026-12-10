"""Opt-in correctness checks on disposable Mongo databases, never application data."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest
from beanie import PydanticObjectId

from app.api.application import create_http_app
from app.core.exceptions import WorkflowError
from app.domain.entity import EntityMention
from app.domain.evidence import Evidence
from app.domain.requirement import RequirementAtom, RequirementClause, RequirementExpression
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import Candidate, CVExtraction
from app.models.document import StoredDocument
from app.models.job import Job, JobVersion
from app.models.scoring_config import ScoringConfig
from app.models.base import utc_now
from app.repositories.workflow_repository import WorkflowRepository
from app.repositories.matching_repository import MatchingResultRepository
from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
from app.schemas.workflow import ApplyProfile, InterpretationPatch
from app.services.applications.apply import PublicApplyService
from app.services.applications.queries import ApplicationQueries
from app.services.jobs.job_version_service import JobWorkflowService
from app.services.matching.concepts import ConceptMatcher
from app.services.taxonomy_service import TaxonomyService
from app.services.workflow.access import Actor
from app.services.workflow.storage import LocalDocumentStorage
from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import concept_id, validate_concepts
from tests.integration.test_persistence import isolated_db, seed_fixture, make_result

pytestmark = pytest.mark.integration


def test_jd_revision_real_mongo_cas_and_http(mongo_uri):
    async def run():
        async with isolated_db(mongo_uri) as db:
            print('F06 test DB:',db.name)
            f=await seed_fixture();repo=WorkflowRepository()
            actor=Actor(str(f['user'].id),'RECRUITER',str(f['company'].id))
            doc=await repo.insert(StoredDocument(document_type='JD',canonical_text='Python',parsing_method='TEXT',parser_version='test'))
            ev=Evidence(document_id=str(doc.id),text='Python',start=0,end=6)
            version=await repo.transition(f['version'],{}, {'status':'NEEDS_REVIEW','source_document_id':doc.id,
                'mentions':[EntityMention(id='m',entity_type='TECHNICAL_SKILL',surface='Python',normalization_method='EXACT',concept_id='python',evidence=ev)],
                'requirement_atoms':[RequirementAtom(id='a',category='technical',mention_ids=['m'],evidence=[ev])],
                'requirement_clauses':[RequirementClause(id='c',requiredness='REQUIRED',expression=RequirementExpression(type='ATOM',atom_id='a'),evidence=[ev])]})
            # Legacy documents may lack the field; the first patch still needs CAS.
            await db.job_versions.update_one({'_id':version.id},{'$unset':{'content_revision':''}})
            # Confirmation now checks count-scope against the pinned taxonomy.
            # Retain real Mongo CAS/interleaving; provide the required synthetic reference.
            class Runtime:
                async def taxonomy(self,version):
                    return SimpleNamespace(by_id={'python':{'concept_id':'python','entity_type':'TECHNICAL_SKILL',
                        'canonical':'Python','aliases':[],'group':None}})
            service=JobWorkflowService(repo,Runtime(),None)
            payload=InterpretationPatch.model_validate(version.model_dump(include=set(InterpretationPatch.model_fields)))
            first=await service.patch(actor,version.job_id,1,payload,expected_revision=0)
            assert first.content_revision==1
            original=repo.active_scoring
            async def interleave(job_id):
                await service.patch(actor,job_id,1,payload,expected_revision=1)
                return await original(job_id)
            repo.active_scoring=interleave
            with pytest.raises(WorkflowError) as conflict:
                await service.confirm(actor,version.job_id,1,expected_revision=1)
            assert conflict.value.status_code==409
            repo.active_scoring=original
            class Auth:
                async def current_user(self,token):return actor
                def actor(self,user):return user
            app=create_http_app(SimpleNamespace(jobs=service,auth=Auth()))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test'}) as client:
                base=f'/jobs/{version.job_id}/versions/1'
                assert (await client.post(base+'/confirm',json={'expected_revision':1})).status_code==409
                assert (await client.patch(base+'/requirements',json=payload.model_dump(mode='json'))).status_code==422
                outcomes=await asyncio.gather(*[client.patch(base+'/requirements',json=payload.model_dump(mode='json')|{'expected_revision':2}) for _ in range(2)])
                assert sorted(r.status_code for r in outcomes)==[200,409]
                confirmed=await client.post(base+'/confirm',json={'expected_revision':3})
                assert confirmed.status_code==200 and confirmed.json()['status']=='CONFIRMED'
    asyncio.run(run())


def test_cross_company_profile_and_stale_results_real_http(mongo_uri,tmp_path):
    async def run():
        async with isolated_db(mongo_uri) as db:
            print('F01/F12 test DB:',db.name)
            f=await seed_fixture();repo=WorkflowRepository();matching=MatchingResultRepository()
            await repo.transition(f['application'], {}, {'deleted_at': utc_now()})
            queries=ApplicationQueries(repo,matching,LocalDocumentStorage(tmp_path))
            actor_a=Actor(str(f['user'].id),'RECRUITER',str(f['company'].id))
            actor_b=Actor(str(PydanticObjectId()),'RECRUITER',str(f['other_company'].id))
            job_a=await repo.get(Job,f['job'].id)
            job_b=await repo.insert(Job(company_id=f['other_company'].id,title='B',public_slug='b',created_by=actor_b.id))
            version_b=await repo.insert(f['version'].model_copy(update={'id':None,'job_id':job_b.id}))
            job_b=await repo.transition(job_b,{}, {'active_version_id':version_b.id})
            await repo.insert(ScoringConfig(job_id=job_b.id,version=1,created_by=actor_b.id,is_active=True))
            class Public:
                async def resolve(self,slug):return (job_a,f['version']) if slug=='a' else (job_b,version_b)
            apply=PublicApplyService(repo,Public(),LocalDocumentStorage(tmp_path))
            subs=[]
            for slug,name,phone,job,version in [('a','A','111',job_a,f['version']),('b','B','222',job_b,version_b)]:
                sub=await apply.submit(slug,ApplyProfile(full_name=name,email='shared@example.test',phone=phone,address=name+' address'),b'%PDF-test','cv.pdf')
                application=await repo.get(Application,sub.application_id)
                extraction=await repo.insert(CVExtraction(document_id=sub.cv_document_id,candidate_id=application.candidate_id,taxonomy_version='t1',extractor_version='cv1'))
                sub=await repo.transition(sub,{}, {'processing_status':'PROCESSED','cv_extraction_id':extraction.id})
                await repo.transition(application,{}, {'current_submission_id':sub.id})
                await repo.insert(make_result(f,application_id=application.id,submission_id=sub.id,job_version_id=version.id,cv_extraction_id=extraction.id))
                await repo.transition(job,{}, {'ranking_ready':True})
                subs.append((application,sub))
            class Auth:
                async def current_user(self,token):return actor_a if token=='a' else actor_b
                def actor(self,user):return user
            app=create_http_app(SimpleNamespace(queries=queries,auth=Auth()))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                for token,name,phone,job,(application,sub) in [('a','A','111',job_a,subs[0]),('b','B','222',job_b,subs[1])]:
                    headers={'Authorization':'Bearer '+token}
                    detail=(await client.get(f'/jobs/{job.id}/applications/{application.id}',headers=headers)).json()
                    assert detail['candidate_profile']['full_name']==name and detail['candidate_profile']['phone']==phone
                    rows=(await client.get('/applications',headers=headers)).json()
                    assert len(rows)==1 and rows[0]['candidate_name']==name
                    ranking=(await client.get(f'/jobs/{job.id}/ranking',headers=headers)).json()
                    # These deliberately historical cv1/m1 rows have no exact score
                    # snapshots and cannot be presented as current ranks.
                    assert ranking['ranked']==[]
                    assert ranking['counts']['total']==1 and ranking['counts']['unranked']==1
                    assert ranking['unranked'][0]['candidate_name']==name
                    await repo.transition(job,{}, {'ranking_ready':False})
                    rows=(await client.get('/applications',headers=headers)).json()
                    assert rows[0]['rank'] is None
                    response=await client.get(f'/jobs/{job.id}/ranking',headers=headers)
                    assert response.status_code==200 and response.json()['status']=='UNAVAILABLE'
                    stored=await matching.get_active_matching_result(sub.id,job.active_version_id)
                    assert stored.rank==1
    asyncio.run(run())


def test_relations_release_persistence_hash_and_runtime(mongo_uri):
    async def run():
        async with isolated_db(mongo_uri) as db:
            print('Relations test DB:',db.name)
            repo=TaxonomyLifecycleRepository(db)
            rows=[dict(concept_id=concept_id('ROLE',label),entity_type='ROLE',canonical=label,aliases=[],group=None) for label in ('Backend','Analyst')]
            rows[0]['relations']=[dict(type='RELATED_TO',target_concept_id=rows[1]['concept_id'])]
            rows=validate_concepts(rows)
            artifact=dict(version='1.0.0',status='VALIDATED',concepts=rows,concept_count=2,alias_count=0,source_hash='a'*64,runtime_hash=digest(rows))
            await repo.import_artifact(artifact,publish=True)
            runtime=TaxonomyService(repo);await runtime.refresh('1.0.0')
            assert runtime.lookup('Backend','ROLE')['relations']==[dict(type='RELATED_TO',target_concept_id=concept_id('ROLE','Analyst'))]
            ev=Evidence(document_id='test',text='role',start=0,end=4)
            mentions=[EntityMention(id=str(i),entity_type='ROLE',surface=label,concept_id=concept_id('ROLE',label),normalization_method='EXACT',evidence=ev) for i,label in enumerate(('Backend','Analyst'))]
            assert ConceptMatcher(runtime).grouped(*mentions).method=='GROUP'
            await repo.clone('1.1.0','1.0.0','test','Preserve explicit relations')
            await repo.apply_reviewed_artifact(artifact|{'version':'1.1.0'})
            await repo.publish('1.1.0')
            await runtime.refresh('1.1.0')
            assert runtime.lookup('Backend','ROLE')['relations']
            before=deepcopy(await repo.read_concepts('1.0.0'))
            await db.taxonomy_concepts.update_one({'taxonomy_version':'1.1.0','canonical':'Backend'},{'$set':{'relations':[]}})
            with pytest.raises(Exception,match='hash verification'):await runtime.refresh('1.1.0')
            assert await repo.read_concepts('1.0.0')==before
    asyncio.run(run())
