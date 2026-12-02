"""Tests for TelethonAdapter timeout, flood threshold, and AccountInfo handling."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from telethon.errors import FloodWaitError

from cleaner.config import AppConfig
from cleaner.executor import DialogActionError, RateLimitError
from cleaner.models import AccountInfo, DialogCategory, DialogInfo
from cleaner.telegram_adapter import TelethonAdapter


class _FakeTelethonClient:
    init_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.init_calls.append((args, kwargs))
        self.disconnected = False
        self.call_behavior = None
        self.delete_behavior = None

    async def start(self) -> None:
        return None

    async def get_me(self) -> SimpleNamespace:
        return SimpleNamespace(
            id=12345,
            first_name="Alip",
            last_name="Dev",
            username="alip99",
            phone="628123456789",
        )

    async def disconnect(self) -> None:
        self.disconnected = True

    async def __call__(self, request: object) -> None:
        if self.call_behavior:
            await self.call_behavior(request)

    async def delete_dialog(self, target: object, *, revoke: bool = False) -> None:
        if self.delete_behavior:
            await self.delete_behavior(target, revoke=revoke)


def _sample_dialog() -> DialogInfo:
    return DialogInfo(
        dialog_id=5001,
        entity_id=5001,
        title="Bot",
        username="somebot",
        category=DialogCategory.BOT,
        archived=False,
        pinned=False,
    )


@pytest.mark.asyncio
async def test_telethon_adapter_sets_zero_flood_threshold_and_account_info(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _FakeTelethonClient.init_calls.clear()
    monkeypatch.setattr("cleaner.telegram_adapter.TelegramClient", _FakeTelethonClient)

    cfg = AppConfig(api_id=123, api_hash="abc")
    async with TelethonAdapter(cfg) as adapter:
        assert len(_FakeTelethonClient.init_calls) == 1
        _, kwargs = _FakeTelethonClient.init_calls[0]
        assert kwargs.get("flood_sleep_threshold") == 0
        assert adapter.account_info == AccountInfo(
            user_id=12345,
            display_name="Alip Dev",
            username="alip99",
            phone="628123456789",
        )


@pytest.mark.asyncio
async def test_telethon_adapter_block_and_delete_translate_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("cleaner.telegram_adapter.TelegramClient", _FakeTelethonClient)
    cfg = AppConfig(api_id=123, api_hash="abc")

    async def hang_call(_: object) -> None:
        await asyncio.sleep(1.0)

    async def hang_delete(_: object, *, revoke: bool = False) -> None:
        await asyncio.sleep(1.0)

    async with TelethonAdapter(cfg, rpc_timeout=0.01) as adapter:
        adapter._client.call_behavior = hang_call  # type: ignore[union-attr]
        adapter._client.delete_behavior = hang_delete  # type: ignore[union-attr]
        dlg = _sample_dialog()

        with pytest.raises(DialogActionError, match="timed out"):
            await adapter.block_user(dlg)

        with pytest.raises(DialogActionError, match="timed out"):
            await adapter.delete_dialog(dlg)


@pytest.mark.asyncio
async def test_telethon_adapter_translates_flood_wait_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("cleaner.telegram_adapter.TelegramClient", _FakeTelethonClient)
    cfg = AppConfig(api_id=123, api_hash="abc")

    async def flood_call(_: object) -> None:
        raise FloodWaitError(request=None, capture=17)

    async def flood_delete(_: object, *, revoke: bool = False) -> None:
        raise FloodWaitError(request=None, capture=25)

    async with TelethonAdapter(cfg) as adapter:
        adapter._client.call_behavior = flood_call  # type: ignore[union-attr]
        adapter._client.delete_behavior = flood_delete  # type: ignore[union-attr]
        dlg = _sample_dialog()

        with pytest.raises(RateLimitError) as exc_block:
            await adapter.block_user(dlg)
        assert exc_block.value.seconds == 17

        with pytest.raises(RateLimitError) as exc_del:
            await adapter.delete_dialog(dlg)
        assert exc_del.value.seconds == 25
