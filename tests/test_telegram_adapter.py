"""Tests for TelethonAdapter timeout, flood threshold, chunked history deletion, and AccountInfo."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from telethon import functions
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
        self.input_entity_calls: list[object] = []
        self.requests: list[object] = []
        self.delete_calls: list[tuple[object, bool]] = []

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

    async def get_input_entity(self, target: object) -> object:
        self.input_entity_calls.append(target)
        return target

    async def __call__(self, request: object) -> object:
        self.requests.append(request)
        if self.call_behavior:
            return await self.call_behavior(request)
        return SimpleNamespace(offset=0)

    async def delete_dialog(self, target: object, *, revoke: bool = False) -> None:
        self.delete_calls.append((target, revoke))
        if self.delete_behavior:
            await self.delete_behavior(target, revoke=revoke)


def _sample_dialog(category: DialogCategory = DialogCategory.BOT, dialog_id: int = 5001) -> DialogInfo:
    return DialogInfo(
        dialog_id=dialog_id,
        entity_id=abs(dialog_id),
        title="Test Dialog",
        username="someuser",
        category=category,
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

        with pytest.raises(DialogActionError, match="timed out"):
            await adapter.block_user(_sample_dialog(DialogCategory.BOT))

        with pytest.raises(DialogActionError, match="timed out"):
            await adapter.delete_dialog(_sample_dialog(DialogCategory.CHANNEL, -1001))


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

        with pytest.raises(RateLimitError) as exc_block:
            await adapter.block_user(_sample_dialog(DialogCategory.BOT))
        assert exc_block.value.seconds == 17

        with pytest.raises(RateLimitError) as exc_del:
            await adapter.delete_dialog(_sample_dialog(DialogCategory.CHANNEL, -1001))
        assert exc_del.value.seconds == 25


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "category,revoke",
    [
        (DialogCategory.BOT, False),
        (DialogCategory.PRIVATE_USER, True),
        (DialogCategory.DELETED_ACCOUNT, False),
    ],
)
async def test_telethon_adapter_repeats_delete_history_until_offset_zero(
    monkeypatch: pytest.MonkeyPatch,
    category: DialogCategory,
    revoke: bool,
) -> None:
    monkeypatch.setattr("cleaner.telegram_adapter.TelegramClient", _FakeTelethonClient)
    cfg = AppConfig(api_id=123, api_hash="abc")
    offsets = iter([200, 100, 0])

    async def chunked_history(_: object) -> SimpleNamespace:
        return SimpleNamespace(offset=next(offsets))

    async with TelethonAdapter(cfg, chunk_delay=0) as adapter:
        adapter._client.call_behavior = chunked_history  # type: ignore[union-attr]
        dlg = _sample_dialog(category, 9001)
        await adapter.delete_dialog(dlg, revoke=revoke)

        client = adapter._client
        assert client is not None
        assert client.input_entity_calls == [9001]
        assert len(client.requests) == 3
        for req in client.requests:
            assert isinstance(req, functions.messages.DeleteHistoryRequest)
            assert req.max_id == 0
            assert req.just_clear is False
            assert req.revoke is revoke
        assert client.delete_calls == []


@pytest.mark.asyncio
async def test_telethon_adapter_caps_delete_history_at_max_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("cleaner.telegram_adapter.TelegramClient", _FakeTelethonClient)
    cfg = AppConfig(api_id=123, api_hash="abc")

    async def always_more(_: object) -> SimpleNamespace:
        return SimpleNamespace(offset=100)

    async with TelethonAdapter(cfg, max_history_chunks=4, chunk_delay=0) as adapter:
        adapter._client.call_behavior = always_more  # type: ignore[union-attr]
        await adapter.delete_dialog(_sample_dialog(DialogCategory.BOT, 777), revoke=False)

        assert len(adapter._client.requests) == 4  # type: ignore[union-attr]


@pytest.mark.asyncio
@pytest.mark.parametrize("category", [DialogCategory.GROUP, DialogCategory.CHANNEL])
async def test_telethon_adapter_uses_delete_dialog_for_groups_and_channels(
    monkeypatch: pytest.MonkeyPatch,
    category: DialogCategory,
) -> None:
    monkeypatch.setattr("cleaner.telegram_adapter.TelegramClient", _FakeTelethonClient)
    cfg = AppConfig(api_id=123, api_hash="abc")

    async with TelethonAdapter(cfg) as adapter:
        dlg = _sample_dialog(category, -100999)
        await adapter.delete_dialog(dlg, revoke=False)

        assert adapter._client.delete_calls == [(-100999, False)]  # type: ignore[union-attr]
        assert adapter._client.requests == []  # type: ignore[union-attr]
