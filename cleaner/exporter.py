"""CSV export helper for Telegram dialogs."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable

from cleaner.classifier import is_whitelisted
from cleaner.models import PROTECTED_CATEGORIES, DialogInfo, WhitelistRules

CSV_HEADERS = (
    "dialog_id",
    "entity_id",
    "category",
    "title",
    "username",
    "archived",
    "pinned",
    "protected_status",
)


def export_dialogs_csv(
    dialogs: Iterable[DialogInfo],
    output_path: str | Path,
    whitelist: WhitelistRules | None = None,
) -> Path:
    """Write dialog metadata to a UTF-8-BOM CSV file."""
    rules = whitelist or WhitelistRules()
    target_path = Path(output_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    with target_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(CSV_HEADERS)
        for dlg in dialogs:
            if dlg.category in PROTECTED_CATEGORIES:
                status = "protected"
            elif is_whitelisted(dlg, rules):
                status = "whitelisted"
            else:
                status = "targetable"

            writer.writerow(
                [
                    dlg.dialog_id,
                    dlg.entity_id,
                    dlg.category.value,
                    dlg.title,
                    dlg.username or "",
                    dlg.archived,
                    dlg.pinned,
                    status,
                ]
            )

    return target_path
