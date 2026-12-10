"""Initialize the reference data for a clean installation."""
import argparse
import asyncio
import json
from pathlib import Path
from motor.motor_asyncio import AsyncIOMotorClient
from app.core.config import Settings
from app.repositories.taxonomy_release_repository import TaxonomyReleaseRepository
from scripts.seed_language_conversion import main as seed_language

TAXONOMY_ARTIFACT = (
    Path(__file__).resolve().parents[1] / 'data/taxonomy_runtime/taxonomy_v4.3.0.json'
)


async def bootstrap(*, if_needed=False):
    settings = Settings()
    artifact = json.loads(TAXONOMY_ARTIFACT.read_text(encoding='utf-8'))
    client = AsyncIOMotorClient(settings.mongo_uri.get_secret_value(), serverSelectionTimeoutMS=5000, tz_aware=True)
    try:
        repo = TaxonomyReleaseRepository(client[settings.mongo_db_name])
        if if_needed and await repo.published_versions():
            default = await repo.default_version()
            print(json.dumps({'taxonomy_version': default, 'status': 'EXISTING_DEFAULT'}))
            return default == artifact['version']
        existing = await repo.get_version(artifact['version'])
        if existing is None and await repo.versions.count_documents({}):
            raise ValueError('Database has a taxonomy lifecycle already. Bootstrap is only for a clean installation.')
        result = await repo.import_artifact(artifact, publish=True)
        if await repo.default_version() != artifact['version']:
            raise ValueError('Default taxonomy differs. Refusing to change it.')
        print(json.dumps({'taxonomy_version': artifact['version'], 'status': result['status']}))
        return True
    finally:
        client.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--if-needed', action='store_true', help='Keep an existing published default.')
    args = parser.parse_args(argv)
    if asyncio.run(bootstrap(if_needed=args.if_needed)):
        return seed_language([])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
