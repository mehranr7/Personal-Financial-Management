from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DATABASE = Path(tempfile.gettempdir()) / f"ledgerly-pytest-{uuid.uuid4().hex}.db"
os.environ["FINANCE_DATABASE_URL"] = f"sqlite:///{TEST_DATABASE.as_posix()}"
os.environ["FINANCE_PRESERVE_RAW_IMPORTS"] = "false"
os.environ["FINANCE_CLASSIFICATION_MODE"] = "legacy"
os.environ["FINANCE_PRIVATE_RULES_PATH"] = str(TEST_DATABASE.with_suffix(".json"))

from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()
    for suffix in ("", "-shm", "-wal"):
        Path(f"{TEST_DATABASE}{suffix}").unlink(missing_ok=True)


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"
