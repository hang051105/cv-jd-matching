from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore",
        populate_by_name=True,
    )

    mongo_uri: SecretStr = Field(validation_alias="MONGO_URI")
    mongo_db_name: str = Field(validation_alias="MONGO_DB_NAME", min_length=1)

    @field_validator("mongo_uri")
    @classmethod
    def mongo_scheme(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError("MONGO_URI must use mongodb:// or mongodb+srv://")
        return value

    @field_validator("mongo_db_name")
    @classmethod
    def database_name(cls, value: str) -> str:
        if any(char in value for char in '/\\. "$*<>:|?\x00'):
            raise ValueError("MONGO_DB_NAME contains unsupported characters")
        return value
