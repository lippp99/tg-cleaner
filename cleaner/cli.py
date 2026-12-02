"""Interactive CLI entrypoint and flow orchestration."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from questionary import Choice
from rich.console import Console
from rich.live import Live

from cleaner.classifier import load_whitelist, select_targets
from cleaner.config import ConfigError, load_config
from cleaner.executor import execute_cleanup
from cleaner.exporter import export_dialogs_csv
from cleaner.models import (
    DELETABLE_CATEGORIES,
    CleanupOptions,
    DialogCategory,
    DialogInfo,
    WhitelistRules,
)
from cleaner.telegram_adapter import TelethonAdapter
from cleaner.ui import (
    CATEGORY_DISPLAY_NAMES,
    CleanupDashboard,
    Prompter,
    QuestionaryPrompter,
    render_header,
    render_result_panel,
    render_summary_table,
)


@dataclass(frozen=True)
class InteractiveDecision:
    """Result of the interactive menu flow."""

    action: Literal["cleanup", "export", "cancel"]
    options: CleanupOptions | None = None
    export_path: str | None = None


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI flags for tg-cleaner."""
    parser = argparse.ArgumentParser(
        prog="tg-cleaner",
        description="Clean up Telegram groups, channels, spam bots, and chats automatically.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulation mode: preview targets without leaving or deleting anything.",
    )
    parser.add_argument(
        "--export",
        metavar="FILE",
        default=None,
        help="Export all scanned dialogs to a UTF-8 CSV file (e.g. --export dialogs.csv).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help="Delay between actions in seconds to avoid FloodWait (defaults to .env or 1.5).",
    )
    parser.add_argument(
        "--whitelist",
        default="whitelist.txt",
        help="Path to optional whitelist file (default: whitelist.txt).",
    )
    parser.add_argument(
        "--env",
        default=".env",
        help="Path to .env file (default: .env).",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def format_summary(dialogs: Sequence[DialogInfo], whitelist: WhitelistRules) -> str:
    """Render the summary table to plain text."""
    console = Console(record=True, width=90, force_terminal=False)
    console.print(render_summary_table(dialogs, whitelist))
    return console.export_text()


async def build_cleanup_plan_interactive(
    dialogs: Sequence[DialogInfo],
    *,
    whitelist: WhitelistRules,
    default_delay: float,
    force_dry_run: bool = False,
    prompter: Prompter | None = None,
    console: Console | None = None,
) -> InteractiveDecision:
    """Run the arrow-key interactive menu to configure cleanup or CSV export."""
    active_prompter = prompter or QuestionaryPrompter()
    active_console = console or Console()

    action_choice = await active_prompter.select(
        "What do you want to do?",
        choices=[
            Choice(
                "Wipe Everything (Groups, Channels, Bots, Deleted Accounts, Private DMs)",
                value="all",
            ),
            Choice(
                "Airdrop Clutter Only (Groups, Channels, Bots, Deleted Accounts — keep DMs safe)",
                value="airdrop",
            ),
            Choice(
                "Custom Pick (Choose categories with checkboxes)",
                value="custom",
            ),
            Choice("Export Dialogs to CSV Only", value="export"),
            Choice("Exit", value="exit"),
        ],
    )

    if action_choice in (None, "exit"):
        return InteractiveDecision(action="cancel")

    if action_choice == "export":
        filename = await active_prompter.text("CSV filename:", default="dialogs.csv")
        if filename is None or not filename.strip():
            return InteractiveDecision(action="cancel")
        return InteractiveDecision(action="export", export_path=filename.strip())

    if action_choice == "all":
        selected_categories = frozenset(DELETABLE_CATEGORIES)
    elif action_choice == "airdrop":
        selected_categories = frozenset(
            {
                DialogCategory.GROUP,
                DialogCategory.CHANNEL,
                DialogCategory.BOT,
                DialogCategory.DELETED_ACCOUNT,
            }
        )
    elif action_choice == "custom":
        picked = await active_prompter.checkbox(
            "Select categories to clean:",
            choices=[
                Choice(CATEGORY_DISPLAY_NAMES[cat], value=cat)
                for cat in DELETABLE_CATEGORIES
            ],
        )
        if not picked:
            active_console.print("[yellow]No categories selected. Cancelled.[/yellow]")
            return InteractiveDecision(action="cancel")
        selected_categories = frozenset(picked)
    else:
        return InteractiveDecision(action="cancel")

    targets = select_targets(dialogs, selected_categories, whitelist)
    if not targets:
        active_console.print("[yellow]No matching targets left after whitelist & safety filters.[/yellow]")
        return InteractiveDecision(action="cancel")

    block_bots = True
    if DialogCategory.BOT in selected_categories:
        ans = await active_prompter.confirm(
            "Block bots too so they stop messaging you?",
            default=True,
        )
        if ans is None:
            return InteractiveDecision(action="cancel")
        block_bots = ans

    revoke_private = False
    if DialogCategory.PRIVATE_USER in selected_categories:
        ans = await active_prompter.confirm(
            "Delete Private DMs for both sides (revoke)?",
            default=False,
        )
        if ans is None:
            return InteractiveDecision(action="cancel")
        revoke_private = ans

    active_console.print(f"\n[bold #22d3ee]Target count:[/bold #22d3ee] {len(targets)} dialogs\n")

    if force_dry_run:
        return InteractiveDecision(
            action="cleanup",
            options=CleanupOptions(
                categories=selected_categories,
                block_bots=block_bots,
                revoke_private=revoke_private,
                delay_seconds=default_delay,
                dry_run=True,
            ),
        )

    mode_choice = await active_prompter.select(
        "Execution mode:",
        choices=[
            Choice("Dry-Run Simulation (safe preview, deletes nothing)", value="dry_run"),
            Choice("Execute Permanent Cleanup", value="execute"),
        ],
    )
    if mode_choice is None:
        return InteractiveDecision(action="cancel")

    if mode_choice == "dry_run":
        dry_run = True
    elif mode_choice == "execute":
        confirm = await active_prompter.text(
            "Type DELETE (or HAPUS) to confirm permanent deletion:"
        )
        if confirm is None or confirm.strip() not in {"DELETE", "HAPUS"}:
            active_console.print(
                "[yellow]Confirmation did not match. Cancelled — nothing was deleted.[/yellow]"
            )
            return InteractiveDecision(action="cancel")
        dry_run = False
    else:
        return InteractiveDecision(action="cancel")

    return InteractiveDecision(
        action="cleanup",
        options=CleanupOptions(
            categories=selected_categories,
            block_bots=block_bots,
            revoke_private=revoke_private,
            delay_seconds=default_delay,
            dry_run=dry_run,
        ),
    )


async def run_app(args: argparse.Namespace) -> int:
    """Connect to Telegram, render UI summary, and run cleanup."""
    config = load_config(env_path=args.env)
    delay = config.delay_seconds if args.delay is None else args.delay
    if delay < 0:
        raise ConfigError("Nilai --delay tidak boleh negatif.")

    whitelist = load_whitelist(args.whitelist)
    whitelist_count = len(whitelist.ids) + len(whitelist.usernames) + len(whitelist.keywords)
    console = Console()

    console.print("[dim]Connecting to Telegram...[/dim]")
    async with TelethonAdapter(config) as adapter:
        with console.status("[bold #22d3ee]Scanning dialogs (including Archived)...", spinner="dots"):
            dialogs = await adapter.fetch_dialogs()

        console.print()
        console.print(
            render_header(
                adapter.account_info,
                delay_seconds=delay,
                whitelist_count=whitelist_count,
                dry_run=bool(args.dry_run),
            )
        )
        console.print(render_summary_table(dialogs, whitelist))
        console.print()

        if args.export:
            exported = export_dialogs_csv(dialogs, args.export, whitelist=whitelist)
            console.print(f"[green]✓ Exported dialogs to:[/green] {exported}\n")

        decision = await build_cleanup_plan_interactive(
            dialogs,
            whitelist=whitelist,
            default_delay=delay,
            force_dry_run=bool(args.dry_run),
            console=console,
        )

        if decision.action == "cancel":
            console.print("[dim]Cancelled.[/dim]")
            return 0

        if decision.action == "export" and decision.export_path:
            exported = export_dialogs_csv(dialogs, decision.export_path, whitelist=whitelist)
            console.print(f"[green]✓ Exported dialogs to:[/green] {exported}")
            return 0

        assert decision.options is not None
        options = decision.options
        targets = select_targets(dialogs, options.categories, whitelist)
        dashboard = CleanupDashboard(total=len(targets), dry_run=options.dry_run)

        console.print()
        with Live(dashboard.render(), console=console, refresh_per_second=8) as live:
            def _on_progress(idx: int, total: int, dlg: DialogInfo, status: str) -> None:
                dashboard.record_progress(idx, total, dlg, status)
                live.update(dashboard.render(), refresh=True)

            def _on_rate_limit(idx: int, total: int, dlg: DialogInfo, remaining: int) -> None:
                dashboard.record_rate_limit(idx, total, dlg, remaining)
                live.update(dashboard.render(), refresh=True)

            result = await execute_cleanup(
                adapter,
                targets,
                options,
                progress_cb=_on_progress,
                on_rate_limit=_on_rate_limit,
            )

    console.print()
    console.print(render_result_panel(result, dry_run=options.dry_run))
    return 1 if result.failed and not result.succeeded else 0


def _configure_console_encoding() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    """Synchronous CLI entrypoint."""
    _configure_console_encoding()
    args = parse_args(argv)
    try:
        return asyncio.run(run_app(args))
    except ConfigError as exc:
        Console(stderr=True).print(f"[bold red]Config error:[/bold red] {exc}")
        return 2
    except KeyboardInterrupt:
        Console(stderr=True).print("\n[yellow]Stopped by user.[/yellow]")
        return 130
