"""Cleanup execution loop with FloodWait retries and safe error handling."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

from cleaner.models import (
    CleanupFailure,
    CleanupOptions,
    CleanupResult,
    DialogCategory,
    DialogInfo,
)

FLOOD_WAIT_BUFFER_SECONDS = 2


class RateLimitError(Exception):
    """Raised when Telegram asks the client to wait before retrying."""

    def __init__(self, seconds: int) -> None:
        self.seconds = max(0, int(seconds))
        super().__init__(f"FloodWait {self.seconds}s")


class DialogActionError(Exception):
    """Raised when a Telegram RPC fails for a specific dialog."""


class TelegramAdapter(Protocol):
    """Abstract interface over Telegram client operations."""

    async def fetch_dialogs(self) -> list[DialogInfo]:
        """Fetch and classify all dialogs."""

    async def block_user(self, dialog: DialogInfo) -> None:
        """Block a bot or user entity."""

    async def delete_dialog(self, dialog: DialogInfo, *, revoke: bool = False) -> None:
        """Leave a group/channel or delete a chat dialog."""


async def _run_with_flood_retry(
    action: Callable[[], Awaitable[None]],
    max_retries: int,
    sleep_fn: Callable[[float], Awaitable[None]],
    on_tick: Callable[[int], None] | None = None,
) -> None:
    attempts = 0
    while True:
        try:
            await action()
            return
        except RateLimitError as exc:
            if attempts >= max_retries:
                raise
            attempts += 1
            wait_seconds = exc.seconds + FLOOD_WAIT_BUFFER_SECONDS
            if on_tick is None or wait_seconds <= 0:
                await sleep_fn(float(wait_seconds))
            else:
                for remaining in range(wait_seconds, 0, -1):
                    on_tick(remaining)
                    await sleep_fn(1.0)


async def execute_cleanup(
    adapter: TelegramAdapter,
    targets: Sequence[DialogInfo],
    options: CleanupOptions,
    *,
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    progress_cb: Callable[[int, int, DialogInfo, str], None] | None = None,
    on_rate_limit: Callable[[int, int, DialogInfo, int], None] | None = None,
) -> CleanupResult:
    """Execute cleanup across target dialogs with rate-limit retries and dry-run support."""
    result = CleanupResult()
    total = len(targets)

    if options.dry_run:
        for idx, dlg in enumerate(targets, start=1):
            result.skipped_dry_run.append(dlg)
            if progress_cb:
                progress_cb(idx, total, dlg, "dry-run")
        return result

    for idx, dlg in enumerate(targets, start=1):
        tick_cb = (
            (lambda rem, i=idx, tot=total, d=dlg: on_rate_limit(i, tot, d, rem))
            if on_rate_limit is not None
            else None
        )
        try:
            if dlg.category is DialogCategory.BOT and options.block_bots:
                try:
                    await _run_with_flood_retry(
                        lambda d=dlg: adapter.block_user(d),
                        options.max_flood_retries,
                        sleep_fn,
                        on_tick=tick_cb,
                    )
                except DialogActionError:
                    # Failing to block a bot should not prevent deleting the chat.
                    pass

            revoke = dlg.category is DialogCategory.PRIVATE_USER and options.revoke_private
            await _run_with_flood_retry(
                lambda d=dlg, rv=revoke: adapter.delete_dialog(d, revoke=rv),
                options.max_flood_retries,
                sleep_fn,
                on_tick=tick_cb,
            )
            result.succeeded.append(dlg)
            if progress_cb:
                progress_cb(idx, total, dlg, "ok")
        except (KeyboardInterrupt, asyncio.CancelledError):
            result.interrupted = True
            break
        except (RateLimitError, DialogActionError) as exc:
            result.failed.append(CleanupFailure(dialog=dlg, reason=str(exc)))
            if progress_cb:
                progress_cb(idx, total, dlg, f"gagal: {exc}")

        if idx < total and options.delay_seconds > 0:
            try:
                await sleep_fn(options.delay_seconds)
            except (KeyboardInterrupt, asyncio.CancelledError):
                result.interrupted = True
                break

    return result
