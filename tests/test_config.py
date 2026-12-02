"""Tests for configuration loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from cleaner.config import AppConfig, ConfigError, load_config


def test_load_config_reads_valid_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "API_ID=123456\n"
        "API_HASH=0123456789abcdef0123456789abcdef\n"
        "SESSION_NAME=my_session\n"
        "DELAY_SECONDS=2.5\n",
        encoding="utf-8",
    )

    cfg = load_config(env_path=env_file, environ={})

    assert cfg == AppConfig(
        api_id=123456,
        api_hash="0123456789abcdef0123456789abcdef",
        session_name="my_session",
        delay_seconds=2.5,
    )


def test_load_config_uses_defaults_for_optional_fields(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "API_ID=987654\n"
        "API_HASH=abcdefabcdefabcdefabcdefabcdefab\n",
        encoding="utf-8",
    )

    cfg = load_config(env_path=env_file, environ={})

    assert cfg.session_name == "telegram_cleaner"
    assert cfg.delay_seconds == 1.5


def test_load_config_environ_overrides_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "API_ID=111111\n"
        "API_HASH=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
        "SESSION_NAME=file_session\n"
        "DELAY_SECONDS=1.0\n",
        encoding="utf-8",
    )

    cfg = load_config(
        env_path=env_file,
        environ={
            "API_ID": "222222",
            "API_HASH": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "SESSION_NAME": "env_session",
            "DELAY_SECONDS": "3.0",
        },
    )

    assert cfg == AppConfig(
        api_id=222222,
        api_hash="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        session_name="env_session",
        delay_seconds=3.0,
    )


@pytest.mark.parametrize(
    "content",
    [
        "API_HASH=0123456789abcdef0123456789abcdef\n",
        "API_ID=123456\n",
        "",
    ],
)
def test_load_config_missing_required_raises(tmp_path: Path, content: str) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(content, encoding="utf-8")

    with pytest.raises(ConfigError):
        load_config(env_path=env_file, environ={})


@pytest.mark.parametrize("bad_api_id", ["your_api_id", "abc", "0", "-5", ""])
def test_load_config_invalid_api_id_raises(tmp_path: Path, bad_api_id: str) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"API_ID={bad_api_id}\nAPI_HASH=0123456789abcdef0123456789abcdef\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError):
        load_config(env_path=env_file, environ={})


@pytest.mark.parametrize("bad_hash", ["your_api_hash", "   ", ""])
def test_load_config_invalid_api_hash_raises(tmp_path: Path, bad_hash: str) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"API_ID=123456\nAPI_HASH={bad_hash}\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError):
        load_config(env_path=env_file, environ={})


@pytest.mark.parametrize("bad_delay", ["-1", "-0.1", "abc"])
def test_load_config_invalid_delay_raises(tmp_path: Path, bad_delay: str) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"API_ID=123456\nAPI_HASH=0123456789abcdef0123456789abcdef\nDELAY_SECONDS={bad_delay}\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError):
        load_config(env_path=env_file, environ={})
