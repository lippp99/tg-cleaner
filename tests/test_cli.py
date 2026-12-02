"""Tests for CLI parsing, summary formatting, and interactive planning."""

from __future__ import annotations

from cleaner.cli import build_cleanup_plan_interactive, format_summary, parse_args
from cleaner.models import DELETABLE_CATEGORIES, DialogCategory, DialogInfo, WhitelistRules


def _sample_dialogs() -> list[DialogInfo]:
    return [
        DialogInfo(1, 1, "Saved Messages", None, DialogCategory.SAVED_MESSAGES, False, True),
        DialogInfo(777000, 777000, "Telegram", None, DialogCategory.TELEGRAM_OFFICIAL, False, False),
        DialogInfo(-1001, 1, "Grup Airdrop", None, DialogCategory.GROUP, True, False),
        DialogInfo(-1002, 2, "Channel Airdrop", None, DialogCategory.CHANNEL, False, False),
        DialogInfo(301, 301, "AirdropBot", "airdrop_bot", DialogCategory.BOT, False, False),
        DialogInfo(302, 302, "Deleted Account", None, DialogCategory.DELETED_ACCOUNT, False, False),
        DialogInfo(303, 303, "Teman Dekat", "teman", DialogCategory.PRIVATE_USER, False, False),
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

    assert "Grup" in summary_text
    assert "Channel" in summary_text
    assert "Bot" in summary_text
    assert "Akun Terhapus" in summary_text
    assert "DM Pribadi" in summary_text
    assert "Archived" in summary_text
    assert "Dilindungi" in summary_text


def test_interactive_choice_1_sapu_semua_requires_hapus_confirmation() -> None:
    dialogs = _sample_dialogs()
    answers = iter(["1", "y", "n", "2", "HAPUS"])
    outputs: list[str] = []

    plan = build_cleanup_plan_interactive(
        dialogs,
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        input_fn=lambda _: next(answers),
        output_fn=outputs.append,
    )

    assert plan is not None
    assert plan.categories == frozenset(DELETABLE_CATEGORIES)
    assert plan.block_bots is True
    assert plan.revoke_private is False
    assert plan.dry_run is False
    assert plan.delay_seconds == 1.5


def test_interactive_wrong_confirmation_cancels_safely() -> None:
    dialogs = _sample_dialogs()
    answers = iter(["1", "y", "n", "2", "batal"])
    outputs: list[str] = []

    plan = build_cleanup_plan_interactive(
        dialogs,
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        input_fn=lambda _: next(answers),
        output_fn=outputs.append,
    )

    assert plan is None
    assert any("dibatalkan" in line.lower() for line in outputs)


def test_interactive_choice_2_sapu_bekas_airdrop_excludes_private_users() -> None:
    dialogs = _sample_dialogs()
    answers = iter(["2", "y", "1"])
    outputs: list[str] = []

    plan = build_cleanup_plan_interactive(
        dialogs,
        whitelist=WhitelistRules(),
        default_delay=2.0,
        force_dry_run=False,
        input_fn=lambda _: next(answers),
        output_fn=outputs.append,
    )

    assert plan is not None
    assert plan.categories == frozenset(
        {
            DialogCategory.GROUP,
            DialogCategory.CHANNEL,
            DialogCategory.BOT,
            DialogCategory.DELETED_ACCOUNT,
        }
    )
    assert plan.dry_run is True
    assert plan.delay_seconds == 2.0


def test_interactive_choice_0_cancels() -> None:
    plan = build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=False,
        input_fn=lambda _: "0",
        output_fn=lambda _: None,
    )
    assert plan is None


def test_interactive_force_dry_run_skips_execution_prompt() -> None:
    answers = iter(["1", "n", "n"])
    plan = build_cleanup_plan_interactive(
        _sample_dialogs(),
        whitelist=WhitelistRules(),
        default_delay=1.5,
        force_dry_run=True,
        input_fn=lambda _: next(answers),
        output_fn=lambda _: None,
    )

    assert plan is not None
    assert plan.dry_run is True
    assert plan.block_bots is False
    assert plan.revoke_private is False
