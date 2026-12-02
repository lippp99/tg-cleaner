"""Telethon MTProto adapter implementation."""

from __future__ import annotations

import asyncio
from typing import Any

from telethon import TelegramClient, functions
from telethon.errors import FloodWaitError, RPCError

from cleaner.classifier import classify_dialog
from cleaner.config import AppConfig
from cleaner.executor import DialogActionError, RateLimitError
from cleaner.models import AccountInfo, DialogInfo


class TelethonAdapter:
    """Async context-managed adapter around Telethon's TelegramClient."""

    def __init__(self, config: AppConfig, *, rpc_timeout: float = 30.0) -> None:
        self._config = config
        self._rpc_timeout = rpc_timeout
        self._client: TelegramClient | None = None
        self._self_id: int | None = None
        self._account_info: AccountInfo | None = None

    @property
    def account_info(self) -> AccountInfo | None:
        """Return authenticated Telegram account summary if connected."""
        return self._account_info

    async def __aenter__(self) -> TelethonAdapter:
        # Instantiate inside async context so Python 3.14 always has an active event loop.
        # flood_sleep_threshold=0 surfaces FloodWait errors immediately to our countdown UI.
        client = TelegramClient(
            self._config.session_name,
            self._config.api_id,
            self._config.api_hash,
            flood_sleep_threshold=0,
        )
        await client.start()
        me = await client.get_me()
        self._client = client
        if me is not None:
            self._self_id = int(me.id)
            parts = [
                str(part).strip()
                for part in (getattr(me, "first_name", None), getattr(me, "last_name", None))
                if part and str(part).strip()
            ]
            display_name = " ".join(parts) or "Telegram User"
            username_raw = getattr(me, "username", None)
            phone_raw = getattr(me, "phone", None)
            self._account_info = AccountInfo(
                user_id=self._self_id,
                display_name=display_name,
                username=str(username_raw).strip() if username_raw else None,
                phone=str(phone_raw).strip() if phone_raw else None,
            )
        else:
            self._self_id = None
            self._account_info = None
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None

    def _require_client(self) -> TelegramClient:
        if self._client is None:
            raise RuntimeError("TelethonAdapter is not connected.")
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
            await asyncio.wait_for(
                client(functions.contacts.BlockRequest(id=target)),
                timeout=self._rpc_timeout,
            )
        except TimeoutError as exc:
            raise DialogActionError(f"Request timed out ({self._rpc_timeout:.0f}s)") from exc
        except FloodWaitError as exc:
            raise RateLimitError(exc.seconds) from exc
        except RPCError as exc:
            raise DialogActionError(str(exc)) from exc

    async def delete_dialog(self, dialog: DialogInfo, *, revoke: bool = False) -> None:
        """Leave group/channel or delete private/bot chat dialog."""
        client = self._require_client()
        target = dialog.entity if dialog.entity is not None else dialog.dialog_id
        try:
            await asyncio.wait_for(
                client.delete_dialog(target, revoke=revoke),
                timeout=self._rpc_timeout,
            )
        except TimeoutError as exc:
            raise DialogActionError(f"Request timed out ({self._rpc_timeout:.0f}s)") from exc
        except FloodWaitError as exc:
            raise RateLimitError(exc.seconds) from exc
        except RPCError as exc:
            raise DialogActionError(str(exc)) from exc
