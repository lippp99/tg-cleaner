"""Tests for dialog classification, whitelist parsing, and target selection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from cleaner.classifier import (
    TELEGRAM_OFFICIAL_ID,
    classify_dialog,
    is_whitelisted,
    load_whitelist,
    select_targets,
    summarize_dialogs,
)
from cleaner.models import DialogCategory, DialogInfo, WhitelistRules


@dataclass
class FakeDialog:
    id: int
    name: str
    entity: SimpleNamespace
    is_user: bool = False
    is_group: bool = False
    is_channel: bool = False
    archived: bool = False
    pinned: bool = False


def test_classify_dialog_saved_messages_by_self_id() -> None:
    dlg = FakeDialog(
        id=99999,
        name="Saved Messages",
        entity=SimpleNamespace(id=99999, is_self=False, bot=False, deleted=False, username="me"),
        is_user=True,
        pinned=True,
    )
    info = classify_dialog(dlg, self_id=99999)
    assert info.category is DialogCategory.SAVED_MESSAGES
    assert info.entity_id == 99999
    assert info.pinned is True


def test_classify_dialog_saved_messages_by_entity_is_self() -> None:
    dlg = FakeDialog(
        id=12345,
        name="Me",
        entity=SimpleNamespace(id=12345, is_self=True, bot=False, deleted=False),
        is_user=True,
    )
    info = classify_dialog(dlg, self_id=None)
    assert info.category is DialogCategory.SAVED_MESSAGES


def test_classify_dialog_telegram_official() -> None:
    dlg = FakeDialog(
        id=TELEGRAM_OFFICIAL_ID,
        name="Telegram",
        entity=SimpleNamespace(id=TELEGRAM_OFFICIAL_ID, is_self=False, bot=False, deleted=False),
        is_user=True,
    )
    info = classify_dialog(dlg, self_id=99999)
    assert info.category is DialogCategory.TELEGRAM_OFFICIAL


def test_classify_dialog_supergroup_is_group_not_channel() -> None:
    dlg = FakeDialog(
        id=-1001122334455,
        name="Airdrop Indo Community 🚀",
        entity=SimpleNamespace(id=1122334455, username="airdrop_indo"),
        is_group=True,
        is_channel=True,
        archived=True,
    )
    info = classify_dialog(dlg, self_id=99999)
    assert info.category is DialogCategory.GROUP
    assert info.archived is True
    assert info.username == "airdrop_indo"


def test_classify_dialog_basic_group() -> None:
    dlg = FakeDialog(
        id=-556677,
        name="Legacy Group",
        entity=SimpleNamespace(id=556677),
        is_group=True,
        is_channel=False,
    )
    info = classify_dialog(dlg, self_id=99999)
    assert info.category is DialogCategory.GROUP
    assert info.username is None


def test_classify_dialog_broadcast_channel() -> None:
    dlg = FakeDialog(
        id=-1009988776655,
        name="Airdrop News",
        entity=SimpleNamespace(id=9988776655, username="AirdropNews"),
        is_group=False,
        is_channel=True,
    )
    info = classify_dialog(dlg, self_id=99999)
    assert info.category is DialogCategory.CHANNEL


def test_classify_dialog_bot_deleted_and_private_user() -> None:
    bot_dlg = FakeDialog(
        id=5001,
        name="ClaimAirdropBot",
        entity=SimpleNamespace(id=5001, is_self=False, bot=True, deleted=False, username="claim_bot"),
        is_user=True,
    )
    deleted_dlg = FakeDialog(
        id=5002,
        name="",
        entity=SimpleNamespace(id=5002, is_self=False, bot=False, deleted=True),
        is_user=True,
    )
    user_dlg = FakeDialog(
        id=5003,
        name="Budi",
        entity=SimpleNamespace(id=5003, is_self=False, bot=False, deleted=False, username="budi"),
        is_user=True,
    )

    assert classify_dialog(bot_dlg, self_id=99999).category is DialogCategory.BOT
    deleted_info = classify_dialog(deleted_dlg, self_id=99999)
    assert deleted_info.category is DialogCategory.DELETED_ACCOUNT
    assert deleted_info.title == "(Tanpa Nama)"
    assert classify_dialog(user_dlg, self_id=99999).category is DialogCategory.PRIVATE_USER


def test_load_whitelist_missing_file_returns_empty(tmp_path: Path) -> None:
    rules = load_whitelist(tmp_path / "does_not_exist.txt")
    assert rules == WhitelistRules()


def test_load_whitelist_parses_ids_usernames_and_keywords(tmp_path: Path) -> None:
    wl_file = tmp_path / "whitelist.txt"
    wl_file.write_text(
        "# Komentar\n"
        "\n"
        "  -1001234567890  \n"
        "987654321\n"
        "@AirdropFinder\n"
        "Keluarga Inti\n",
        encoding="utf-8",
    )

    rules = load_whitelist(wl_file)

    assert rules.ids == frozenset({"-1001234567890", "987654321"})
    assert rules.usernames == frozenset({"airdropfinder"})
    assert rules.keywords == ("keluarga inti",)


def test_is_whitelisted_matches_id_username_and_keyword() -> None:
    rules = WhitelistRules(
        ids=frozenset({"-1001234567890", "777"}),
        usernames=frozenset({"airdropfinder"}),
        keywords=("kantor",),
    )

    by_dialog_id = DialogInfo(-1001234567890, 1234567890, "Random", None, DialogCategory.CHANNEL, False, False)
    by_entity_id = DialogInfo(-100777, 777, "Random", None, DialogCategory.GROUP, False, False)
    by_username = DialogInfo(-1001, 1, "Finder", "AirdropFinder", DialogCategory.CHANNEL, False, False)
    by_keyword = DialogInfo(-1002, 2, "Grup Kantor Pusat", None, DialogCategory.GROUP, False, False)
    not_matched = DialogInfo(-1003, 3, "Spam Airdrop", "spam", DialogCategory.GROUP, False, False)

    assert is_whitelisted(by_dialog_id, rules) is True
    assert is_whitelisted(by_entity_id, rules) is True
    assert is_whitelisted(by_username, rules) is True
    assert is_whitelisted(by_keyword, rules) is True
    assert is_whitelisted(not_matched, rules) is False


def test_select_targets_never_includes_protected_or_whitelisted() -> None:
    saved = DialogInfo(1, 1, "Saved Messages", None, DialogCategory.SAVED_MESSAGES, False, True)
    official = DialogInfo(777000, 777000, "Telegram", None, DialogCategory.TELEGRAM_OFFICIAL, False, False)
    safe_group = DialogInfo(-10010, 10, "Airdrop Finder", "airdropfinder", DialogCategory.GROUP, False, False)
    spam_group = DialogInfo(-10020, 20, "Pump Coin", None, DialogCategory.GROUP, True, False)
    dm = DialogInfo(30, 30, "Teman", None, DialogCategory.PRIVATE_USER, False, False)

    rules = WhitelistRules(usernames=frozenset({"airdropfinder"}))
    all_cats_even_protected = frozenset(DialogCategory)

    targets = select_targets(
        [saved, official, safe_group, spam_group, dm],
        selected_categories=all_cats_even_protected,
        whitelist=rules,
    )

    assert targets == [spam_group, dm]


def test_summarize_dialogs_counts_all_fields() -> None:
    dialogs = [
        DialogInfo(1, 1, "Saved", None, DialogCategory.SAVED_MESSAGES, False, True),
        DialogInfo(777000, 777000, "Telegram", None, DialogCategory.TELEGRAM_OFFICIAL, False, False),
        DialogInfo(-1001, 1, "Grup 1", None, DialogCategory.GROUP, True, False),
        DialogInfo(-1002, 2, "Channel 1", "keepme", DialogCategory.CHANNEL, True, False),
        DialogInfo(5, 5, "Bot 1", None, DialogCategory.BOT, False, False),
        DialogInfo(6, 6, "Deleted", None, DialogCategory.DELETED_ACCOUNT, False, False),
        DialogInfo(7, 7, "User 1", None, DialogCategory.PRIVATE_USER, False, False),
    ]
    rules = WhitelistRules(usernames=frozenset({"keepme"}))

    summary = summarize_dialogs(dialogs, rules)

    assert summary["total"] == 7
    assert summary["archived_count"] == 2
    assert summary["protected_count"] == 2
    assert summary["whitelisted_count"] == 1
    assert summary["counts"][DialogCategory.GROUP] == 1
    assert summary["counts"][DialogCategory.CHANNEL] == 1
    assert summary["counts"][DialogCategory.BOT] == 1
    assert summary["counts"][DialogCategory.DELETED_ACCOUNT] == 1
    assert summary["counts"][DialogCategory.PRIVATE_USER] == 1
