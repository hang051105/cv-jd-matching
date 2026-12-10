from pathlib import Path

from pydantic import Field, SecretStr, field_validator

from .config import Settings


class APISettings(Settings):
    jwt_secret: SecretStr = Field(validation_alias='JWT_SECRET')
    jwt_expire_minutes: int = Field(default=60, ge=1, validation_alias='JWT_EXPIRE_MINUTES')
    upload_dir: Path = Field(default=Path('data/uploads'), validation_alias='UPLOAD_DIR')
    legacy_upload_root: str | None = Field(default=None, validation_alias='LEGACY_UPLOAD_ROOT')
    language_conversion_version: str | None = Field(default=None, validation_alias='LANGUAGE_CONVERSION_VERSION')
    semantic_enabled: bool = Field(default=True, validation_alias='SEMANTIC_ENABLED')
    ocr_enabled: bool = Field(default=True, validation_alias='OCR_ENABLED')
    ocr_tessdata_dir: str | None = Field(default=None, validation_alias='OCR_TESSDATA_DIR')
    automatic_jd: bool = Field(default=False, validation_alias='JD_AUTOMATIC_INTERPRETATION')
    semantic_model_name: str = Field(default='paraphrase-multilingual-MiniLM-L12-v2', validation_alias='SEMANTIC_MODEL_NAME')
    semantic_min_similarity: float = Field(default=.35, ge=0, lt=1, allow_inf_nan=False, validation_alias='SEMANTIC_MIN_SIMILARITY')
    semantic_cache_dir: str | None = Field(default='.semantic-cache', validation_alias='SEMANTIC_CACHE_DIR')
    semantic_offline: bool = Field(default=False, validation_alias='SEMANTIC_OFFLINE')
    semantic_match_min_similarity: float = Field(default=.65, ge=0, lt=1, allow_inf_nan=False, validation_alias='SEMANTIC_MATCH_MIN_SIMILARITY')

    trusted_proxy_networks: str = Field(default='127.0.0.1/32,172.16.0.0/12', validation_alias='TRUSTED_PROXY_NETWORKS')
    processing_workers: int = Field(default=4, ge=1, le=16, validation_alias='PROCESSING_WORKERS')
    parser_timeout_seconds: float = Field(default=60, ge=.1, le=300, validation_alias='PARSER_TIMEOUT_SECONDS')
    processing_task_timeout_seconds: float = Field(default=300, ge=.1, le=1800, validation_alias='PROCESSING_TASK_TIMEOUT_SECONDS')
    processing_task_processes: int = Field(default=1, ge=1, le=16, validation_alias='PROCESSING_TASK_PROCESSES')
    processing_task_max_rss_mb: int = Field(default=1536, ge=64, le=32768, validation_alias='PROCESSING_TASK_MAX_RSS_MB')
    semantic_process_isolation: bool = Field(default=True, validation_alias='SEMANTIC_PROCESS_ISOLATION')
    semantic_timeout_seconds: float = Field(default=120, ge=.1, le=600, validation_alias='SEMANTIC_TIMEOUT_SECONDS')
    processing_stall_seconds: int = Field(default=300, ge=1, validation_alias='PROCESSING_STALL_SECONDS')
    auth_rate_limit: int = Field(default=30, ge=1, validation_alias='AUTH_RATE_LIMIT')
    public_apply_rate_limit: int = Field(default=60, ge=1, validation_alias='PUBLIC_APPLY_RATE_LIMIT')
    registration_rate_limit: int = Field(default=5, ge=1, validation_alias='REGISTRATION_RATE_LIMIT')
    tracking_rate_limit: int = Field(default=120, ge=1, validation_alias='TRACKING_RATE_LIMIT')
    max_pending_tasks: int = Field(default=1000, ge=1, validation_alias='MAX_PENDING_TASKS')

    @field_validator('semantic_model_name')
    @classmethod
    def approved_semantic_model(cls, value):
        if value != 'paraphrase-multilingual-MiniLM-L12-v2':
            raise ValueError('Only the approved multilingual MiniLM model is supported')
        return value

    @field_validator('semantic_cache_dir')
    @classmethod
    def local_semantic_cache(cls, value):
        return value or '.semantic-cache'

    @field_validator('jwt_secret')
    @classmethod
    def strong_secret(cls, value):
        if len(value.get_secret_value().encode('utf-8')) < 32:
            raise ValueError('JWT_SECRET must contain at least 32 bytes')
        return value
