"""Dialog classification, whitelist parsing, and target selection."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from cleaner.models import (
    PROTECTED_CATEGORIES,
    DialogCategory,
    DialogInfo,
    WhitelistRules,
)

TELEGRAM_OFFICIAL_ID = 777000


def classify_dialog(dialog: Any, self_id: int | None) -> DialogInfo:
    """Classify a Telethon-like dialog into a normalized DialogInfo."""
    entity = getattr(dialog, "entity", None)
    dialog_id = int(getattr(dialog, "id"))
    entity_id = int(getattr(entity, "id", dialog_id))
    title = (getattr(dialog, "name", None) or "").strip() or "(Tanpa Nama)"
    username_raw = getattr(entity, "username", None)
    username = str(username_raw).strip() if username_raw else None

    is_user = bool(getattr(dialog, "is_user", False))
    is_group = bool(getattr(dialog, "is_group", False))
    is_channel = bool(getattr(dialog, "is_channel", False))
    archived = bool(getattr(dialog, "archived", False))
    pinned = bool(getattr(dialog, "pinned", False))

    is_self = bool(getattr(entity, "is_self", False)) or (
        self_id is not None and (dialog_id == self_id or entity_id == self_id)
    )

    if is_self:
        category = DialogCategory.SAVED_MESSAGES
    elif entity_id == TELEGRAM_OFFICIAL_ID or dialog_id == TELEGRAM_OFFICIAL_ID:
        category = DialogCategory.TELEGRAM_OFFICIAL
    elif is_group:
        # Supergroups in Telegram have both is_channel=True and is_group=True.
        category = DialogCategory.GROUP
    elif is_channel:
        category = DialogCategory.CHANNEL
    elif is_user and bool(getattr(entity, "bot", False)):
        category = DialogCategory.BOT
    elif is_user and bool(getattr(entity, "deleted", False)):
        category = DialogCategory.DELETED_ACCOUNT
    else:
        category = DialogCategory.PRIVATE_USER

    return DialogInfo(
        dialog_id=dialog_id,
        entity_id=entity_id,
        title=title,
        username=username,
        category=category,
        archived=archived,
        pinned=pinned,
        entity=entity,
    )


def _is_int_token(token: str) -> bool:
    if token.startswith("-"):
        return token[1:].isdigit() and len(token) > 1
    return token.isdigit()


def load_whitelist(path: str | Path) -> WhitelistRules:
    """Load optional whitelist rules from a text file."""
    wl_path = Path(path)
    if not wl_path.is_file():
        return WhitelistRules()

    ids: set[str] = set()
    usernames: set[str] = set()
    keywords: list[str] = []

    for raw_line in wl_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if _is_int_token(line):
            ids.add(line)
        elif line.startswith("@") and len(line) > 1:
            usernames.add(line[1:].strip().lower())
        else:
            keywords.append(line.lower())

    return WhitelistRules(
        ids=frozenset(ids),
        usernames=frozenset(usernames),
        keywords=tuple(keywords),
    )


def is_whitelisted(dialog: DialogInfo, rules: WhitelistRules) -> bool:
    """Return True when a dialog matches any whitelist rule."""
    if str(dialog.dialog_id) in rules.ids or str(dialog.entity_id) in rules.ids:
        return True
    if dialog.username and dialog.username.lower() in rules.usernames:
        return True
    title_lower = dialog.title.lower()
    return any(keyword in title_lower for keyword in rules.keywords)


def select_targets(
    dialogs: Iterable[DialogInfo],
    selected_categories: frozenset[DialogCategory],
    whitelist: WhitelistRules | None = None,
) -> list[DialogInfo]:
    """Select cleanup targets while strictly excluding protected and whitelisted dialogs."""
    rules = whitelist or WhitelistRules()
    targets: list[DialogInfo] = []
    for dlg in dialogs:
        if dlg.category in PROTECTED_CATEGORIES:
            continue
        if dlg.category not in selected_categories:
            continue
        if is_whitelisted(dlg, rules):
            continue
        targets.append(dlg)
    return targets


def summarize_dialogs(
    dialogs: Iterable[DialogInfo],
    whitelist: WhitelistRules | None = None,
) -> dict[str, Any]:
    """Compute counts across categories, archived, protected, and whitelisted dialogs."""
    rules = whitelist or WhitelistRules()
    counts: Counter[DialogCategory] = Counter()
    total = 0
    archived_count = 0
    protected_count = 0
    whitelisted_count = 0

    for dlg in dialogs:
        total += 1
        counts[dlg.category] += 1
        if dlg.archived:
            archived_count += 1
        if dlg.category in PROTECTED_CATEGORIES:
            protected_count += 1
        elif is_whitelisted(dlg, rules):
            whitelisted_count += 1

    return {
        "total": total,
        "counts": counts,
        "archived_count": archived_count,
        "protected_count": protected_count,
        "whitelisted_count": whitelisted_count,
    }
