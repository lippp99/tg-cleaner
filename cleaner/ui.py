"""Rich + Questionary terminal UI components inspired by modern AI CLIs."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from typing import Any, Protocol

import questionary
from questionary import Choice, Style
from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.table import Table
from rich.text import Text

from cleaner.classifier import summarize_dialogs
from cleaner.models import (
    AccountInfo,
    CleanupResult,
    DialogCategory,
    DialogInfo,
    WhitelistRules,
)

PROMPT_STYLE = Style(
    [
        ("qmark", "fg:#22d3ee bold"),
        ("question", "bold fg:#f8fafc"),
        ("answer", "fg:#4ade80 bold"),
        ("pointer", "fg:#22d3ee bold"),
        ("highlighted", "fg:#22d3ee bold"),
        ("selected", "fg:#4ade80"),
        ("separator", "fg:#64748b"),
        ("instruction", "fg:#94a3b8 italic"),
        ("text", "fg:#e2e8f0"),
    ]
)

CATEGORY_DISPLAY_NAMES: dict[DialogCategory, str] = {
    DialogCategory.GROUP: "Groups",
    DialogCategory.CHANNEL: "Channels",
    DialogCategory.BOT: "Bots",
    DialogCategory.DELETED_ACCOUNT: "Deleted Accounts",
    DialogCategory.PRIVATE_USER: "Private DMs",
}


class Prompter(Protocol):
    """Async prompt abstraction for interactive selection and confirmation."""

    async def select(self, message: str, choices: Sequence[Choice]) -> Any:
        """Prompt the user to pick one option."""

    async def checkbox(self, message: str, choices: Sequence[Choice]) -> list[Any] | None:
        """Prompt the user to toggle multiple options."""

    async def confirm(self, message: str, *, default: bool = False) -> bool | None:
        """Prompt the user for a yes/no confirmation."""

    async def text(self, message: str, *, default: str = "") -> str | None:
        """Prompt the user for free-text input."""


class QuestionaryPrompter:
    """Interactive arrow-key prompter powered by Questionary."""

    async def select(self, message: str, choices: Sequence[Choice]) -> Any:
        return await questionary.select(
            message,
            choices=list(choices),
            style=PROMPT_STYLE,
            qmark="❯",
            instruction="(Use arrow keys)",
        ).ask_async()

    async def checkbox(self, message: str, choices: Sequence[Choice]) -> list[Any] | None:
        return await questionary.checkbox(
            message,
            choices=list(choices),
            style=PROMPT_STYLE,
            qmark="❯",
            instruction="(Space to toggle, Enter to confirm)",
        ).ask_async()

    async def confirm(self, message: str, *, default: bool = False) -> bool | None:
        return await questionary.confirm(
            message,
            default=default,
            style=PROMPT_STYLE,
            qmark="❯",
        ).ask_async()

    async def text(self, message: str, *, default: str = "") -> str | None:
        return await questionary.text(
            message,
            default=default,
            style=PROMPT_STYLE,
            qmark="❯",
        ).ask_async()


def render_header(
    account: AccountInfo | None,
    *,
    delay_seconds: float,
    whitelist_count: int,
    dry_run: bool,
) -> Panel:
    """Render the top session banner panel."""
    if account is None:
        acct_str = "Connected"
    elif account.username:
        acct_str = f"{account.display_name} (@{account.username})"
    else:
        acct_str = account.display_name

    mode_text = Text("DRY-RUN", style="bold black on yellow") if dry_run else Text(
        "LIVE", style="bold #22d3ee"
    )

    line = Text()
    line.append("Account: ", style="dim")
    line.append(acct_str, style="bold white")
    line.append("   |   Delay: ", style="dim")
    line.append(f"{delay_seconds:.1f}s", style="cyan")
    line.append("   |   Whitelist: ", style="dim")
    line.append(str(whitelist_count), style="cyan")
    line.append("   |   Mode: ", style="dim")
    line.append_text(mode_text)

    return Panel(
        line,
        title="[bold #22d3ee]tg-cleaner[/bold #22d3ee] [dim]• Telegram Cleanup CLI[/dim]",
        border_style="#22d3ee",
        box=box.ROUNDED,
        padding=(0, 1),
    )


def render_summary_table(
    dialogs: Sequence[DialogInfo],
    whitelist: WhitelistRules,
) -> Table:
    """Render a clean summary table of scanned dialogs by category."""
    summary = summarize_dialogs(dialogs, whitelist)
    counts = summary["counts"]

    table = Table(
        title=f"Scanned {summary['total']} Dialogs (including Archived)",
        box=box.ROUNDED,
        border_style="#334155",
        header_style="bold #22d3ee",
        show_footer=False,
        expand=False,
        min_width=58,
    )
    table.add_column("Category", style="white", min_width=24)
    table.add_column("Count", justify="right", style="bold white", min_width=8)
    table.add_column("Status", min_width=18)

    for cat in (
        DialogCategory.GROUP,
        DialogCategory.CHANNEL,
        DialogCategory.BOT,
        DialogCategory.DELETED_ACCOUNT,
        DialogCategory.PRIVATE_USER,
    ):
        count = counts[cat]
        status = "[cyan]Targetable[/cyan]" if count > 0 else "[dim]Empty[/dim]"
        table.add_row(CATEGORY_DISPLAY_NAMES[cat], str(count), status)

    table.add_section()
    table.add_row(
        "Archived Folder",
        str(summary["archived_count"]),
        "[dim]Included above[/dim]",
    )
    table.add_row(
        "Auto-Protected",
        str(summary["protected_count"]),
        "[green]Safe (Saved & 777000)[/green]",
    )
    table.add_row(
        "Whitelisted",
        str(summary["whitelisted_count"]),
        "[green]Skipped[/green]" if summary["whitelisted_count"] > 0 else "[dim]None[/dim]",
    )
    return table


class CleanupDashboard:
    """Live progress dashboard with ETA, FloodWait countdown banner, and rolling feed."""

    def __init__(self, total: int, *, dry_run: bool = False, max_log_lines: int = 8) -> None:
        self.total = total
        self.dry_run = dry_run
        self.max_log_lines = max_log_lines
        self.ok_count = 0
        self.fail_count = 0
        self.dry_count = 0
        self.rate_limit_banner: Text | None = None
        self.log_entries: deque[Text] = deque(maxlen=max_log_lines)

        self._progress = Progress(
            SpinnerColumn(style="#22d3ee"),
            TextColumn("[bold #22d3ee]{task.description}"),
            BarColumn(bar_width=32, complete_style="#22d3ee", finished_style="#4ade80"),
            TaskProgressColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
        )
        label = "Simulating" if dry_run else "Cleaning"
        self._task_id = self._progress.add_task(label, total=max(1, total))

    def record_rate_limit(self, idx: int, total: int, dialog: DialogInfo, remaining: int) -> None:
        """Show a live countdown banner when Telegram asks the client to wait."""
        banner = Text()
        banner.append("⏳ Telegram FloodWait: ", style="bold yellow")
        banner.append(f"waiting {remaining}s ", style="bold white")
        banner.append(f"before retrying [{idx}/{total}] {dialog.title}", style="yellow")
        self.rate_limit_banner = banner

    def record_progress(self, idx: int, total: int, dialog: DialogInfo, status: str) -> None:
        """Advance progress bar, clear any FloodWait banner, and append to rolling log."""
        self.rate_limit_banner = None
        self._progress.update(self._task_id, completed=idx)

        entry = Text()
        if status == "ok":
            self.ok_count += 1
            entry.append("✓ ", style="bold #4ade80")
        elif status == "dry-run":
            self.dry_count += 1
            entry.append("• ", style="bold #fbbf24")
        else:
            self.fail_count += 1
            entry.append("✗ ", style="bold #f87171")

        entry.append(f"[{dialog.category.value}] ", style="dim")
        if dialog.archived:
            entry.append("[Archived] ", style="magenta")
        entry.append(dialog.title, style="white")
        if status not in {"ok", "dry-run"}:
            entry.append(f" ({status})", style="red")

        self.log_entries.append(entry)

    def render(self) -> Panel:
        """Build the current Rich Panel renderable for Live display."""
        processed = self.dry_count if self.dry_run else (self.ok_count + self.fail_count)
        remaining = max(0, self.total - processed)

        stats = Text()
        if self.dry_run:
            stats.append(f"Simulated: {self.dry_count}", style="bold yellow")
        else:
            stats.append(f"OK: {self.ok_count}", style="bold #4ade80")
            stats.append("   |   ", style="dim")
            stats.append(f"Failed: {self.fail_count}", style="bold #f87171" if self.fail_count else "dim")
        stats.append("   |   ", style="dim")
        stats.append(f"Remaining: {remaining}", style="cyan")
        stats.append("   (Press Ctrl+C to stop safely)", style="dim")

        parts: list[Any] = [self._progress, stats]
        if self.rate_limit_banner is not None:
            parts.append(self.rate_limit_banner)
        if self.log_entries:
            parts.append(Text(""))
            parts.extend(self.log_entries)

        title = "[bold yellow]Dry-Run Progress[/bold yellow]" if self.dry_run else "[bold #22d3ee]Cleanup Progress[/bold #22d3ee]"
        border = "yellow" if self.rate_limit_banner is not None else "#22d3ee"
        return Panel(
            Group(*parts),
            title=title,
            border_style=border,
            box=box.ROUNDED,
            padding=(0, 1),
        )


def render_result_panel(result: CleanupResult, *, dry_run: bool) -> Panel:
    """Render the final execution or dry-run summary panel."""
    lines: list[Any] = []
    if dry_run:
        lines.append(
            Text(
                f"Simulation complete: {len(result.skipped_dry_run)} dialogs would be processed (nothing was deleted).",
                style="bold yellow",
            )
        )
        return Panel(
            Group(*lines),
            title="[bold yellow]Dry-Run Summary[/bold yellow]",
            border_style="yellow",
            box=box.ROUNDED,
            padding=(0, 1),
        )

    lines.append(Text(f"Cleaned  : {len(result.succeeded)}", style="bold #4ade80"))
    lines.append(
        Text(
            f"Failed   : {len(result.failed)}",
            style="bold #f87171" if result.failed else "dim",
        )
    )
    if result.interrupted:
        lines.append(Text("Stopped cleanly via Ctrl+C. Already-cleaned items remain deleted.", style="yellow"))

    if result.failed:
        lines.append(Text(""))
        lines.append(Text("Failed dialogs:", style="bold red"))
        for item in result.failed[:15]:
            lines.append(Text(f"  • {item.dialog.title} ({item.dialog.dialog_id}): {item.reason}", style="red"))
        if len(result.failed) > 15:
            lines.append(Text(f"  ... and {len(result.failed) - 15} more.", style="dim"))

    border = "yellow" if result.interrupted else ("#4ade80" if not result.failed else "#f87171")
    return Panel(
        Group(*lines),
        title="[bold white]Cleanup Summary[/bold white]",
        border_style=border,
        box=box.ROUNDED,
        padding=(0, 1),
    )
