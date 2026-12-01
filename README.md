# USCIS Silent Monitor (Telegram Bot)

A free, self-hosted Python Telegram bot that monitors your USCIS case (`IOE...`, e.g. **I-140 / EB-1A / EB-2 NIW**, or other case types) directly through the internal `my.uscis.gov` JSON API — catching **"silent touches"** (`updatedAtTimestamp`), internal event codes (`FTA0`, `FTA1`, `IAF`, `RFE`, `APPR`, etc.), document/notice counter updates, and tracking your **Premium Processing** business-day clock.

> **Disclaimer:** I vibe-coded this project for my own case tracking and decided to share it for free. Feel free to fork it, rewrite anything, adapt the schedule, or customize it for your own case, service center, and workflow!

---

## Features

- **Silent Touch Detection:** Tracks `updatedAtTimestamp` from the internal `my.uscis.gov` API — alerts you even when an officer opens/touches your file without changing the public status code.
- **Internal Event Codes & Diffs:** Shows exact `eventCode` history (`FTA0`, `IAF`, etc.) and highlights exactly what changed between checks.
- **Configurable Timezones & Labels:** Works for any user timezone and any USCIS service center (`NSC`, `TSC`, `VSC`, `CSC`, etc.) via `.env`.
- **Smart Business-Hours Schedule:** Automatically runs quiet checks every **15 minutes** on US business days (`08:00–18:00` in the configured service center timezone, excluding weekends and US federal holidays) and sends a Telegram alert **only when something changes**.
- **On-Demand Check:** Tap **`🔄 Check now`** (or send `/check`) in Telegram anytime for an instant full status card.
- **Premium Processing Tracker:** Optional visual progress bar counting US business days toward your Premium Processing deadline.
- **Persistent Login + 2FA:** Uses Playwright with a persistent Chromium profile and automatic `TOTP` (`pyotp`) login when the session expires.

---

## Project Structure

- `uscis_daily_bot.py` — main bot, scheduler, Playwright API fetcher, and Telegram UI
- `.env.example` — environment variables template
- `.gitignore` — ignored local state, session, and environment files
- `requirements.txt` — Python dependencies

---

## Setup & Installation

### 1. Clone the repository & install dependencies

```bash
git clone [https://github.com/notepadlinks/uscis-api-telegram-tracker.git](https://github.com/notepadlinks/uscis-api-telegram-tracker.git)
cd uscis-api-telegram-tracker

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure `.env`

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

| Variable | Description |
| :--- | :--- |
| `USCIS_CASE_ID` | Your USCIS receipt number (e.g. `IOE09...`) |
| `CASE_CATEGORY` | Optional label shown next to form type (e.g. `EB-1A`, `EB-2 NIW`, or leave empty) |
| `USCIS_EMAIL` | Your `my.uscis.gov` login email |
| `USCIS_PASSWORD` | Your `my.uscis.gov` password |
| `TOTP_SECRET` | Base32 2FA authenticator secret key (optional if 2FA is disabled) |
| `TELEGRAM_BOT_TOKEN` | Token from `@BotFather` |
| `TELEGRAM_CHAT_ID` | Your personal Telegram numeric chat ID |
| `TZ_NAME` | Your local display timezone (default: `America/Los_Angeles`) |
| `LOCAL_TZ_LABEL` | Short label for your local timezone (default: `Local`) |
| `SERVICE_CENTER_TZ` | Service center / schedule timezone (default: `America/Chicago`) |
| `SERVICE_CENTER_LABEL` | Short label for service center / schedule timezone (default: `SC`) |
| `PP_START_DATE` | Optional Premium Processing start date in `YYYY-MM-DD` format (leave empty to hide PP tracker) |
| `PP_BUSINESS_DAYS` | Number of business days for Premium Processing (default: `15`) |

### 3. Run the bot

Run a single check right now:

```bash
set -a && source .env && set +a && ./venv/bin/python uscis_daily_bot.py --now
```

Run continuously in the background on a VPS:

```bash
nohup bash -c 'set -a && source .env && set +a && ./venv/bin/python uscis_daily_bot.py' > bot.log 2>&1 &
```

---

## Customization & Contributing

This was built quickly ("vibe-coded") to solve a real need without paying for third-party trackers. You are completely free to modify, extend, or adapt it to your own case type, service center timezone, or notification preferences. Pull requests and forks are welcome!
