from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from alembic import command

from .api import router
from .config import get_settings
from .db import SessionLocal
from .seed import seed_categories
from .services.categorization import enforce_multi_category_safety
from .services.reconciliation import reconcile_financial_relationships
from .services.taxonomy_upgrade import align_personal_categories


def migrate_database() -> None:
    config_path = Path(__file__).resolve().parents[1] / "alembic.ini"
    if not config_path.is_file():
        raise RuntimeError(f"Alembic configuration not found: {config_path}")
    command.upgrade(Config(str(config_path)), "head")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    migrate_database()
    with SessionLocal.begin() as db:
        if get_settings().classification_mode == "local_ml":
            align_personal_categories(db)
        seed_categories(db)
        enforce_multi_category_safety(db)
        reconcile_financial_relationships(db)
    yield


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Local-first personal finance API",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Accept", "Content-Type"],
)
app.include_router(router)
