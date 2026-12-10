"""Single-document config selection with exact-ID, idempotent flag repair.

The job guard hides unfinished multi-document score/publication updates. Flags
are compatibility indexes, not the authority after the pointer is established.
"""
from app.core.exceptions import require
from app.models.job import Job
from app.models.scoring_config import ScoringConfig


async def repair_flags(repo, job, target):
    current = await repo.get(Job, job.id)
    require(current.workflow_token == job.workflow_token and current.workflow_token is not None
        and current.active_scoring_config_id == target.id and target.job_id == current.id,
        'SCORING_ACTIVATION_CONFLICT', 'Exact config pointer and writer guard are required.')
    flags = await repo.find(ScoringConfig, {'job_id': job.id, 'is_active': True}, limit=3)
    require(len(flags) <= 1, 'SCORING_ACTIVATION_CONFLICT', 'Multiple legacy active flags need inspection.')
    for old in flags:
        if old.id != target.id:
            await repo.transition(old, {'is_active': True}, {'is_active': False})
    fresh = await repo.get(ScoringConfig, target.id)
    if not fresh.is_active:
        fresh = await repo.transition(fresh, {'is_active': False}, {'is_active': True})
    return fresh


async def activate_config(repo, job, old, proposed, *, publication_id=None):
    require(job.workflow_token is not None and old.job_id == job.id == proposed.job_id,
        'WRITER_GUARD_REQUIRED', 'Config activation requires the owning job guard.')
    current = await repo.get(Job, job.id)
    require(current.pending_publication_id is None, 'PUBLICATION_RECOVERY_REQUIRED',
        'Recover the exact pending publication before another config activation.')
    selected = await repo.active_scoring(job.id)
    require(selected.id == old.id, 'SCORING_ACTIVATION_CONFLICT', 'Active config changed.')
    # This is the commit point. Even an uncertain acknowledgement leaves one
    # exact target ID to inspect; a flag gap cannot erase active selection.
    current = await repo.transition(current, {'workflow_token': job.workflow_token,
        'active_scoring_config_id': current.active_scoring_config_id},
        {'active_scoring_config_id': proposed.id, 'ranking_ready': False,
         'pending_publication_id': publication_id})
    return await repair_flags(repo, current, proposed)
