from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from alembic.config import Config
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from alembic import command

from .api import router
from .config import get_settings
from .db import SessionLocal, engine
from .devices import Registry, SyncManager
from .seed import seed_categories
from .services.categorization import enforce_multi_category_safety
from .services.forecast_performance import record_today, watch_dates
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
    _app.state.sync = None
    if os.name == "nt" and engine.url.database not in (None, ":memory:"):
        try:
            path = Path(engine.url.database).resolve().with_name("companion-devices.db")
            _app.state.sync = SyncManager(Registry(path))
            _app.state.sync.resume()
        except (OSError, sqlite3.Error, ValueError, RuntimeError):
            logging.getLogger(__name__).warning("Sync paused. Check Paired devices.")
    watcher = asyncio.create_task(watch_dates(await asyncio.to_thread(record_today)))
    try:
        yield
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher
        if _app.state.sync:
            _app.state.sync.stop()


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


class DeviceAction(BaseModel):
    action: str
    identity: str = ""
    host: str = ""
    label: str = ""
    mode: str = "VIEW"


@app.post("/api/desktop/devices", include_in_schema=False)
def desktop_devices(request: Request, response: Response, command: DeviceAction):
    if (
        not request.client
        or request.client.host not in ("127.0.0.1", "::1")
        or request.url.hostname not in ("localhost", "127.0.0.1", "::1")
        or request.headers.get("origin") not in settings.cors_origins
        or request.headers.get("content-type") != "application/json"
    ):
        raise HTTPException(403, "Use the local desktop app.")
    response.headers["Cache-Control"] = "no-store"
    manager = request.app.state.sync
    if not manager:
        raise HTTPException(503, "Device management requires the Windows desktop server.")
    try:
        return manager.update(**command.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        raise HTTPException(409, "Check the network and close any separate sync window.") from exc
