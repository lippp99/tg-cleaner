# tg-cleaner

[![Donate via Saweria](https://img.shields.io/badge/Donate-Saweria-FAAD14?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://saweria.co/Lipp99)

Drowning in hundreds of dead airdrop groups, spammy channels, and sketchy bots on Telegram? Same. Clicking "Leave & Delete" 400 times by hand is pure pain, so **tg-cleaner** automates the whole spring-cleaning process right from your terminal.

It logs into your personal Telegram account via **Telethon** (MTProto), scans every chat you have—including your **Archived** folder—and lets you nuke the clutter safely without touching the important stuff.

## Preview

![tg-cleaner terminal UI preview](assets/ui-preview.png)

---

## What It Does (and Safety Nets)

- **Scans everything, including Archived:** Counts your Groups/Supergroups, Channels, Bots, Deleted Accounts, and Private DMs.
- **Auto-protects essentials:** **Saved Messages** and **Telegram Official (`777000`)** are hardcoded as untouchable so you never lose personal notes or OTP login codes.
- **Optional whitelist (`whitelist.txt`):** Wanna spare a couple of groups, channels, or friends? Drop their ID, `@username`, or title keyword in `whitelist.txt` and the script skips them automatically.
- **Bot blocker:** Optionally blocks bots before deleting their chats so they stop pinging you later.
- **Dry-run simulation (`--dry-run`):** Preview the exact target list and counts without leaving or deleting a single chat.
- **Confirmation gate:** When doing a real wipe, you have to explicitly type `DELETE` (or `HAPUS`) before anything gets touched.
- **Smart `FloodWait` handling:** Sleeps between actions (`1.5s` by default) and automatically pauses + retries if Telegram hits you with a temporary rate limit.
- **CSV export (`--export`):** Dump your entire chat list to a UTF-8 CSV file first if you want a backup or want to grab IDs for your whitelist.

---

## Step-by-Step Tutorial

### 1. Prerequisites
- **Python 3.10+** (tested on Python `3.14.10`)
- A Telegram account
- `git` (optional, or just download the ZIP from GitHub)

### 2. Clone & Install

**Windows (PowerShell):**
```powershell
git clone https://github.com/lippp99/tg-cleaner.git
cd tg-cleaner
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

**macOS / Linux:**
```bash
git clone https://github.com/lippp99/tg-cleaner.git
cd tg-cleaner
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
```

### 3. Grab Your Telegram `API_ID` & `API_HASH`
Since this acts as a personal Telegram client (not a bot), you need API keys from Telegram's developer portal:

1. Go to **https://my.telegram.org** and sign in with your phone number (the login code goes straight to your Telegram app from the official `777000` chat).
2. Click **API development tools**.
3. If you've never created an app before, fill in the quick form:
   - **App title:** anything 5+ chars, e.g. `My Chat Cleaner` *(don't put the word "Telegram" in it)*
   - **Short name:** 5–32 alphanumeric chars, e.g. `mychatcleaner` *(no spaces, no "Telegram")*
   - **URL:** leave blank
   - **Platform:** pick **Desktop**
   - **Description:** optional (e.g. `Personal chat cleanup script`)
4. Hit **Create application**.
   - *Tip:* If `my.telegram.org` throws a generic `ERROR` popup, temporarily turn off your VPN/proxy or adblocker and try again.
5. Copy your **`App api_id`** and **`App api_hash`**.

### 4. Set Up `.env`
Copy `.env.example` into a new `.env` file:

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**macOS / Linux:**
```bash
cp .env.example .env
```

Open `.env` and paste your credentials:
```env
API_ID=12345678
API_HASH=0123456789abcdef0123456789abcdef
SESSION_NAME=telegram_cleaner
DELAY_SECONDS=1.5
```

### 5. (Optional) Add a Whitelist
If there are chats you want to keep safe, edit `whitelist.txt` (one rule per line; lines starting with `#` are ignored):
```text
-1001234567890
@airdropfinder
Family Group
```
You can mix dialog/entity IDs, `@usernames`, and case-insensitive title keywords. Leave it as-is if you want to wipe everything.

### 6. Run a Dry-Run First (Recommended)
Before nuking anything for real, run a simulation and optionally export your chat list to CSV:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\python main.py --dry-run --export dialogs.csv
```

**macOS / Linux:**
```bash
./.venv/bin/python main.py --dry-run --export dialogs.csv
```

**First-time login:** Telethon will ask for:
1. Your phone number in international format (e.g. `+6281234567890`)
2. The OTP code sent to your Telegram app
3. Your 2FA password (only if you have Two-Step Verification enabled)

It saves your login session locally in `telegram_cleaner.session`, so you won't have to log in again next time.

### 7. Run the Real Cleanup
Once you're happy with the summary / CSV, run it without `--dry-run`:

```powershell
.\.venv\Scripts\python main.py
```
*(Or `./.venv/bin/python main.py` on macOS/Linux.)*

You'll get an interactive arrow-key CLI (inspired by modern terminal CLIs):
- **Pick a preset** with `↑`/`↓` + `Enter`:
  - **Wipe Everything** — Groups, Channels, Bots, Deleted Accounts, and Private DMs
  - **Airdrop Clutter Only** — Groups, Channels, Bots, and Deleted Accounts (keeps Private DMs safe)
  - **Custom Pick** — toggle individual categories with `Space`
  - **Export Dialogs to CSV Only** — dump your chat list and exit
- **Choose options** (block bots too, revoke Private DMs for both sides).
- **Preview or execute**: pick **Dry-Run Simulation** or **Execute Permanent Cleanup** (type `DELETE` or `HAPUS` to confirm).

During execution, a live dashboard shows the progress bar, ETA, rolling log feed, and a live second-by-second countdown whenever Telegram triggers a `FloodWait`. You can hit `Ctrl+C` anytime to stop cleanly and still see the final summary.

> **Windows PowerShell tip:** Avoid clicking inside the PowerShell window while it's running — Windows QuickEdit mode pauses terminal output until you press `Enter`.

---

## CLI Options

| Flag | Description | Default |
| :--- | :--- | :--- |
| `--dry-run` | Simulation mode only; never leaves or deletes anything | `False` |
| `--export FILE` | Save all scanned dialogs to a UTF-8 CSV file | `None` |
| `--delay SECONDS` | Override delay between actions in seconds | From `.env` (`1.5`) |
| `--whitelist PATH` | Path to a custom whitelist file | `whitelist.txt` |
| `--env PATH` | Path to a custom `.env` file | `.env` |

---

## Running Tests

The core logic (config validation, dialog classification, whitelist matching, CSV export, `FloodWait` retry loop, and interactive CLI flow) is covered by offline `pytest` unit tests:

```powershell
.\.venv\Scripts\python -m pytest -v
```

---

## Security & Post-Cleanup Tips

- **Never share `.env` or `*.session` files.** Anyone with your `.session` file can access your Telegram account without needing an OTP. Both are already blocked in `.gitignore`.
- Once your account is sparkling clean and you're done using the tool, you can delete `telegram_cleaner.session` locally and/or terminate the session from your phone in **Telegram → Settings → Devices**.

---

## Support / Donate

If **tg-cleaner** saved your fingers from manually leaving 400 dead airdrop groups and bots, feel free to drop a coffee or tip—no pressure at all, totally appreciated!

[![Donate via Saweria](https://img.shields.io/badge/Donate-Saweria-FAAD14?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://saweria.co/Lipp99)

- **Saweria:** https://saweria.co/Lipp99
