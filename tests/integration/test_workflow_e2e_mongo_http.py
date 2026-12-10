"""Real Mongo + HTTP/auth + native parser + production wiring; synthetic data only."""
import asyncio

import httpx
import pytest
from bson import ObjectId

from app.api.application import create_http_app
from app.core.api_config import APISettings
from app.core.security import hash_password
from app.models.company import Company
from app.models.user import User
from app.models.taxonomy import TaxonomyConcept, TaxonomyVersion
from app.models.language_conversion import LanguageConversionTable
from app.models.application import ApplicationSubmission
from app.models.matching_result import MatchingResult
from app.services.workflow.container import create_services
from data_pipeline.hashing import digest
from data_pipeline.taxonomy_release_validation import validate_concepts, normalize_term, concept_id
from scripts.real_runtime_smoke import pdf_bytes
from tests.integration.test_persistence import isolated_db

pytestmark = pytest.mark.integration


async def seed_runtime(db, tmp_path, mongo_uri):
    rows = validate_concepts([dict(concept_id=concept_id(kind,name),
        entity_type=kind, canonical=name, aliases=[], group=None, relations=[])
        for kind, names in {'TECHNICAL_SKILL': ['Python','Docker','SQL'], 'ROLE': ['Backend Developer']}.items()
        for name in names], stable_ids=True)
    await TaxonomyVersion(version='99.0.0', status='PUBLISHED', fingerprint=digest(rows),
        runtime_hash=digest(rows), concept_count=len(rows), is_default=True).insert()
    for row in rows:
        await TaxonomyConcept(**row, taxonomy_version='99.0.0', normalized_canonical=normalize_term(row['canonical']),
            provenance={'source':'synthetic operational fixture'}, review={'status':'test fixture'}).insert()
    await LanguageConversionTable(version='synthetic-language', source='Synthetic empty conversion table',
        mappings=[], status='PUBLISHED').insert()
    settings = APISettings(_env_file=None, mongo_uri=mongo_uri, mongo_db_name=db.name,
        jwt_secret='synthetic-test-secret-at-least-32-bytes',
        semantic_enabled=False, ocr_enabled=True, language_conversion_version='synthetic-language',
        upload_dir=tmp_path, parser_timeout_seconds=30)
    container = create_services(db, settings)
    company = await Company(name='Synthetic E2E Company').insert()
    await User(company_id=company.id, name='Synthetic recruiter', email='recruiter@example.test',
        password_hash=hash_password('SyntheticPassword123'), role='RECRUITER', account_status='APPROVED').insert()
    return container


async def login(client, email='recruiter@example.test'):
    response = await client.post('/auth/login', json={'email':email,'password':'SyntheticPassword123'})
    assert response.status_code==200, response.text
    return {'Authorization':'Bearer '+response.json()['access_token']}


async def publish(client, headers, title):
    response = await client.post('/jobs', headers=headers, json={'title':title})
    assert response.status_code==201, response.text
    job = response.json()
    identifier = job['id']
    response = await client.post('/jobs/'+identifier+'/versions', headers=headers,
        json={'raw_jd_text':'Python and (Docker or SQL)', 'taxonomy_version':'99.0.0','input_context':'REQUIREMENTS'})
    assert response.status_code==202, response.text
    url = '/jobs/'+identifier+'/versions/1'
    version = (await client.get(url,headers=headers)).json()
    assert version['status']=='NEEDS_REVIEW', version
    response = await client.post(url+'/confirm', headers=headers, json={'expected_revision':version['content_revision']})
    assert response.status_code==200, response.text
    response = await client.post(url+'/publish', headers=headers)
    assert response.status_code==200, response.text
    return job


async def apply(client, job, label, *, invalid=False, update_token=None):
    profile={'full_name':label,'email':label.lower()+'@example.test','phone':'000','address':'Synthetic test'}
    if update_token:
        profile['update_token']=update_token
    data = b'%PDF-1.4 invalid synthetic file' if invalid else pdf_bytes(
        'Work Experience\nBackend Developer\n2020 - 2022\nTech stack: Python, Docker\n'
        'Built backend services and deployed reliable containerized applications.')
    response = await client.post('/public/jobs/'+job['public_slug']+'/apply',data=profile,
        files={'cv':('synthetic.pdf',data,'application/pdf')})
    assert response.status_code==202, response.text
    return response.json()


async def ranking(client, headers, job, total, ranked, issues=0):
    response = await client.get('/jobs/'+job['id']+'/ranking', headers=headers)
    assert response.status_code==200, response.text
    value = response.json()
    counts = value['counts']
    assert (counts['total'],counts['ranked'],counts['unranked'],counts['ranked_with_latest_issue']) == (
        total,ranked,total-ranked,issues),value
    assert all('final_score' not in row and 'rank' not in row for row in value['unranked'])
    return value


def test_real_http_mongo_a_success_b_failure_c_success_recovery_and_old_current(tmp_path,mongo_uri):
    async def run():
        async with isolated_db(mongo_uri) as db:
            container = await seed_runtime(db,tmp_path,mongo_uri)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_http_app(container)),base_url='http://test') as client:
                headers = await login(client)
                job = await publish(client,headers,'Synthetic Backend Developer')
                await apply(client,job,'A')
                b = await apply(client,job,'B',invalid=True)
                await apply(client,job,'C')
                view = await ranking(client,headers,job,3,2)
                assert view['status']=='PARTIAL'
                status = await client.post('/public/submissions/status',json={'token':b['tracking_token']})
                assert status.json()['status']=='FAILED',status.text
                recovered = await apply(client,job,'B',update_token=b['update_token'])
                view = await ranking(client,headers,job,3,3)
                assert view['status']=='COMPLETE'
                old = next(row for row in view['ranked'] if row['candidate_name']=='B')
                await apply(client,job,'B',invalid=True,update_token=recovered['update_token'])
                view = await ranking(client,headers,job,3,3,1)
                current = next(row for row in view['ranked'] if row['candidate_name']=='B')
                assert current['current_submission_id']==old['current_submission_id']
                assert view['latest_issues'] and view['status']=='PARTIAL'
                # A mixed implementation version is excluded without silently
                # relabeling persisted history, even if its scalar score exists.
                row = await MatchingResult.find_one({'submission_id':ObjectId(current['current_submission_id']), 'is_active':True})
                snapshot = row.scoring_snapshot
                incompatible = dict(snapshot,scorer_version='historical-scorer-fixture')
                await db.matching_results.update_one({'_id':row.id},{'$set':{'scoring_snapshot':incompatible}})
                await ranking(client,headers,job,3,2)
                stored = await db.matching_results.find_one({'_id':row.id})
                assert stored['scoring_snapshot']==incompatible
                await db.matching_results.update_one({'_id':row.id},{'$set':{'scoring_snapshot':snapshot}})
                # Real second-company authentication cannot read this company's job.
                other = await Company(name='Other synthetic company').insert()
                await User(company_id=other.id,name='Other recruiter',email='other@example.test',
                    password_hash=hash_password('SyntheticPassword123'),role='RECRUITER',account_status='APPROVED').insert()
                other_headers = await login(client,'other@example.test')
                denied = await client.get('/jobs/'+job['id']+'/ranking',headers=other_headers)
                assert denied.status_code in (403,404),denied.text
                # Separate job: all candidates unranked is a normal, countable response.
                empty_job = await publish(client,headers,'Synthetic Unranked Developer')
                await apply(client,empty_job,'D',invalid=True)
                await apply(client,empty_job,'E',invalid=True)
                view = await ranking(client,headers,empty_job,2,0)
                assert view['ranked']==[] and len(view['unranked'])==2
                # Concurrent accepted submissions serialize safely and both
                # complete without turning earlier candidate failures global.
                await asyncio.gather(apply(client,empty_job,'F'),apply(client,empty_job,'G'))
                await ranking(client,headers,empty_job,4,2)
                # Source history is retained after failed resubmission/recovery.
                assert await ApplicationSubmission.find_all().count()==9
    asyncio.run(run())
