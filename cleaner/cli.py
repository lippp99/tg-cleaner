"""Interactive CLI for Telegram Account Cleaner."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence

from cleaner.classifier import load_whitelist, select_targets, summarize_dialogs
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

CATEGORY_LABELS: dict[DialogCategory, str] = {
    DialogCategory.GROUP: "Grup / Supergroup",
    DialogCategory.CHANNEL: "Channel",
    DialogCategory.BOT: "Bot",
    DialogCategory.DELETED_ACCOUNT: "Akun Terhapus",
    DialogCategory.PRIVATE_USER: "DM Pribadi",
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI flags for Telegram Account Cleaner."""
    parser = argparse.ArgumentParser(
        prog="telegram-cleaner",
        description="Bersihkan grup, channel, bot, dan chat Telegram secara otomatis dan aman.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Mode simulasi: hanya tampilkan daftar target tanpa keluar atau menghapus chat.",
    )
    parser.add_argument(
        "--export",
        metavar="FILE",
        default=None,
        help="Simpan daftar seluruh dialog ke file CSV (contoh: --export dialogs.csv).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help="Jeda antar aksi dalam detik untuk menghindari FloodWait (default dari .env atau 1.5).",
    )
    parser.add_argument(
        "--whitelist",
        default="whitelist.txt",
        help="Path ke file whitelist opsional (default: whitelist.txt).",
    )
    parser.add_argument(
        "--env",
        default=".env",
        help="Path ke file .env (default: .env).",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def format_summary(dialogs: Sequence[DialogInfo], whitelist: WhitelistRules) -> str:
    """Format a human-readable Indonesian summary of scanned dialogs."""
    summary = summarize_dialogs(dialogs, whitelist)
    counts = summary["counts"]
    lines = [
        "=== RINGKASAN DIALOG AKUN TELEGRAM ===",
        f"Total dialog ditemukan   : {summary['total']}",
        f"  - Grup / Supergroup    : {counts[DialogCategory.GROUP]}",
        f"  - Channel              : {counts[DialogCategory.CHANNEL]}",
        f"  - Bot                  : {counts[DialogCategory.BOT]}",
        f"  - Akun Terhapus        : {counts[DialogCategory.DELETED_ACCOUNT]}",
        f"  - DM Pribadi           : {counts[DialogCategory.PRIVATE_USER]}",
        f"Termasuk di Archived     : {summary['archived_count']}",
        f"Dilindungi otomatis      : {summary['protected_count']} (Saved Messages & Telegram 777000)",
        f"Masuk whitelist          : {summary['whitelisted_count']}",
    ]
    return "\n".join(lines)


def _ask_yes_no(
    prompt: str,
    *,
    default: bool,
    input_fn: Callable[[str], str],
) -> bool:
    raw = input_fn(prompt).strip().lower()
    if not raw:
        return default
    return raw in {"y", "ya", "yes", "1"}


def _pick_manual_categories(
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
) -> frozenset[DialogCategory] | None:
    output_fn("\nPilih kategori (pisahkan dengan koma, contoh: 1,2,3):")
    for idx, cat in enumerate(DELETABLE_CATEGORIES, start=1):
        output_fn(f"  [{idx}] {CATEGORY_LABELS[cat]}")
    raw = input_fn("Nomor pilihan: ").strip()
    if not raw:
        return None

    chosen: set[DialogCategory] = set()
    for token in raw.split(","):
        part = token.strip()
        if not part.isdigit():
            continue
        index = int(part) - 1
        if 0 <= index < len(DELETABLE_CATEGORIES):
            chosen.add(DELETABLE_CATEGORIES[index])

    return frozenset(chosen) if chosen else None


def build_cleanup_plan_interactive(
    dialogs: Sequence[DialogInfo],
    *,
    whitelist: WhitelistRules,
    default_delay: float,
    force_dry_run: bool = False,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> CleanupOptions | None:
    """Prompt the user to choose cleanup scope, options, and final confirmation."""
    output_fn("\nPilih mode pembersihan:")
    output_fn("  [1] Sapu Semua (Grup, Channel, Bot, Akun Terhapus, DM Pribadi)")
    output_fn("  [2] Sapu Bekas Airdrop (Grup, Channel, Bot, Akun Terhapus — DM Pribadi aman)")
    output_fn("  [3] Pilih Kategori Manual")
    output_fn("  [0] Batal / Keluar")

    choice = input_fn("Pilihan [0-3]: ").strip()
    if choice == "0" or not choice:
        output_fn("Aksi dibatalkan.")
        return None
    if choice == "1":
        selected_categories = frozenset(DELETABLE_CATEGORIES)
    elif choice == "2":
        selected_categories = frozenset(
            {
                DialogCategory.GROUP,
                DialogCategory.CHANNEL,
                DialogCategory.BOT,
                DialogCategory.DELETED_ACCOUNT,
            }
        )
    elif choice == "3":
        picked = _pick_manual_categories(input_fn, output_fn)
        if not picked:
            output_fn("Tidak ada kategori valid yang dipilih. Aksi dibatalkan.")
            return None
        selected_categories = picked
    else:
        output_fn("Pilihan tidak valid. Aksi dibatalkan.")
        return None

    targets = select_targets(dialogs, selected_categories, whitelist)
    if not targets:
        output_fn("\nTidak ada target yang perlu dibersihkan sesuai filter.")
        return None

    block_bots = True
    if DialogCategory.BOT in selected_categories:
        block_bots = _ask_yes_no(
            "Blokir bot sekaligus biar nggak spam lagi? [Y/n]: ",
            default=True,
            input_fn=input_fn,
        )

    revoke_private = False
    if DialogCategory.PRIVATE_USER in selected_categories:
        revoke_private = _ask_yes_no(
            "Hapus chat DM pribadi untuk kedua belah pihak juga (revoke)? [y/N]: ",
            default=False,
            input_fn=input_fn,
        )

    output_fn(f"\nJumlah target yang akan diproses: {len(targets)} dialog.")

    if force_dry_run:
        return CleanupOptions(
            categories=selected_categories,
            block_bots=block_bots,
            revoke_private=revoke_private,
            delay_seconds=default_delay,
            dry_run=True,
        )

    output_fn("\nPilih mode eksekusi:")
    output_fn("  [1] Simulasi (Dry Run - aman, tidak ada yang dihapus)")
    output_fn("  [2] Eksekusi Hapus Permanen")
    mode_choice = input_fn("Mode [1/2]: ").strip()

    if mode_choice == "1":
        dry_run = True
    elif mode_choice == "2":
        confirm = input_fn("Ketik HAPUS untuk konfirmasi penghapusan permanen: ").strip()
        if confirm != "HAPUS":
            output_fn("Konfirmasi tidak sesuai. Aksi dibatalkan. Tidak ada chat yang dihapus.")
            return None
        dry_run = False
    else:
        output_fn("Mode tidak valid. Aksi dibatalkan.")
        return None

    return CleanupOptions(
        categories=selected_categories,
        block_bots=block_bots,
        revoke_private=revoke_private,
        delay_seconds=default_delay,
        dry_run=dry_run,
    )


async def run_app(args: argparse.Namespace) -> int:
    """Connect to Telegram, scan dialogs, and run interactive cleanup."""
    config = load_config(env_path=args.env)
    delay = config.delay_seconds if args.delay is None else args.delay
    if delay < 0:
        raise ConfigError("Nilai --delay tidak boleh negatif.")

    whitelist = load_whitelist(args.whitelist)

    print("Menghubungkan ke Telegram...")
    async with TelethonAdapter(config) as adapter:
        print("Memindai seluruh dialog (termasuk folder Archived)...")
        dialogs = await adapter.fetch_dialogs()

        if args.export:
            exported = export_dialogs_csv(dialogs, args.export, whitelist=whitelist)
            print(f"Daftar dialog berhasil diexport ke: {exported}")

        print()
        print(format_summary(dialogs, whitelist))

        options = build_cleanup_plan_interactive(
            dialogs,
            whitelist=whitelist,
            default_delay=delay,
            force_dry_run=bool(args.dry_run),
        )
        if options is None:
            return 0

        targets = select_targets(dialogs, options.categories, whitelist)
        print(
            f"\nMemulai {'simulasi (dry-run)' if options.dry_run else 'pembersihan'} "
            f"terhadap {len(targets)} dialog..."
        )

        def _on_progress(idx: int, total: int, dlg: DialogInfo, status: str) -> None:
            tag = "[Archived] " if dlg.archived else ""
            print(f"[{idx}/{total}] ({dlg.category.value}) {tag}{dlg.title} -> {status}")

        result = await execute_cleanup(adapter, targets, options, progress_cb=_on_progress)

    print("\n=== HASIL AKHIR ===")
    if options.dry_run:
        print(f"Simulasi selesai: {len(result.skipped_dry_run)} dialog siap diproses (tidak ada yang dihapus).")
    else:
        print(f"Berhasil dibersihkan : {len(result.succeeded)}")
        print(f"Gagal                : {len(result.failed)}")
        if result.interrupted:
            print("Proses dihentikan oleh pengguna (Ctrl+C).")
        if result.failed:
            print("\nDaftar yang gagal:")
            for item in result.failed[:20]:
                print(f"  - {item.dialog.title} ({item.dialog.dialog_id}): {item.reason}")
            if len(result.failed) > 20:
                print(f"  ... dan {len(result.failed) - 20} lainnya.")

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
        print(f"Error konfigurasi: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nDihentikan oleh pengguna.", file=sys.stderr)
        return 130
