"""Application-level projection shared by writer ranking and public read contract."""
from app.models.application import Application, ApplicationSubmission
from app.models.candidate import CVExtraction
from app.models.matching_result import MatchingResult
from app.services.ranking.models import RankingEntry
from .context import evidence_lower_bound


async def all_rows(repo, model, query):
    output, offset = [], 0
    while True:
        rows = await repo.find(model, query, limit=100, offset=offset)
        output.extend(rows)
        if len(rows) < 100:
            return output
        offset += 100


def issue(sub, state=None):
    state = state or sub.processing_status.value
    error = sub.processing_error
    # Stored provider errors/exception messages are never reflected by this API.
    safe_stage = error.stage if error and error.stage.isupper() and error.stage.replace('_', '').isalnum() else 'PROCESSING'
    safe_code = error.code if error and error.code.isupper() and error.code.replace('_', '').isalnum() else state
    return {'stage': safe_stage, 'code': safe_code,
        'message': 'The latest submission needs attention.' if state not in ('SUBMITTED', 'PROCESSING') else 'The latest submission is being processed.'}


async def project_pool(repo, matching, job, context):
    entries, records, unranked, latest_issues = [], {}, [], []
    apps = await all_rows(repo, Application, {'job_id': job.id, 'deleted_at': None})
    for app in apps:
        submissions = await all_rows(repo, ApplicationSubmission, {'application_id': app.id})
        if not submissions:
            continue
        latest = max(submissions, key=lambda sub: sub.version_number)
        current = next((s for s in submissions if s.id == app.current_submission_id), None)
        shown = current or latest
        row = None
        scores, problem = None, 'RESULT_NOT_READY'
        if current and current.processing_status == 'PROCESSED' and context is not None:
            row = await matching.get_active_matching_result(current.id, job.active_version_id)
            extraction = await repo.get(CVExtraction, current.cv_extraction_id) if current.cv_extraction_id else None
            if row and (row.application_id != app.id or row.submission_id != current.id or row.cv_extraction_id != current.cv_extraction_id
                    or extraction is None or extraction.candidate_id != app.candidate_id
                    or extraction.document_id != current.cv_document_id or extraction.extractor_version != row.cv_extractor_version):
                problem = 'RECOVERY_REQUIRED'
            else:
                scores, problem = context.scores(row)
        latest_pending = latest.id != app.current_submission_id
        result_issue = (dict(stage='REMATCH', code='RESULT_UPDATE_FAILED',
            message='The current result update needs recovery.') if app.result_error else None)
        base = dict(application_id=str(app.id), candidate_name=shown.submitted_profile.full_name,
            latest_submission_id=str(latest.id), latest_version=latest.version_number,
            latest_submission_status=latest.processing_status.value,
            current_submission_id=str(current.id) if current else None,
            current_version=current.version_number if current else None)
        if scores is not None:
            entry = RankingEntry(matching_result_id=str(row.id), application_id=str(app.id),
                submission_id=str(current.id), candidate_id=str(app.candidate_id),
                job_version_id=str(job.active_version_id), scores=scores)
            entries.append(entry)
            records[str(row.id)] = (row, app, current, dict(base,
                latest_state=latest.processing_status.value,
                evidence_lower_bound=evidence_lower_bound(scores),
                latest_issue=issue(latest, 'RESULT_NOT_CURRENT' if latest.processing_status == 'PROCESSED' else None) if latest_pending else result_issue))
            if latest_pending or result_issue:
                latest_issues.append(dict(base, state=latest.processing_status.value,
                    issue=issue(latest) if latest_pending else result_issue,
                    action=await action_for(repo, latest) if latest_pending else 'RECOVERY_REQUIRED'))
            continue
        if latest.processing_status in ('SUBMITTED', 'PROCESSING'):
            state = 'PROCESSING'
        elif latest.processing_status == 'NEEDS_RESUBMISSION':
            state = 'NEEDS_RESUBMISSION'
        elif latest.processing_status == 'FAILED':
            state = 'RECOVERY_REQUIRED' if latest.cv_extraction_id or latest.finalization_pending else 'FAILED'
        else:
            state = problem
        unranked.append(dict(base, state=state, result_issue=problem,
            issue=result_issue or issue(latest, state), action='RECOVERY_REQUIRED' if result_issue else await action_for(repo, latest)))
    breakdown = {}
    for row in unranked:
        breakdown[row['state']] = breakdown.get(row['state'], 0) + 1
    counts = dict(total=len(entries)+len(unranked), ranked=len(entries), unranked=len(unranked),
        ranked_with_latest_issue=len(latest_issues), by_state=breakdown)
    return entries, records, unranked, latest_issues, counts


async def action_for(repo, sub):
    if sub.processing_status == 'NEEDS_RESUBMISSION':
        return 'RESUBMIT'
    if sub.processing_status in ('SUBMITTED', 'FAILED'):
        partial = sub.cv_extraction_id or sub.finalization_pending
        if not partial:
            partial = bool(await repo.find(CVExtraction, {'document_id': sub.cv_document_id}, limit=1)
                or await repo.find(MatchingResult, {'submission_id': sub.id}, limit=1))
        if partial:
            return 'RECOVERY_REQUIRED'
        if hasattr(repo, 'processing_task_state') and await repo.processing_task_state(sub.id) in ('PENDING', 'RUNNING'):
            return None
        return 'RETRY'
    return 'RECOVERY_REQUIRED' if sub.processing_status == 'PROCESSED' else None
