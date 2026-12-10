import asyncio
from copy import deepcopy
from types import SimpleNamespace
import pytest
from app.models.job import JobVersion, Job
from app.models.application import ApplicationSubmission
from app.models.candidate import CVExtraction
from app.models.matching_result import MatchingResult
from app.services.processing.normalization import NormalizationSnapshots
from .test_normalization_snapshots import StoredCollection
from .test_application_processing import setup, submit

pytestmark = pytest.mark.usefixtures('offline_documents')


def test_taxonomy_recompute_keeps_job_submission_raw_extraction_and_history(tmp_path, monkeypatch):
    async def run():
        e = await setup(tmp_path); sub = await submit(e); await e.processor.process(sub.id)
        current = await e.repo.get(ApplicationSubmission, sub.id)
        source = await e.repo.get(CVExtraction, current.cv_extraction_id)
        version = await e.repo.get(JobVersion, e.version.id)
        first = await e.matching.get_active_matching_result(sub.id, version.id)
        async def taxonomy(version):
            return SimpleNamespace(lookup=lambda *a: None)
        async def forbidden(*args, **kwargs):
            raise AssertionError('Taxonomy update must not parse or extract')
        e.processor.runtime.taxonomy = taxonomy
        e.processor.runtime.cv_extractor = forbidden
        db = {'normalization_snapshots': StoredCollection()}
        e.processor.normalizations = NormalizationSnapshots(db, e.processor.runtime)
        result = await e.processor.recompute_taxonomy(e.actor, e.job.id, 't2')
        assert result['job_version_id'] == str(version.id)
        assert await e.repo.get(JobVersion, version.id) == version
        assert await e.repo.get(ApplicationSubmission, current.id) == current
        assert await e.repo.get(CVExtraction, source.id) == source
        assert len(await e.repo.find(JobVersion, {'job_id': e.job.id})) == 1
        second = await e.matching.get_active_matching_result(sub.id, version.id)
        assert second.id != first.id and second.taxonomy_version == 't2'
        assert second.rank == 1
        historical = await e.repo.get(MatchingResult, first.id)
        assert not historical.is_active and historical.final_score == first.final_score
        assert historical.matching_snapshot == first.matching_snapshot
        calls = e.pipeline.matches
        await e.processor.recompute_taxonomy(e.actor, e.job.id, 't2')
        assert e.pipeline.matches == calls and len(db['normalization_snapshots'].rows) == 2
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
        # Queue reconciliation must use derived taxonomy, not immutable JD taxonomy.
        await e.processor.rematch_job(e.job.id, version.id)
        assert (await e.repo.get(Job, e.job.id)).ranking_ready
        assert e.pipeline.matches == calls
        assert (await e.matching.get_active_matching_result(sub.id, version.id)).id == second.id
    asyncio.run(run())
