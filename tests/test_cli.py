"""Tests for CLI parsing, summary formatting, and async interactive planning."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest
from questionary import Choice

from cleaner.cli import (
    InteractiveDecision,
    build_cleanup_plan_interactive,
    format_summary,
    parse_args,
)
from cleaner.models import DELETABLE_CATEGORIES, DialogCategory, DialogInfo, WhitelistRules


@dataclass
class FakePrompter:
    select_answers: list[Any] = field(default_factory=list)
    checkbox_answers: list[list[Any] | None] = field(default_factory=list)
    confirm_answers: list[bool | None] = field(default_factory=list)
    text_answers: list[str | None] = field(default_factory=list)

    async def select(self, message: str, choices: Sequence[Choice]) -> Any:
        return self.select_answers.pop(0)

    async def checkbox(self, message: str, choices: Sequence[Choice]) -> list[Any] | None:
        return self.checkbox_answers.pop(0)

    async def confirm(self, message: str, *, default: bool = False) -> bool | None:
        return self.confirm_answers.pop(0)

    async def text(self, message: str, *, default: str = "") -> str | None:
        return self.text_answers.pop(0)


def _sample_dialogs() -> list[DialogInfo]:
    return [
        DialogInfo(1, 1, "Saved Messages", None, DialogCategory.SAVED_MESSAGES, False, True),
        DialogInfo(777000, 777000, "Telegram", None, DialogCategory.TELEGRAM_OFFICIAL, False, False),
        DialogInfo(-1001, 1, "Group Airdrop", None, DialogCategory.GROUP, True, False),
        DialogInfo(-1002, 2, "Channel Airdrop", None, DialogCategory.CHANNEL, False, False),
        DialogInfo(301, 301, "AirdropBot", "airdrop_bot", DialogCategory.BOT, False, False),
        DialogInfo(302, 302, "Deleted Account", None, DialogCategory.DELETED_ACCOUNT, False, False),
        DialogInfo(303, 303, "Close Friend", "friend", DialogCategory.PRIVATE_USER, False, False),
    ]


def test_parse_args_defaults_and_flags() -> None:
    default_args = parse_args([])
    assert default_args.dry_run is False
    assert default_args.export is None
    assert default_args.delay is None
    assert default_args.whitelist == "whitelist.txt"
    assert default_args.env == ".env"

    custom_args = parse_args(
        ["--dry-run", "--export", "out.csv", "--delay", "2.5", "--whitelist", "wl.txt", "--env", "prod.env"]
    )
    assert custom_args.dry_run is True
    assert custom_args.export == "out.csv"
    assert custom_args.delay == 2.5
    assert custom_args.whitelist == "wl.txt"
    assert custom_args.env == "prod.env"


def test_format_summary_includes_all_category_labels() -> None:
    summary_text = format_summary(_sample_dialogs(), WhitelistRules())

    assert "Groups" in summary_text
    assert "Channels" in summary_text
    assert "Bots" in summary_text
    assert "Deleted Accounts" in summary_text
    assert "Private DMs" in summary_text
    assert "Archived" in summary_text
    assert "Auto-Protected" in summary_text


@pytest.mark.asyncio
@pytest.mark.parametrize("confirm_word", ["DELETE", "HAPUS"])
async def test_interactive_wipe_all_accepts_delete_or_hapus_confirmation(confirm_word: str) -> None:
    prompter = FakePrompter(
        select_answers=["all", "execute"],
        confirm_answers=[True, False],
        text_answers=[confirm_word],
    )

    decision = await build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        prompter=prompter,
    )

    assert decision.action == "cleanup"
    assert decision.options is not None
    assert decision.options.categories == frozenset(DELETABLE_CATEGORIES)
    assert decision.options.block_bots is True
    assert decision.options.revoke_private is False
    assert decision.options.dry_run is False
    assert decision.options.delay_seconds == 1.5


@pytest.mark.asyncio
async def test_interactive_wrong_confirmation_cancels_safely() -> None:
    prompter = FakePrompter(
        select_answers=["all", "execute"],
        confirm_answers=[True, False],
        text_answers=["nope"],
    )

    decision = await build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        prompter=prompter,
    )

    assert decision == InteractiveDecision(action="cancel")


@pytest.mark.asyncio
async def test_interactive_airdrop_preset_excludes_private_users() -> None:
    prompter = FakePrompter(
        select_answers=["airdrop", "dry_run"],
        confirm_answers=[True],
    )

    decision = await build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=2.0,
        force_dry_run=False,
        prompter=prompter,
    )

    assert decision.action == "cleanup"
    assert decision.options is not None
    assert decision.options.categories == frozenset(
        {
            DialogCategory.GROUP,
            DialogCategory.CHANNEL,
            DialogCategory.BOT,
            DialogCategory.DELETED_ACCOUNT,
        }
    )
    assert decision.options.dry_run is True
    assert decision.options.delay_seconds == 2.0


@pytest.mark.asyncio
async def test_interactive_custom_checkbox_picks_selected_categories() -> None:
    prompter = FakePrompter(
        select_answers=["custom", "dry_run"],
        checkbox_answers=[[DialogCategory.GROUP, DialogCategory.BOT]],
        confirm_answers=[False],
    )

    decision = await build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        prompter=prompter,
    )

    assert decision.action == "cleanup"
    assert decision.options is not None
    assert decision.options.categories == frozenset({DialogCategory.GROUP, DialogCategory.BOT})
    assert decision.options.block_bots is False


@pytest.mark.asyncio
async def test_interactive_export_returns_export_decision() -> None:
    prompter = FakePrompter(
        select_answers=["export"],
        text_answers=["dialogs.csv"],
    )

    decision = await build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        prompter=prompter,
    )

    assert decision == InteractiveDecision(action="export", export_path="dialogs.csv")


@pytest.mark.asyncio
@pytest.mark.parametrize("choice_value", ["exit", None])
async def test_interactive_exit_or_ctrl_c_cancels(choice_value: Any) -> None:
    prompter = FakePrompter(select_answers=[choice_value])

    decision = await build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        prompter=prompter,
    )

    assert decision == InteractiveDecision(action="cancel")


@pytest.mark.asyncio
async def test_interactive_force_dry_run_skips_execution_prompt() -> None:
    prompter = FakePrompter(
        select_answers=["all"],
        confirm_answers=[False, False],
    )

    decision = await build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=True,
        prompter=prompter,
    )

    assert decision.action == "cleanup"
    assert decision.options is not None
    assert decision.options.dry_run is True
    assert decision.options.block_bots is False
    assert decision.options.revoke_private is False
