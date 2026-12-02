"""Configuration loading and validation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values

DEFAULT_SESSION_NAME = "telegram_cleaner"
DEFAULT_DELAY_SECONDS = 1.5
PLACEHOLDER_VALUES = frozenset({"your_api_id", "your_api_hash", "changeme", "none", "null"})


class ConfigError(ValueError):
    """Raised when required Telegram configuration is missing or invalid."""


@dataclass(frozen=True)
class AppConfig:
    """Validated runtime configuration for Telegram Cleaner."""

    api_id: int
    api_hash: str
    session_name: str = DEFAULT_SESSION_NAME
    delay_seconds: float = DEFAULT_DELAY_SECONDS


def load_config(
    env_path: str | Path = ".env",
    environ: Mapping[str, str] | None = None,
) -> AppConfig:
    """Load and validate configuration from `.env` and environment variables."""
    file_values: dict[str, str | None] = {}
    env_file = Path(env_path)
    if env_file.is_file():
        file_values = dotenv_values(env_file)

    env_map = os.environ if environ is None else environ

    def _get_value(key: str) -> str:
        if key in env_map and env_map[key] is not None:
            return str(env_map[key]).strip()
        raw = file_values.get(key)
        return "" if raw is None else str(raw).strip()

    raw_api_id = _get_value("API_ID")
    if not raw_api_id or raw_api_id.lower() in PLACEHOLDER_VALUES:
        raise ConfigError(
            "API_ID belum diisi atau masih placeholder. Ambil dari https://my.telegram.org."
        )
    try:
        api_id = int(raw_api_id)
    except ValueError as exc:
        raise ConfigError(f"API_ID harus berupa angka positif, bukan '{raw_api_id}'.") from exc
    if api_id <= 0:
        raise ConfigError("API_ID harus berupa angka positif lebih dari 0.")

    api_hash = _get_value("API_HASH")
    if not api_hash or api_hash.lower() in PLACEHOLDER_VALUES:
        raise ConfigError(
            "API_HASH belum diisi atau masih placeholder. Ambil dari https://my.telegram.org."
        )

    session_name = _get_value("SESSION_NAME") or DEFAULT_SESSION_NAME

    raw_delay = _get_value("DELAY_SECONDS")
    if not raw_delay:
        delay_seconds = DEFAULT_DELAY_SECONDS
    else:
        try:
            delay_seconds = float(raw_delay)
        except ValueError as exc:
            raise ConfigError(
                f"DELAY_SECONDS harus berupa angka >= 0, bukan '{raw_delay}'."
            ) from exc
        if delay_seconds < 0:
            raise ConfigError("DELAY_SECONDS tidak boleh negatif.")

    return AppConfig(
        api_id=api_id,
        api_hash=api_hash,
        session_name=session_name,
        delay_seconds=delay_seconds,
    )
