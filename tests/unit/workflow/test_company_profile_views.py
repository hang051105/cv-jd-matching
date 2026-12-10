import asyncio

import pytest

from app.models.application import Application, ApplicationSubmission
from app.models.job import Job, JobVersion
from app.models.scoring_config import ScoringConfig
from app.schemas.workflow import ApplyProfile
from app.services.applications.queries import ApplicationQueries
from app.services.workflow.access import Actor
from .test_application_processing import setup, PDF

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_company_views_use_their_own_submitted_profile(tmp_path, monkeypatch):
    async def run():
        e = await setup(tmp_path)
        sub_a = await e.apply.submit('job', ApplyProfile(full_name='A', email='shared@example.test', phone='111', address='A address'), PDF, 'a.pdf')
        await e.processor.process(sub_a.id)
        actor_b = Actor('b'*24, 'RECRUITER', 'c'*24)
        job_b = await e.repo.insert(Job(company_id=actor_b.company_id, created_by=actor_b.id, title='B', public_slug='b'))
        version_b = await e.repo.insert(e.version.model_copy(update={'id': None, 'job_id': job_b.id}))
        job_b = await e.repo.transition(job_b, {}, {'active_version_id': version_b.id})
        await e.repo.insert(ScoringConfig(job_id=job_b.id, version=1, created_by=actor_b.id, is_active=True))
        class Public:
            async def resolve(self, slug):
                return job_b, version_b
        e.apply.public_jobs = Public()
        sub_b = await e.apply.submit('b', ApplyProfile(full_name='B', email='shared@example.test', phone='222', address='B address'), PDF, 'b.pdf')
        await e.processor.process(sub_b.id)
        class Queries(ApplicationQueries):
            async def latest(self, app):
                rows = await e.repo.find(ApplicationSubmission, {'application_id': app.id})
                return max(rows, key=lambda s: s.version_number)
        queries = Queries(e.repo, e.matching, e.processor.storage, runtime=e.pipeline.runtime)
        for actor, job, sub, name, phone in [(e.actor,e.job,sub_a,'A','111'),(actor_b,job_b,sub_b,'B','222')]:
            app = await e.repo.get(Application, sub.application_id)
            detail = await queries.detail(actor, job.id, app.id)
            assert detail['candidate_profile']['full_name'] == name
            assert detail['candidate_profile']['phone'] == phone
            assert (await queries.ranking(actor, job.id))['ranked'][0]['candidate_name'] == name
            # Replace only Mongo cursor access; the listing service remains real.
            class Cursor:
                def sort(self, *_): return self
                def skip(self, *_): return self
                def limit(self, *_): return self
                async def to_list(self, **kwargs): return [app.model_dump(by_alias=True) | {'job': job.model_dump(by_alias=True)}]
            monkeypatch.setattr(Application, 'get_motor_collection', classmethod(lambda cls: type('Collection', (), {'aggregate': lambda self, pipeline: Cursor()})()))
            listed = await queries.listing(actor)
            assert listed[0]['candidate_name'] == name
            assert listed[0]['email'] == sub.submitted_profile.email
    asyncio.run(run())
