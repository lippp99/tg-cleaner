"""Tests for Rich + Questionary terminal UI components."""

from __future__ import annotations

from rich.console import Console

from cleaner.models import (
    AccountInfo,
    CleanupFailure,
    CleanupResult,
    DialogCategory,
    DialogInfo,
    WhitelistRules,
)
from cleaner.ui import (
    CleanupDashboard,
    render_header,
    render_result_panel,
    render_summary_table,
)


def _render_to_text(renderable: object) -> str:
    console = Console(record=True, width=100, force_terminal=False)
    console.print(renderable)
    return console.export_text()


def test_render_header_displays_account_delay_whitelist_and_dry_run() -> None:
    account = AccountInfo(user_id=1, display_name="Alip Dev", username="alip99")
    panel = render_header(
        account,
        delay_seconds=1.5,
        whitelist_count=2,
        dry_run=True,
    )
    text = _render_to_text(panel)

    assert "tg-cleaner" in text
    assert "Alip Dev" in text
    assert "@alip99" in text
    assert "1.5s" in text
    assert "2" in text
    assert "DRY-RUN" in text


def test_render_summary_table_displays_all_category_counts() -> None:
    dialogs = [
        DialogInfo(1, 1, "Saved Messages", None, DialogCategory.SAVED_MESSAGES, False, True),
        DialogInfo(777000, 777000, "Telegram", None, DialogCategory.TELEGRAM_OFFICIAL, False, False),
        DialogInfo(-1001, 1, "Group A", None, DialogCategory.GROUP, True, False),
        DialogInfo(-1002, 2, "Channel B", "keepme", DialogCategory.CHANNEL, False, False),
        DialogInfo(301, 301, "Bot C", None, DialogCategory.BOT, False, False),
        DialogInfo(302, 302, "Deleted", None, DialogCategory.DELETED_ACCOUNT, False, False),
        DialogInfo(303, 303, "Friend", None, DialogCategory.PRIVATE_USER, False, False),
    ]
    rules = WhitelistRules(usernames=frozenset({"keepme"}))

    text = _render_to_text(render_summary_table(dialogs, rules))

    assert "Groups" in text
    assert "Channels" in text
    assert "Bots" in text
    assert "Deleted Accounts" in text
    assert "Private DMs" in text
    assert "Archived" in text
    assert "Auto-Protected" in text
    assert "Whitelisted" in text


def test_cleanup_dashboard_tracks_progress_rate_limit_and_rolling_log() -> None:
    dashboard = CleanupDashboard(total=10, dry_run=False, max_log_lines=8)
    d1 = DialogInfo(-1001, 1, "Group 1", None, DialogCategory.GROUP, False, False)
    d2 = DialogInfo(-1002, 2, "Channel Flood", None, DialogCategory.CHANNEL, True, False)

    dashboard.record_rate_limit(2, 10, d2, 42)
    rl_text = _render_to_text(dashboard.render())
    assert "42s" in rl_text
    assert "Channel Flood" in rl_text

    # Next completed item clears the rate-limit banner
    dashboard.record_progress(1, 10, d1, "ok")
    after_text = _render_to_text(dashboard.render())
    assert "42s" not in after_text
    assert "Group 1" in after_text
    assert "OK: 1" in after_text

    # Rolling log never exceeds max_log_lines (8)
    for i in range(2, 12):
        dlg = DialogInfo(i, i, f"Chat {i}", None, DialogCategory.BOT, False, False)
        dashboard.record_progress(min(i, 10), 10, dlg, "ok")
    assert len(dashboard.log_entries) == 8


def test_render_result_panel_handles_live_interrupted_and_dry_run() -> None:
    d_ok = DialogInfo(-1001, 1, "Group 1", None, DialogCategory.GROUP, False, False)
    d_fail = DialogInfo(-1002, 2, "Group Bad", None, DialogCategory.GROUP, False, False)

    live_result = CleanupResult(
        succeeded=[d_ok],
        failed=[CleanupFailure(dialog=d_fail, reason="CHAT_ADMIN_REQUIRED")],
        interrupted=True,
    )
    live_text = _render_to_text(render_result_panel(live_result, dry_run=False))
    assert "1" in live_text
    assert "Group Bad" in live_text
    assert "CHAT_ADMIN_REQUIRED" in live_text
    assert "Ctrl+C" in live_text

    dry_result = CleanupResult(skipped_dry_run=[d_ok, d_fail])
    dry_text = _render_to_text(render_result_panel(dry_result, dry_run=True))
    assert "2" in dry_text
    assert "dry-run" in dry_text.lower()
