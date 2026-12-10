"""Private test subprocess: bounded synthetic DB activation crash/restart probe."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from app.core.config import Settings
from app.core.database import init_db
from app.models.job import Job
from app.models.job import JobVersion
from app.models.user import User
from app.models.matching_result import MatchingResult
from app.models.scoring_config import ScoringConfig
from app.repositories.workflow_repository import WorkflowRepository
from app.services.processing.config_activation import activate_config
from app.services.processing.offline_recovery import OfflineRecovery
from app.services.workflow.coordination import job_guard


async def run(options):
    name = options['database']
    if not name.startswith('cvjd_phase2_test_'):
        raise ValueError('Test database required')
    connection = await init_db(Settings(_env_file=None, mongo_uri=options['uri'], mongo_db_name=name))
    try:
        repo = WorkflowRepository()
        container = None
        if options['action'] in ('publish', 'recover_publication', 'rescore_full', 'recover_scoring_full'):
            from app.core.api_config import APISettings
            from app.services.workflow.container import create_services
            settings = APISettings(_env_file=None, mongo_uri=options['uri'], mongo_db_name=name,
                jwt_secret='synthetic-test-secret-at-least-32-bytes', semantic_enabled=False,
                language_conversion_version='synthetic-language', upload_dir=Path(options['uploads']))
            container = create_services(connection.database, settings)
            repo = container.processor.repo
        if options['action'] == 'recover_publication':
            recovery = OfflineRecovery(container)
            await recovery.release_job(options['job'], options['token'])
            await recovery.publication(options['job'], options['target'], options['expected_old'])
            return
        if options['action'] == 'recover_scoring_full':
            recovery = OfflineRecovery(container)
            await recovery.release_job(options['job'], options['token'])
            await recovery.scoring_config(options['job'], options['target'])
            return
        if options['action'] == 'recover':
            recovery = OfflineRecovery(SimpleNamespace(processor=SimpleNamespace(repo=repo)))
            await recovery.release_job(options['job'], options['token'])
            inspected = await repo.get(Job, options['job'])
            if inspected.active_scoring_config_id is not None:
                await recovery.scoring_config(options['job'], options['target'])
            return
        original = repo.transition

        async def transition(document, expected, values):
            hit = (options['boundary'] == 'pointer' and 'active_scoring_config_id' in values
                or options['boundary'] == 'deactivate' and isinstance(document, ScoringConfig) and values == {'is_active': False}
                or options['boundary'] == 'activate' and isinstance(document, ScoringConfig) and values == {'is_active': True}
                or options['boundary'] == 'supersede_version' and isinstance(document, JobVersion) and values == {'status':'SUPERSEDED'}
                or options['boundary'] == 'publish_version' and isinstance(document, JobVersion) and values == {'status':'PUBLISHED'}
                or options['boundary'] == 'publish_pointer' and 'active_version_id' in values
                or options['boundary'] == 'persist_score' and isinstance(document, MatchingResult) and 'scoring_snapshot' in values)
            if hit and not options['after']:
                Path(options['marker']).write_text('before', encoding='utf-8')
                await asyncio.sleep(120)
            result = await original(document, expected, values)
            if hit and options['after']:
                Path(options['marker']).write_text('after', encoding='utf-8')
                await asyncio.sleep(120)
            return result

        repo.transition = transition
        if options['action'] == 'publish':
            await container.jobs.publish(container.auth.actor(await User.get(options['actor'])), options['job'], 2)
            return
        if options['action'] == 'rescore_full':
            await container.scoring.update(container.auth.actor(await User.get(options['actor'])), options['job'], importance={})
            return
        async with job_guard(repo, options['job']) as job:
            await activate_config(repo, job, await repo.get(ScoringConfig, options['old']),
                await repo.get(ScoringConfig, options['target']), publication_id=options.get('publication'))
    finally:
        connection.close()


if __name__ == '__main__':
    asyncio.run(run(json.load(sys.stdin)))
