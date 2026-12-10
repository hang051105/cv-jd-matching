from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

import json

from data_pipeline.taxonomy_release_validation import validate_artifact
from scripts import bootstrap_release

# The clean-install snapshot is the current reviewed release (4.3.0 since 20/11/2026).
CURRENT = json.loads(bootstrap_release.TAXONOMY_ARTIFACT.read_text(encoding='utf-8'))['version']


@pytest.fixture
def repository(monkeypatch):
    repo = SimpleNamespace(
        published_versions=AsyncMock(return_value=[]),
        default_version=AsyncMock(return_value=CURRENT),
        get_version=AsyncMock(return_value=None),
        versions=SimpleNamespace(count_documents=AsyncMock(return_value=0)),
        import_artifact=AsyncMock(return_value={'status': 'PUBLISHED'}),
    )
    monkeypatch.setattr(bootstrap_release, 'Settings', lambda: SimpleNamespace(
        mongo_uri=SimpleNamespace(get_secret_value=lambda: 'mongodb://localhost'),
        mongo_db_name='test',
    ))
    monkeypatch.setattr(bootstrap_release, 'AsyncIOMotorClient', MagicMock())
    monkeypatch.setattr(bootstrap_release, 'TaxonomyReleaseRepository', Mock(return_value=repo))
    return repo


def test_clean_install_imports_current_snapshot_and_seeds_language(repository, monkeypatch):
    seed = Mock(return_value=0)
    monkeypatch.setattr(bootstrap_release, 'seed_language', seed)

    assert bootstrap_release.main(['--if-needed']) == 0

    repository.import_artifact.assert_awaited_once()
    artifact, = repository.import_artifact.await_args.args
    assert artifact['version'] == CURRENT == '4.3.0'
    assert len(validate_artifact(artifact)) == artifact['concept_count']
    assert repository.import_artifact.await_args.kwargs == {'publish': True}
    seed.assert_called_once_with([])


def test_auto_bootstrap_preserves_an_existing_default(repository, monkeypatch):
    repository.published_versions.return_value = [{'version': '3.9.0'}]
    repository.default_version.return_value = '3.9.0'
    seed = Mock()
    monkeypatch.setattr(bootstrap_release, 'seed_language', seed)

    assert bootstrap_release.main(['--if-needed']) == 0

    repository.import_artifact.assert_not_awaited()
    seed.assert_not_called()


def test_auto_bootstrap_can_retry_language_seed_after_taxonomy_publication(repository, monkeypatch):
    repository.published_versions.return_value = [{'version': CURRENT}]
    seed = Mock(return_value=0)
    monkeypatch.setattr(bootstrap_release, 'seed_language', seed)

    assert bootstrap_release.main(['--if-needed']) == 0

    repository.import_artifact.assert_not_awaited()
    seed.assert_called_once_with([])
