from app.models import DOCUMENT_MODELS


def index_named(model, name):
    return next(index.document for index in model.Settings.indexes if index.document["name"] == name)


def test_registry_exact_collection_names():
    assert len(DOCUMENT_MODELS) == 14
    assert {model.Settings.name for model in DOCUMENT_MODELS} == {
        "users", "companies", "documents", "jobs", "job_versions", "candidates", "cv_extractions",
        "applications", "application_submissions", "matching_results", "scoring_configs",
        "taxonomy_versions", "taxonomy_concepts", "language_conversion_tables",
    }


def test_unique_logical_keys_metadata():
    expected = {
        "users": ("uq_user_email", ["email"]),
        "candidates": ("uq_candidate_email", ["normalized_email"]),
        "applications": ("uq_job_candidate", ["job_id", "candidate_id"]),
        "application_submissions": ("uq_submission_version", ["application_id", "version_number"]),
        "job_versions": ("uq_job_version", ["job_id", "version_number"]),
        "jobs": ("uq_job_slug", ["public_slug"]),
        "taxonomy_concepts": ("uq_taxonomy_concept", ["taxonomy_version", "concept_id"]),
        "taxonomy_versions": ("uq_taxonomy_version", ["version"]),
        "scoring_configs": ("uq_scoring_version", ["job_id", "version"]),
        "language_conversion_tables": ("uq_language_conversion_version", ["version"]),
    }
    for model in DOCUMENT_MODELS:
        if model.Settings.name in expected:
            name, keys = expected[model.Settings.name]
            index = index_named(model, name)
            assert index["unique"] is True
            assert list(index["key"]) == keys


def test_partial_unique_active_config_and_taxonomy_lookup_index():
    models = {model.Settings.name: model for model in DOCUMENT_MODELS}
    index = index_named(models["scoring_configs"], "uq_active_scoring_config")
    assert index["unique"] is True
    assert index["partialFilterExpression"] == {"is_active": True}
    taxonomy_index = index_named(models["taxonomy_concepts"], "uq_taxonomy_canonical")
    assert taxonomy_index['unique'] is True
    assert list(taxonomy_index["key"]) == ["taxonomy_version", "entity_type", "normalized_canonical"]


def test_matching_history_retained_and_only_one_active_pair():
    model = next(model for model in DOCUMENT_MODELS if model.Settings.name == "matching_results")
    assert not index_named(model, "ix_matching_context").get("unique", False)
    active = index_named(model, "uq_active_matching_result")
    assert active["unique"] is True
    assert list(active["key"]) == ["submission_id", "job_version_id"]
    assert active["partialFilterExpression"] == {"is_active": True}
    assert all(index.document.get("partialFilterExpression") == {"is_active": True}
               for index in model.Settings.indexes if index.document.get("unique"))


def test_soft_deleted_identity_indexes_still_reserve_original_identity():
    for model, name in [(next(m for m in DOCUMENT_MODELS if m.Settings.name == "candidates"), "uq_candidate_email"),
                        (next(m for m in DOCUMENT_MODELS if m.Settings.name == "applications"), "uq_job_candidate")]:
        index = index_named(model, name)
        assert index["unique"] is True
        assert "partialFilterExpression" not in index
        assert not index.get("sparse", False)
        assert "deleted_at" not in index["key"]
