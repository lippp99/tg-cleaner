"""Telethon MTProto adapter implementation."""

from __future__ import annotations

from typing import Any

from telethon import TelegramClient, functions
from telethon.errors import FloodWaitError, RPCError

from cleaner.classifier import classify_dialog
from cleaner.config import AppConfig
from cleaner.executor import DialogActionError, RateLimitError
from cleaner.models import DialogInfo


class TelethonAdapter:
    """Async context-managed adapter around Telethon's TelegramClient."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._client: TelegramClient | None = None
        self._self_id: int | None = None

    async def __aenter__(self) -> TelethonAdapter:
        # Instantiate inside async context so Python 3.14 always has an active event loop.
        client = TelegramClient(
            self._config.session_name,
            self._config.api_id,
            self._config.api_hash,
        )
        await client.start()
        me = await client.get_me()
        self._client = client
        self._self_id = int(me.id) if me is not None else None
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None

    def _require_client(self) -> TelegramClient:
        if self._client is None:
            raise RuntimeError("TelethonAdapter belum terhubung.")
        return self._client

    async def fetch_dialogs(self) -> list[DialogInfo]:
        """Fetch all dialogs including archived folder."""
        client = self._require_client()
        dialogs: list[DialogInfo] = []
        try:
            async for dialog in client.iter_dialogs(archived=None):
                dialogs.append(classify_dialog(dialog, self._self_id))
        except FloodWaitError as exc:
            raise RateLimitError(exc.seconds) from exc
        except RPCError as exc:
            raise DialogActionError(str(exc)) from exc
        return dialogs

    async def block_user(self, dialog: DialogInfo) -> None:
        """Block a bot or user entity."""
        client = self._require_client()
        target = dialog.entity if dialog.entity is not None else dialog.dialog_id
        try:
            await client(functions.contacts.BlockRequest(id=target))
        except FloodWaitError as exc:
            raise RateLimitError(exc.seconds) from exc
        except RPCError as exc:
            raise DialogActionError(str(exc)) from exc

    async def delete_dialog(self, dialog: DialogInfo, *, revoke: bool = False) -> None:
        """Leave group/channel or delete private/bot chat dialog."""
        client = self._require_client()
        target = dialog.entity if dialog.entity is not None else dialog.dialog_id
        try:
            await client.delete_dialog(target, revoke=revoke)
        except FloodWaitError as exc:
            raise RateLimitError(exc.seconds) from exc
        except RPCError as exc:
            raise DialogActionError(str(exc)) from exc
