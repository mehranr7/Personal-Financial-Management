from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FINANCE_", env_file=".env", extra="ignore")

    app_name: str = "Ledgerly"
    environment: str = "development"
    database_url: str = "sqlite:///./data/finance.db"
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    private_rules_path: Path = Path("data/private-rules.json")
    home_country: str = "DE"

    @field_validator("home_country")
    @classmethod
    def country_code(cls, value):
        value = value.strip().upper()
        if len(value) != 2 or not value.isascii() or not value.isalpha():
            raise ValueError("Use a two-letter country code.")
        return value
    preserve_raw_imports: bool = False
    raw_import_directory: Path = Path("data/raw-imports")
    max_upload_bytes: int = 25 * 1024 * 1024
    classification_mode: str = "local_ml"
    embedding_model: str = "Alibaba-NLP/gte-multilingual-base"
    embedding_model_revision: str = "9bbca17d9273fd0d03d5725c7a4b0f6b45142062"
    teacher_model: str = "Qwen/Qwen3-4B-Instruct-2507"
    model_directory: Path = Path("data/models")
    ml_auto_apply_threshold: float = 0.97
    ml_suggestion_threshold: float = 0.78
    ml_student_suggestion_threshold: float = 0.97

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip().startswith("["):
            return [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, str):
            return json.loads(value)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
