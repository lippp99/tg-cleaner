"""Tests for cleanup execution, FloodWait retries, and error resilience."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import pytest

from cleaner.executor import DialogActionError, RateLimitError, execute_cleanup
from cleaner.models import CleanupOptions, DialogCategory, DialogInfo


@dataclass
class FakeAdapter:
    delete_side_effects: dict[int, list[Exception | None]] = field(default_factory=dict)
    block_side_effects: dict[int, list[Exception | None]] = field(default_factory=dict)
    deleted_calls: list[tuple[int, bool]] = field(default_factory=list)
    blocked_calls: list[int] = field(default_factory=list)

    async def fetch_dialogs(self) -> list[DialogInfo]:
        return []

    async def block_user(self, dialog: DialogInfo) -> None:
        self.blocked_calls.append(dialog.dialog_id)
        queue = self.block_side_effects.get(dialog.dialog_id)
        if queue:
            effect = queue.pop(0)
            if effect is not None:
                raise effect

    async def delete_dialog(self, dialog: DialogInfo, *, revoke: bool = False) -> None:
        self.deleted_calls.append((dialog.dialog_id, revoke))
        queue = self.delete_side_effects.get(dialog.dialog_id)
        if queue:
            effect = queue.pop(0)
            if effect is not None:
                raise effect


def _make_dialog(dialog_id: int, category: DialogCategory, title: str = "Test") -> DialogInfo:
    return DialogInfo(
        dialog_id=dialog_id,
        entity_id=abs(dialog_id),
        title=title,
        username=None,
        category=category,
        archived=False,
        pinned=False,
    )


@pytest.mark.asyncio
async def test_dry_run_skips_all_mutations_and_sleeps() -> None:
    adapter = FakeAdapter()
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    targets = [
        _make_dialog(-1001, DialogCategory.GROUP, "Grup 1"),
        _make_dialog(2001, DialogCategory.BOT, "Bot 1"),
    ]
    options = CleanupOptions(
        categories=frozenset({DialogCategory.GROUP, DialogCategory.BOT}),
        dry_run=True,
        delay_seconds=1.5,
    )

    result = await execute_cleanup(adapter, targets, options, sleep_fn=fake_sleep)

    assert result.skipped_dry_run == targets
    assert result.succeeded == []
    assert result.failed == []
    assert adapter.blocked_calls == []
    assert adapter.deleted_calls == []
    assert sleeps == []


@pytest.mark.asyncio
async def test_normal_execution_sleeps_between_items_only() -> None:
    adapter = FakeAdapter()
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup 1")
    c1 = _make_dialog(-1002, DialogCategory.CHANNEL, "Channel 1")
    options = CleanupOptions(
        categories=frozenset({DialogCategory.GROUP, DialogCategory.CHANNEL}),
        delay_seconds=1.5,
    )

    result = await execute_cleanup(adapter, [g1, c1], options, sleep_fn=fake_sleep)

    assert result.succeeded == [g1, c1]
    assert result.failed == []
    assert adapter.deleted_calls == [(-1001, False), (-1002, False)]
    assert sleeps == [1.5]


@pytest.mark.asyncio
async def test_bot_block_option_and_block_error_still_deletes() -> None:
    adapter = FakeAdapter(
        block_side_effects={2002: [DialogActionError("cannot block")]}
    )

    async def fake_sleep(_: float) -> None:
        return None

    b1 = _make_dialog(2001, DialogCategory.BOT, "Bot 1")
    b2 = _make_dialog(2002, DialogCategory.BOT, "Bot 2")

    res_block = await execute_cleanup(
        adapter,
        [b1, b2],
        CleanupOptions(categories=frozenset({DialogCategory.BOT}), block_bots=True, delay_seconds=0),
        sleep_fn=fake_sleep,
    )
    assert res_block.succeeded == [b1, b2]
    assert adapter.blocked_calls == [2001, 2002]
    assert adapter.deleted_calls == [(2001, False), (2002, False)]

    adapter2 = FakeAdapter()
    res_no_block = await execute_cleanup(
        adapter2,
        [b1],
        CleanupOptions(categories=frozenset({DialogCategory.BOT}), block_bots=False, delay_seconds=0),
        sleep_fn=fake_sleep,
    )
    assert res_no_block.succeeded == [b1]
    assert adapter2.blocked_calls == []
    assert adapter2.deleted_calls == [(2001, False)]


@pytest.mark.asyncio
async def test_private_user_respects_revoke_private_flag() -> None:
    adapter = FakeAdapter()

    async def fake_sleep(_: float) -> None:
        return None

    u1 = _make_dialog(3001, DialogCategory.PRIVATE_USER, "User 1")
    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Group 1")

    await execute_cleanup(
        adapter,
        [u1, g1],
        CleanupOptions(
            categories=frozenset({DialogCategory.PRIVATE_USER, DialogCategory.GROUP}),
            revoke_private=True,
            delay_seconds=0,
        ),
        sleep_fn=fake_sleep,
    )

    assert adapter.deleted_calls == [(3001, True), (-1001, False)]


@pytest.mark.asyncio
async def test_rate_limit_retries_after_sleep_and_succeeds() -> None:
    adapter = FakeAdapter(
        delete_side_effects={-1001: [RateLimitError(10), None]}
    )
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup Flood")
    options = CleanupOptions(
        categories=frozenset({DialogCategory.GROUP}),
        delay_seconds=1.0,
        max_flood_retries=3,
    )

    result = await execute_cleanup(adapter, [g1], options, sleep_fn=fake_sleep)

    assert result.succeeded == [g1]
    assert result.failed == []
    assert sleeps == [12.0]  # 10 + 2 buffer
    assert len(adapter.deleted_calls) == 2


@pytest.mark.asyncio
async def test_rate_limit_exhausted_records_failure_and_continues() -> None:
    adapter = FakeAdapter(
        delete_side_effects={-1001: [RateLimitError(5), RateLimitError(5)]}
    )
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup Fail")
    g2 = _make_dialog(-1002, DialogCategory.GROUP, "Grup OK")
    options = CleanupOptions(
        categories=frozenset({DialogCategory.GROUP}),
        delay_seconds=1.0,
        max_flood_retries=1,
    )

    result = await execute_cleanup(adapter, [g1, g2], options, sleep_fn=fake_sleep)

    assert result.succeeded == [g2]
    assert len(result.failed) == 1
    assert result.failed[0].dialog == g1
    assert "FloodWait" in result.failed[0].reason


@pytest.mark.asyncio
async def test_dialog_action_error_records_failure_and_continues() -> None:
    adapter = FakeAdapter(
        delete_side_effects={-1001: [DialogActionError("CHAT_ADMIN_REQUIRED")]}
    )

    async def fake_sleep(_: float) -> None:
        return None

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup Error")
    g2 = _make_dialog(-1002, DialogCategory.GROUP, "Grup OK")

    result = await execute_cleanup(
        adapter,
        [g1, g2],
        CleanupOptions(categories=frozenset({DialogCategory.GROUP}), delay_seconds=0),
        sleep_fn=fake_sleep,
    )

    assert result.succeeded == [g2]
    assert len(result.failed) == 1
    assert result.failed[0].dialog == g1
    assert "CHAT_ADMIN_REQUIRED" in result.failed[0].reason


@pytest.mark.asyncio
async def test_keyboard_interrupt_stops_cleanly_and_preserves_succeeded() -> None:
    adapter = FakeAdapter(
        delete_side_effects={-1002: [KeyboardInterrupt()]}
    )

    async def fake_sleep(_: float) -> None:
        return None

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup 1")
    g2 = _make_dialog(-1002, DialogCategory.GROUP, "Grup 2")
    g3 = _make_dialog(-1003, DialogCategory.GROUP, "Grup 3")

    result = await execute_cleanup(
        adapter,
        [g1, g2, g3],
        CleanupOptions(categories=frozenset({DialogCategory.GROUP}), delay_seconds=0),
        sleep_fn=fake_sleep,
    )

    assert result.interrupted is True
    assert result.succeeded == [g1]
    assert result.failed == []
    assert adapter.deleted_calls == [(-1001, False), (-1002, False)]


@pytest.mark.asyncio
async def test_rate_limit_countdown_ticks_second_by_second() -> None:
    adapter = FakeAdapter(delete_side_effects={-1001: [RateLimitError(3), None]})
    sleeps: list[float] = []
    ticks: list[tuple[int, int, int, int]] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup Flood")
    options = CleanupOptions(
        categories=frozenset({DialogCategory.GROUP}),
        delay_seconds=0,
        max_flood_retries=2,
    )

    result = await execute_cleanup(
        adapter,
        [g1],
        options,
        sleep_fn=fake_sleep,
        on_rate_limit=lambda idx, total, dlg, rem: ticks.append((idx, total, dlg.dialog_id, rem)),
    )

    assert result.succeeded == [g1]
    # 3 + 2 buffer = 5 seconds, ticking down 5 -> 4 -> 3 -> 2 -> 1
    assert ticks == [
        (1, 1, -1001, 5),
        (1, 1, -1001, 4),
        (1, 1, -1001, 3),
        (1, 1, -1001, 2),
        (1, 1, -1001, 1),
    ]
    assert sleeps == [1.0, 1.0, 1.0, 1.0, 1.0]


@pytest.mark.asyncio
async def test_cancelled_error_stops_cleanly_and_preserves_succeeded() -> None:
    adapter = FakeAdapter(delete_side_effects={-1002: [asyncio.CancelledError()]})

    async def fake_sleep(_: float) -> None:
        return None

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup 1")
    g2 = _make_dialog(-1002, DialogCategory.GROUP, "Grup 2")

    result = await execute_cleanup(
        adapter,
        [g1, g2],
        CleanupOptions(categories=frozenset({DialogCategory.GROUP}), delay_seconds=0),
        sleep_fn=fake_sleep,
    )

    assert result.interrupted is True
    assert result.succeeded == [g1]
    assert result.failed == []
    assert adapter.deleted_calls == [(-1001, False), (-1002, False)]


@pytest.mark.asyncio
async def test_cancelled_error_during_sleep_stops_cleanly() -> None:
    adapter = FakeAdapter()

    async def cancel_sleep(_: float) -> None:
        raise asyncio.CancelledError()

    g1 = _make_dialog(-1001, DialogCategory.GROUP, "Grup 1")
    g2 = _make_dialog(-1002, DialogCategory.GROUP, "Grup 2")

    result = await execute_cleanup(
        adapter,
        [g1, g2],
        CleanupOptions(categories=frozenset({DialogCategory.GROUP}), delay_seconds=1.5),
        sleep_fn=cancel_sleep,
    )

    assert result.interrupted is True
    assert result.succeeded == [g1]
    assert adapter.deleted_calls == [(-1001, False)]
