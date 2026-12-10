"""Explicit administrative CLI bridge; importing this module opens no connection."""
import json
from pathlib import Path

from app.core.config import Settings
from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import PyMongoError

from .taxonomy_release import release_lock, write_report
from .taxonomy_release_validation import validate_artifact, validate_version
from .errors import PipelineError


async def import_release(data: Path, version: str, *, publish: bool, progress=print) -> dict:
    validate_version(version)
    data = Path(data).resolve()
    destination = data / 'taxonomy_runtime'
    with release_lock(data):
        artifact = json.loads((destination / f'taxonomy_v{version}.json').read_text(encoding='utf-8'))
        validate_artifact(artifact)
        if artifact['version'] != version:
            raise PipelineError('Artifact version differs from requested version')
        summary = json.loads((destination / 'summary.json').read_text(encoding='utf-8'))
        if summary.get('version') != version or summary.get('runtime_hash') != artifact['runtime_hash']:
            raise PipelineError('Release summary does not match artifact; build this version first')
        settings = Settings(_env_file=Path(__file__).resolve().parents[1] / '.env')
        client = AsyncIOMotorClient(settings.mongo_uri.get_secret_value(), tz_aware=True, serverSelectionTimeoutMS=5000)
        try:
            progress('[4F] Importing and verifying MongoDB version...')
            repository = TaxonomyReleaseRepository(client[settings.mongo_db_name])
            result = await repository.import_artifact(artifact, publish=publish)
        except PyMongoError as exc:
            # Driver messages can contain connection information. Do not echo secrets.
            raise PipelineError(f'MongoDB operation failed ({type(exc).__name__}); check connectivity, permissions and indexes') from None
        finally:
            client.close()
        if summary['version'] == version and summary['runtime_hash'] == artifact['runtime_hash']:
            summary.update(result)
            write_report(destination, summary)
        progress(f"[4F] {result['status']}: {result['mongo_verified_count']} verified concepts; no_op={result['no_op']}")
        return result

async def sync_reviewed_draft(data: Path, version: str, base_version: str, *, progress=print) -> dict:
    """Apply a validated offline reviewed artifact to an existing admin-created draft.

    The draft must already have been cloned from the requested published base through
    the authorized taxonomy administration workflow. This command never publishes.
    """
    validate_version(version)
    validate_version(base_version)
    data = Path(data).resolve()
    destination = data / 'taxonomy_runtime'
    with release_lock(data):
        artifact = json.loads((destination / f'taxonomy_v{version}.json').read_text(encoding='utf-8'))
        validate_artifact(artifact)
        if artifact['version'] != version:
            raise PipelineError('Artifact version differs from requested version')
        summary = json.loads((destination / 'summary.json').read_text(encoding='utf-8'))
        if summary.get('version') != version or summary.get('runtime_hash') != artifact['runtime_hash']:
            raise PipelineError('Release summary does not match artifact; build this version first')
        settings = Settings(_env_file=Path(__file__).resolve().parents[1] / '.env')
        client = AsyncIOMotorClient(settings.mongo_uri.get_secret_value(), tz_aware=True, serverSelectionTimeoutMS=5000)
        try:
            progress('[4F] Verifying admin-created taxonomy draft...')
            repository = TaxonomyLifecycleRepository(client[settings.mongo_db_name])
            existing = await repository.get_version(version)
            if existing is None:
                raise PipelineError('Create the target draft through Admin taxonomy workflow before syncing the reviewed artifact')
            if existing.get('status') not in ('DRAFT', 'VALIDATED'):
                raise PipelineError('Target taxonomy version is not editable')
            if existing.get('base_version') != base_version:
                raise PipelineError('Target draft base_version differs from requested base version')
            progress('[4F] Applying reviewed full snapshot to draft...')
            updated = await repository.apply_reviewed_artifact(artifact)
            verified = await repository.verify(artifact)
        except PyMongoError as exc:
            raise PipelineError(f'MongoDB operation failed ({type(exc).__name__}); check connectivity, permissions and indexes') from None
        finally:
            client.close()
        summary.update(status=updated['status'], mongo_import_count=len(verified),
                       mongo_verified_count=len(verified), published_at=None)
        write_report(destination, summary)
        progress(f"[4F] {updated['status']}: {len(verified)} verified concepts; draft only, not published")
        return updated

