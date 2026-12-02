"""Data models and constants for Telegram account cleanup."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class DialogCategory(str, Enum):
    """Supported Telegram dialog categories."""

    SAVED_MESSAGES = "saved_messages"
    TELEGRAM_OFFICIAL = "telegram_official"
    GROUP = "group"
    CHANNEL = "channel"
    BOT = "bot"
    DELETED_ACCOUNT = "deleted_account"
    PRIVATE_USER = "private_user"


PROTECTED_CATEGORIES: frozenset[DialogCategory] = frozenset(
    {
        DialogCategory.SAVED_MESSAGES,
        DialogCategory.TELEGRAM_OFFICIAL,
    }
)

DELETABLE_CATEGORIES: tuple[DialogCategory, ...] = (
    DialogCategory.GROUP,
    DialogCategory.CHANNEL,
    DialogCategory.BOT,
    DialogCategory.DELETED_ACCOUNT,
    DialogCategory.PRIVATE_USER,
)


@dataclass(frozen=True)
class AccountInfo:
    """Summary of the authenticated Telegram account."""

    user_id: int
    display_name: str
    username: str | None = None
    phone: str | None = None


@dataclass(frozen=True)
class DialogInfo:
    """Normalized representation of a Telegram dialog."""

    dialog_id: int
    entity_id: int
    title: str
    username: str | None
    category: DialogCategory
    archived: bool
    pinned: bool
    entity: Any = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class WhitelistRules:
    """Parsed whitelist rules for IDs, usernames, and title keywords."""

    ids: frozenset[str] = frozenset()
    usernames: frozenset[str] = frozenset()
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class CleanupOptions:
    """Execution parameters for cleanup."""

    categories: frozenset[DialogCategory]
    block_bots: bool = True
    revoke_private: bool = False
    delay_seconds: float = 1.5
    dry_run: bool = False
    max_flood_retries: int = 3


@dataclass(frozen=True)
class CleanupFailure:
    """Represents a single dialog cleanup failure."""

    dialog: DialogInfo
    reason: str


@dataclass
class CleanupResult:
    """Aggregated outcome of a cleanup run."""

    succeeded: list[DialogInfo] = field(default_factory=list)
    skipped_dry_run: list[DialogInfo] = field(default_factory=list)
    failed: list[CleanupFailure] = field(default_factory=list)
    interrupted: bool = False
