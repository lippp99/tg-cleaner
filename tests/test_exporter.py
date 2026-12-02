"""Tests for CSV dialog exporter."""

from __future__ import annotations

import csv
from pathlib import Path

from cleaner.exporter import export_dialogs_csv
from cleaner.models import DialogCategory, DialogInfo, WhitelistRules


def test_export_dialogs_csv_writes_expected_headers_statuses_and_utf8(tmp_path: Path) -> None:
    dialogs = [
        DialogInfo(1, 1, "Saved Messages", None, DialogCategory.SAVED_MESSAGES, False, True),
        DialogInfo(-1001, 1, "Airdrop Finder", "airdropfinder", DialogCategory.CHANNEL, False, False),
        DialogInfo(-1002, 2, "Grup Airdrop 🚀 Indonesia", "spam_id", DialogCategory.GROUP, True, False),
    ]
    whitelist = WhitelistRules(usernames=frozenset({"airdropfinder"}))
    out_file = tmp_path / "dialogs.csv"

    written_path = export_dialogs_csv(dialogs, out_file, whitelist=whitelist)

    assert written_path == out_file
    raw_bytes = out_file.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel on Windows

    with out_file.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))

    assert len(rows) == 3
    assert rows[0]["protected_status"] == "protected"
    assert rows[1]["protected_status"] == "whitelisted"
    assert rows[2]["protected_status"] == "targetable"
    assert rows[2]["title"] == "Grup Airdrop 🚀 Indonesia"
    assert rows[2]["archived"] == "True"
    assert rows[2]["pinned"] == "False"
    assert rows[2]["category"] == "group"
