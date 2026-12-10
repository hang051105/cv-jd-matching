import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .errors import PipelineError


# Locked acquisition identities, independent of editable JSON configuration.
LOCKED = {
    "vietjobs": ("ea140511b77935704e93d21c2973b72f46d48902", "85862b06fda4e814fe0c1d8622f173d189c92758345f77df16d1232d0c49d477",
                 "https://huggingface.co/datasets/dinhieufam/VietJobs/resolve/{revision}/VietJobs.csv", "csv", "job_title", ["description", "requirements_text"], None, None),
    "it_job_posting": ("6af3d7cb7fbd05dcff7962fd40f85a20129fc9ac", "68c70420d9a12381a5731f0dbee1cc2b4d2123a94882eb95bd0104a1201e8b69",
                       "https://raw.githubusercontent.com/SonPhatTranDeveloper/IT-Job-Posting/{revision}/job_descriptions.csv", "csv", "title", ["description"], None, "job_url"),
    "tinix": ("679c3a17347ff6ce769d9bf510c122a087493cf6", "4d5e11b58490edc40900386986de71e844cd9f0f3a5fc714418747f66462f834",
              "https://huggingface.co/datasets/tinixai/vietnamese-job-descriptions/resolve/{revision}/data.parquet", "parquet", "job_title", ["job_description", "requirements"], "id", None),
}


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    url: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: str = Field(pattern=r"^(csv|parquet)$")
    title_field: str
    text_fields: list[str]
    id_field: str | None = None
    url_field: str | None = None
    license_note: str


def load_sources(path):
    try:
        sources = [Source.model_validate(item) for item in json.loads(Path(path).read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError, ValidationError) as exc:
        raise PipelineError(f"Invalid sources configuration: {exc}") from exc
    if len(sources) != 3 or {s.id for s in sources} != set(LOCKED):
        raise PipelineError("Exactly vietjobs, it_job_posting and tinix are required")
    for source in sources:
        revision, sha, template, fmt, title, texts, id_field, url_field = LOCKED[source.id]
        actual = (source.revision, source.sha256, source.url, source.format, source.title_field, source.text_fields, source.id_field, source.url_field)
        expected = (revision, sha, template.format(revision=revision), fmt, title, texts, id_field, url_field)
        if actual != expected:
            raise PipelineError(f"{source.id}: configuration differs from locked source identity/schema")
    return sorted(sources, key=lambda s: list(LOCKED).index(s.id))


def configured_columns(source):
    return list(dict.fromkeys([source.title_field, *source.text_fields,
                              *[field for field in (source.id_field, source.url_field) if field]]))
