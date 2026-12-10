"""Explicit operator inspection; no startup hook, index creation or inferred DB."""
import argparse
import json
import hashlib
from pathlib import Path

from bson import ObjectId
from pymongo import MongoClient


def inspect_job(db, job_id):
    identifier = ObjectId(job_id)
    job = db.jobs.find_one({'_id': identifier}, {
        'active_version_id': 1, 'active_scoring_config_id': 1, 'pending_publication_id': 1, 'workflow_token': 1, 'ranking_ready': 1,
        'workflow_error': 1, 'updated_at': 1, 'deleted_at': 1})
    if job is None:
        raise ValueError('Job not found')
    apps = list(db.applications.find({'job_id': identifier}, {
        'current_submission_id': 1, 'deleted_at': 1}))
    app_ids = [row['_id'] for row in apps]
    submissions = list(db.application_submissions.find({'application_id': {'$in': app_ids}}, {
        'application_id': 1, 'processing_status': 1, 'job_version_id': 1,
        'cv_document_id': 1, 'cv_extraction_id': 1, 'processing_error.code': 1,
        'processing_error.stage': 1, 'version_number': 1, 'processed_at': 1, 'finalization_pending': 1}))
    versions = list(db.job_versions.find({'job_id': identifier}, {
        'status': 1, 'version_number': 1, 'source_document_id': 1, 'deleted_at': 1}))
    results = list(db.matching_results.find({'application_id': {'$in': app_ids}}, {
        'application_id': 1, 'submission_id': 1, 'job_version_id': 1,
        'cv_extraction_id': 1, 'is_active': 1, 'active_scoring_config_version': 1}))
    return {'job': job, 'applications': apps, 'submissions': submissions,
            'versions': versions, 'matching_results': results}


def document_references(db, document_id):
    # Include soft-deleted and historical rows: they still retain their sources.
    return [name for name, field in (
        ('job_versions', 'source_document_id'),
        ('application_submissions', 'cv_document_id'),
        ('cv_extractions', 'document_id'))
        if db[name].find_one({field: document_id}, {'_id': 1}) is not None]


def protected_runtime_file(path):
    return any(part.lower().startswith('.writer-') for part in Path(path).parts)


def inventory(db, upload_root):
    root = Path(upload_root).resolve()
    documents = list(db.documents.find({}, {'storage_path': 1}))
    referenced_paths = set()
    orphan_documents, missing_files, outside_root = [], [], []
    for row in documents:
        if not document_references(db, row['_id']):
            orphan_documents.append(str(row['_id']))
        if row.get('storage_path'):
            path = Path(row['storage_path']).resolve()
            referenced_paths.add(path)
            if not path.is_relative_to(root):
                outside_root.append(str(row['_id']))
            elif not path.is_file():
                missing_files.append(str(row['_id']))
    orphan_files = sorted(str(path.resolve()) for path in root.rglob('*')
        if path.is_file() and not path.is_symlink() and not protected_runtime_file(path)
        and path.resolve().is_relative_to(root) and path.resolve() not in referenced_paths)
    interrupted = list(db.application_submissions.find(
        {'$or': [{'processing_status': {'$in': ['SUBMITTED', 'PROCESSING', 'FAILED']}},
                 {'finalization_pending': True}]},
        {'application_id': 1, 'processing_status': 1, 'cv_extraction_id': 1,
         'job_version_id': 1, 'cv_document_id': 1}))
    extracting = list(db.job_versions.find({'status': {'$in': ['DRAFT', 'EXTRACTING', 'EXTRACTION_FAILED']}},
        {'job_id': 1, 'status': 1, 'source_document_id': 1}))
    locks = list(db.jobs.find({'workflow_token': {'$ne': None}}, {'workflow_token': 1, 'updated_at': 1}))
    taxonomy_locks = list(db.taxonomy_lifecycle.find({'token': {'$ne': None}}, {'token': 1}))
    taxonomy_operations = list(db.taxonomy_versions.find({'operation_token': {'$ne': None}},
        {'version': 1, 'status': 1, 'operation_token': 1}))
    company_operations = list(db.companies.find({'$or':[
        {'management_token':{'$ne':None}}, {'provisioning_token':{'$ne':None}}]},
        {'management_token':1, 'provisioning_token':1, 'primary_recruiter_id':1, 'registration_status':1}))
    return {'orphan_document_ids': orphan_documents, 'orphan_files': orphan_files,
        'missing_file_document_ids': missing_files, 'outside_root_document_ids': outside_root,
        'unfinished_submissions': interrupted, 'unfinished_jd_versions': extracting,
        'job_locks': locks, 'taxonomy_locks': taxonomy_locks, 'taxonomy_operations': taxonomy_operations,
        'company_operations':company_operations}


def delete_orphan_file(db, upload_root, selected_path, expected_sha256):
    root = Path(upload_root).resolve(); original = Path(selected_path)
    path = original.resolve()
    if protected_runtime_file(original) or protected_runtime_file(path):
        raise ValueError('Runtime ownership markers cannot be deleted')
    if original.is_symlink() or not path.is_relative_to(root) or not path.is_file():
        raise ValueError('Refusing a symlink, missing file or path outside the upload root')
    # Normalize every stored path; raw string comparisons are insufficient on Windows.
    for row in db.documents.find({'storage_path':{'$ne':None}}, {'storage_path':1}):
        if Path(row['storage_path']).resolve() == path:
            raise ValueError('File is referenced by a StoredDocument')
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError('File differs from the inspected hash')
    path.unlink()
    return {'deleted_file':str(path)}


def delete_orphan_document(db, upload_root, document_id, expected_path):
    identifier = ObjectId(document_id)
    row = db.documents.find_one({'_id':identifier})
    if row is None or row.get('storage_path') != expected_path:
        raise ValueError('Document differs from the inspected path')
    if document_references(db, identifier):
        raise ValueError('Historical or current document references still exist')
    if expected_path:
        path = Path(expected_path).resolve()
        if not path.is_relative_to(Path(upload_root).resolve()) or Path(expected_path).is_symlink():
            raise ValueError('Legacy, symlink or outside-root sources require separate inspection')
    result = db.documents.delete_one({'_id':identifier, 'storage_path':expected_path,
        'file_hash':row.get('file_hash'), 'canonical_text':row.get('canonical_text')})
    if result.deleted_count != 1:
        raise ValueError('Document changed; nothing deleted')
    # Keep the file. A second explicit file command rechecks all document references.
    return {'deleted_document_id':str(identifier), 'retained_file':expected_path}


def rollback_provisioning(db, company_id, expected_token):
    if not expected_token:
        raise ValueError('Exact provisioning token required')
    company = db.companies.find_one({'_id':ObjectId(company_id), 'registration_status':'PENDING',
        'provisioning_token':expected_token, 'company_code':None})
    if company is None:
        raise ValueError('Company differs from the inspected pending provisioning state')
    reserved = company.get('primary_recruiter_id')
    user = db.users.find_one({'_id':reserved}) if reserved else None
    if user:
        if user.get('company_id') != company['_id'] or not user.get('must_change_password') or user.get('token_version',0) != 0 or user.get('role') != 'RECRUITER' or user.get('account_status') != 'APPROVED':
            raise ValueError('Reserved account was initialized or belongs to another company')
        if any(db[name].find_one({field:reserved}, {'_id':1}) for name, field in
            [('jobs','created_by'), ('job_versions','confirmed_by'), ('scoring_configs','created_by')]):
            raise ValueError('Account has history; refusing compensation')
        if db.companies.find_one({'_id':{'$ne':company['_id']}, 'primary_recruiter_id':reserved}, {'_id':1}):
            raise ValueError('Reserved account is referenced by another company')
        deleted = db.users.delete_one({'_id':reserved, 'company_id':company['_id'],
            'must_change_password':True, 'password_hash':user['password_hash']})
        if deleted.deleted_count != 1:
            raise ValueError('Reserved account changed')
    changed = db.companies.update_one({'_id':company['_id'], 'registration_status':'PENDING',
        'provisioning_token':expected_token, 'primary_recruiter_id':reserved},
        {'$set':{'provisioning_token':None,'primary_recruiter_id':None}})
    if changed.matched_count != 1:
        raise ValueError('Company changed; inspect before retrying')
    return {'company_id':company_id,'status':'PENDING','removed_reserved_user_id':str(reserved) if user else None}


async def recover_workflow(args):
    from app.core.api_config import APISettings
    from app.core.database import init_db
    from app.services.workflow.container import create_services
    from app.services.processing.offline_recovery import OfflineRecovery
    settings = APISettings(_env_file=None, mongo_uri=args.uri, mongo_db_name=args.database,
        jwt_secret='offline-operator-unused-jwt-secret-32-characters', upload_dir=args.upload_root,
        semantic_offline=True)
    connection = await init_db(settings)
    try:
        services = create_services(connection.database, settings)
        recovery = OfflineRecovery(services)
        if args.command == 'release-job':
            row = await recovery.release_job(args.job_id, args.expected_token)
            return {'job_id':str(row.id), 'ranking_ready':row.ranking_ready}
        if args.command == 'release-company':
            row = await recovery.release_company(args.company_id, args.expected_token)
            return {'company_id':str(row.id), 'management_token':row.management_token}
        if args.command == 'resume-publication':
            row = await recovery.publication(args.job_id, args.target_id, None if args.expected_old_id=='none' else args.expected_old_id)
            return {'job_id':str(row.id),'active_version_id':str(row.active_version_id),'ranking_ready':row.ranking_ready,'workflow_error':row.workflow_error}
        if args.command == 'resume-scoring-config':
            row = await recovery.scoring_config(args.job_id, args.target_id)
            return {'job_id': str(row.id), 'active_scoring_config_id': str(row.active_scoring_config_id),
                'pending_publication_id': str(row.pending_publication_id) if row.pending_publication_id else None,
                'ranking_ready': row.ranking_ready}
        if args.command == 'resume-submission':
            row = await recovery.submission(args.submission_id, args.extraction_id,
                None if args.result_id=='none' else args.result_id,
                None if args.expected_active_id=='none' else args.expected_active_id, args.expected_status)
            return {'submission_id':str(row.id),'processing_status':row.processing_status}
        if args.command == 'reset-submission':
            row = await recovery.reset_unwritten_submission(args.submission_id, args.expected_status)
            return {'submission_id':str(row.id),'processing_status':row.processing_status}
        row = await recovery.reset_unwritten_jd(args.version_id, args.expected_status)
        return {'version_id':str(row.id),'status':row.status}
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uri', required=True)
    parser.add_argument('--database', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    job = commands.add_parser('inspect-job')
    job.add_argument('job_id')
    files = commands.add_parser('inventory')
    files.add_argument('--upload-root', required=True)
    for name in ('delete-file','delete-document','rollback-provisioning','release-job','release-company',
            'resume-publication','resume-scoring-config','resume-submission','reset-submission','reset-jd'):
        command = commands.add_parser(name)
        command.add_argument('--writers-stopped', action='store_true', required=True,
            help='Operator attests ALL server/worker processes are stopped; elapsed time is not proof.')
        command.add_argument('--upload-root', required=True)
        if name == 'delete-file':
            command.add_argument('--path',required=True); command.add_argument('--sha256',required=True)
        elif name == 'delete-document':
            command.add_argument('--document-id',required=True); command.add_argument('--expected-path',required=True,help='Use none for a text-only document')
        elif name in ('release-company','rollback-provisioning'):
            command.add_argument('--company-id',required=True);command.add_argument('--expected-token',required=True)
        elif name == 'release-job':
            command.add_argument('--job-id',required=True);command.add_argument('--expected-token',required=True)
        elif name == 'resume-publication':
            command.add_argument('--job-id',required=True);command.add_argument('--target-id',required=True)
            command.add_argument('--expected-old-id',required=True,help='Exact pointer from inspection, or none')
        elif name == 'resume-scoring-config':
            command.add_argument('--job-id', required=True); command.add_argument('--target-id', required=True)
        elif name == 'resume-submission':
            command.add_argument('--submission-id',required=True);command.add_argument('--extraction-id',required=True)
            command.add_argument('--result-id',required=True,help='Exact stored result ID, or none if no result exists')
            command.add_argument('--expected-active-id',required=True,help='Exact active result ID, or none')
            command.add_argument('--expected-status',required=True,choices=['PROCESSING','FAILED','PROCESSED'])
        elif name == 'reset-submission':
            command.add_argument('--submission-id',required=True);command.add_argument('--expected-status',required=True,choices=['PROCESSING'])
        else:
            command.add_argument('--version-id',required=True);command.add_argument('--expected-status',required=True,choices=['EXTRACTING'])
    args = parser.parse_args()
    if args.command in ('release-job','release-company','resume-publication','resume-scoring-config','resume-submission','reset-submission','reset-jd'):
        import asyncio
        print(json.dumps(asyncio.run(recover_workflow(args)),default=str,ensure_ascii=False,indent=2))
        return
    with MongoClient(args.uri, serverSelectionTimeoutMS=5000, tz_aware=True) as client:
        db = client[args.database]
        if args.command == 'inspect-job': result = inspect_job(db,args.job_id)
        elif args.command == 'inventory': result = inventory(db,args.upload_root)
        elif args.command == 'delete-file': result = delete_orphan_file(db,args.upload_root,args.path,args.sha256)
        elif args.command == 'delete-document': result = delete_orphan_document(db,args.upload_root,args.document_id,None if args.expected_path=='none' else args.expected_path)
        else: result = rollback_provisioning(db,args.company_id,args.expected_token)
        print(json.dumps(result, default=str, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Operator output must not echo raw engine inputs, credentials or URIs.
        from app.core.exceptions import WorkflowError
        if isinstance(exc, WorkflowError):
            print(json.dumps({'error':exc.code, 'message':exc.message}))
        else:
            print(json.dumps({'error':type(exc).__name__, 'message':'Recovery refused or failed; inspect exact IDs and configuration.'}))
        raise SystemExit(1)
