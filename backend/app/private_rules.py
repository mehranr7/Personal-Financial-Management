"""Optional per-installation aliases. No statements or private defaults ship with the app."""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import get_settings


class LocalRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aliases: dict[str, str] = Field(default_factory=dict)
    household_stores: list[str] = Field(default_factory=list)
    venues: dict[str, dict[str, str]] = Field(default_factory=dict)
    legacy: dict[str, tuple[str, ...]] = Field(default_factory=dict)


@lru_cache(maxsize=4)
def _read(path: Path) -> LocalRules:
    try:
        return LocalRules.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        pass
    except (OSError, ValidationError):
        logging.getLogger(__name__).warning("Could not load private rules. Check the local JSON file.")
    return LocalRules()


_disabled = ContextVar("disable_aliases", default=False)
_empty = LocalRules()


@contextmanager
def without_local_rules():
    """Compare with the public defaults without modifying other requests."""
    token = _disabled.set(True)
    try:
        yield
    finally:
        _disabled.reset(token)


def local_rules() -> LocalRules:
    if _disabled.get():
        return _empty
    return _read(get_settings().private_rules_path)
