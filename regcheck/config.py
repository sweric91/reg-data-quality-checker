"""External JSON configuration profiles (``--config``) for regcheck.

A profile is a flat JSON object whose keys mirror ``ValidationConfig`` /
the report's ``parameters`` block. Any subset of keys may be provided;
omitted keys keep their defaults, so ``{}`` is identical to running with no
profile at all (100% backwards compatible).
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from .models import ConfigError, ValidationConfig


def load_config_file(path: str | Path) -> ValidationConfig:
    """Load and validate a JSON configuration profile from ``path``."""

    file_path = Path(path)
    if not file_path.is_file():
        raise ConfigError(f"configuration file not found: {file_path}")
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read configuration file {file_path}: {exc}") from exc
    try:
        payload: Any = json.loads(text, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"configuration file is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ConfigError("configuration JSON must be an object")
    return ValidationConfig.from_dict(payload)


def parse_config_text(text: str) -> ValidationConfig:
    """Parse a configuration profile from an in-memory JSON string."""

    try:
        payload: Any = json.loads(text, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"configuration is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ConfigError("configuration JSON must be an object")
    return ValidationConfig.from_dict(payload)
