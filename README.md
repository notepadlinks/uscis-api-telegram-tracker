# USCIS Silent Monitor (Telegram Bot)

A free, self-hosted Python Telegram bot that monitors your USCIS case (`IOE...`, e.g. **I-140 / EB-1A / EB-2 NIW**) directly through the internal `my.uscis.gov` JSON API — catching **"silent touches"** (`updatedAtTimestamp`), internal event codes (`FTA0`, `FTA1`, `IAF`, `RFE`, `APPR`, etc.), document/notice counter updates, and tracking your **15-business-day Premium Processing** clock.

> **Disclaimer:** I vibe-coded this project for my own case tracking and decided to share it for free. Feel free to fork it, rewrite anything, adapt the schedule, or customize it for your own case and workflow!

---

## Features

- **Silent Touch Detection:** Tracks `updatedAtTimestamp` from the internal `my.uscis.gov` API — alerts you even when an officer opens/touches your file without changing the public status code.
- **Internal Event Codes & Diffs:** Shows exact `eventCode` history (`FTA0`, `IAF`, etc.) and highlights exactly what changed between checks.
- **Smart Business-Hours Schedule:** Automatically runs quiet checks every **15 minutes** on US business days (`08:00–18:00 America/Chicago`, excluding weekends and US federal holidays) and sends a Telegram alert **only when something changes**.
- **On-Demand Check:** Tap **`🔄 Check now`** (or send `/check`) in Telegram anytime for an instant full status card.
- **Premium Processing Tracker:** Visual progress bar counting US business days toward the 15-business-day deadline.
- **Persistent Login + 2FA:** Uses Playwright with a persistent Chromium profile and automatic `TOTP` (`pyotp`) login when the session expires.

---

## Project Structure

- `uscis_daily_bot.py` — main bot, scheduler, Playwright API fetcher, and Telegram UI
- `.env.example` — environment variables template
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
2. Configure .envCopy .env.example to .env and fill in your credentials:Bashcp .env.example .env
VariableDescriptionUSCIS_CASE_IDYour USCIS receipt number (e.g. IOE09...)USCIS_EMAILYour my.uscis.gov login emailUSCIS_PASSWORDYour my.uscis.gov passwordTOTP_SECRETBase32 2FA authenticator secret key (optional if 2FA is disabled)TELEGRAM_BOT_TOKENToken from @BotFatherTELEGRAM_CHAT_IDYour personal Telegram numeric chat IDTZ_NAMELocal display timezone (default: America/Los_Angeles)Note: You may also want to adjust PP_START_DATE (your Premium Processing clock start date) at the top of uscis_daily_bot.py.3. Run the botRun a single check right now:Bashset -a && source .env && set +a && ./venv/bin/python uscis_daily_bot.py --now
Run continuously in the background on a VPS:Bashnohup bash -c 'set -a && source .env && set +a && ./venv/bin/python uscis_daily_bot.py' > bot.log 2>&1 &
Customization & ContributingThis was built quickly ("vibe-coded") to solve a real need without paying for third-party trackers. You are completely free to modify, extend, or adapt it to your own case type, service center timezone, or notification preferences. Pull requests and forks are welcome!
