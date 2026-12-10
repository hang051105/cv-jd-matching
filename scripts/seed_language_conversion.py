"""Insert-only language reference seed. No Beanie initialization or index writes.

Run explicitly: python -m scripts.seed_language_conversion
Pure validation and an injected collection keep unit tests entirely offline.
"""
import argparse
import json
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Literal

from bson import ObjectId
from pydantic import Field, JsonValue, model_validator
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.config import Settings
from app.domain.common import DomainModel
from app.models.language_conversion import LanguageConversionMapping

DEFAULT_ARTIFACT = Path(__file__).resolve().parents[1] / 'data/reference/language_conversion_v1.json'
COLLECTION = 'language_conversion_tables'


class LanguageArtifactV1(DomainModel):
    """Pure source schema: same persistence fields without Beanie initialization."""
    version: Literal['1.0.0']
    status: Literal['PUBLISHED']
    source: str = Field(min_length=1)
    references: list[str] = Field(min_length=1)
    provenance: dict[str, JsonValue] = Field(min_length=1)
    mappings: list[LanguageConversionMapping] = Field(min_length=1)

    @model_validator(mode='after')
    def validate_ranges(self):
        if not self.source.strip() or any(not ref.startswith('https://') for ref in self.references):
            raise ValueError('A sourced artifact with HTTPS references is required')
        bounds = {'IELTS_OVERALL': (4, 9), 'TOEIC_LISTENING_READING_TOTAL': (120, 990)}
        if {row.test_name for row in self.mappings} != set(bounds):
            raise ValueError('v1 must contain exactly the two approved canonical test names')
        for name, (minimum, maximum) in bounds.items():
            rows = sorted((row for row in self.mappings if row.test_name == name), key=lambda row: row.min_score)
            for row in rows:
                if not minimum <= row.min_score <= row.max_score <= maximum:
                    raise ValueError('Mapping is outside the approved v1 score boundaries')
                if name == 'TOEIC_LISTENING_READING_TOTAL' and row.cefr_level == 'C2':
                    raise ValueError('TOEIC Listening/Reading has no C2 mapping in v1')
            for left, right in zip(rows, rows[1:]):
                high, low = Decimal(str(left.max_score)), Decimal(str(right.min_score))
                if high > low or high == low and left.max_inclusive and right.min_inclusive:
                    raise ValueError(f'Overlapping ranges for {name}')
        return self


def load_artifact(path=DEFAULT_ARTIFACT):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'Duplicate JSON key: {key}')
            result[key] = value
        return result
    return LanguageArtifactV1.model_validate(json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=unique_keys))


class SeedConflict(ValueError):
    pass


def existing_matches(collection, artifact):
    rows = list(collection.find({'version': artifact.version}).limit(2))
    if len(rows) > 1:
        raise SeedConflict('Multiple documents for this version; no writes performed')
    if not rows:
        return False
    # Database identity/time are not artifact content. All reference/provenance
    # and status fields ARE content, including mappings in their original order.
    content = {key: value for key, value in rows[0].items() if key not in ('_id', 'created_at', 'revision_id')}
    if content != artifact.model_dump(mode='json'):
        raise SeedConflict('Version exists with different content/status; it will not be overwritten')
    return True


def seed_artifact(collection, artifact):
    artifact = LanguageArtifactV1.model_validate(artifact.model_dump())
    if existing_matches(collection, artifact):
        return 'NO_OP'
    # Deterministic ObjectId also makes concurrent invocations of THIS seed safe
    # before Beanie's unique-version index exists. No indexes are created here.
    identifier = ObjectId(sha256(f'{COLLECTION}:{artifact.version}'.encode('utf-8')).hexdigest()[:24])
    document = artifact.model_dump(mode='json') | {'_id': identifier, 'created_at': datetime.now(timezone.utc)}
    try:
        collection.insert_one(document)
    except DuplicateKeyError:
        if not existing_matches(collection, artifact):
            raise SeedConflict('Insert conflict without an identical version; inspect state, no overwrite')
        return 'NO_OP'
    return 'INSERTED'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact', type=Path, default=DEFAULT_ARTIFACT)
    args = parser.parse_args(argv)
    try:
        artifact = load_artifact(args.artifact)  # validate before any connection
        settings = Settings()
        with MongoClient(settings.mongo_uri.get_secret_value(), tz_aware=True, serverSelectionTimeoutMS=5000) as client:
            action = seed_artifact(client[settings.mongo_db_name][COLLECTION], artifact)
        print(f'{action}: {COLLECTION} version={artifact.version} status={artifact.status} mappings={len(artifact.mappings)}')
        return 0
    except SeedConflict as exc:
        print(f'FAILED: {exc}')
    except (ValueError, OSError, PyMongoError) as exc:
        # Do not echo settings validation inputs, credentials or connection URI.
        print(f'FAILED: {type(exc).__name__}; check artifact/configuration and database availability. No overwrite attempted.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
