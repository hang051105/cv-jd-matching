import asyncio

import pytest

from app.models.job import Job
from app.models.scoring_config import ScoringConfig
from .test_api_workflows import fixture
from .test_application_processing import submit

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_role_weight_change_rejected_through_api_without_changing_snapshots(tmp_path):
    e, client = fixture(tmp_path)
    sub = asyncio.run(submit(e))
    asyncio.run(e.processor.process(sub.id))
    before = asyncio.run(e.matching.get_active_matching_result(sub.id, e.version.id))
    config = asyncio.run(e.repo.active_scoring(e.job.id))
    with client:
        response = client.put(f'/jobs/{e.job.id}/scoring-config',
            headers={'Authorization': 'Bearer recruiter'},
            json={'config': {'role_weights': {'related': .2}}})
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'ROLE_WEIGHTS_CHANGE_UNSUPPORTED'
    assert asyncio.run(e.repo.active_scoring(e.job.id)).model_dump() == config.model_dump()
    assert len(asyncio.run(e.repo.find(ScoringConfig, {'job_id': e.job.id}))) == 1
    after = asyncio.run(e.matching.get_active_matching_result(sub.id, e.version.id))
    assert after.model_dump() == before.model_dump()
    assert asyncio.run(e.repo.get(Job, e.job.id)).ranking_ready

    with client:
        accepted = client.put(f'/jobs/{e.job.id}/scoring-config',
            headers={'Authorization': 'Bearer recruiter'},
            json={'config': {'evidence_weights': {'stated_technical': .8}}})
    assert accepted.status_code == 200
    assert accepted.json()['version'] == 2
    rescored = asyncio.run(e.matching.get_active_matching_result(sub.id, e.version.id))
    assert rescored.matching_snapshot == before.matching_snapshot
    assert rescored.rank == before.rank
    assert asyncio.run(e.repo.get(Job, e.job.id)).ranking_ready
