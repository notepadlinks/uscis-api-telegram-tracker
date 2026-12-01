import asyncio
import html
import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pyotp
import requests
from playwright.async_api import async_playwright

CASE_ID = os.getenv("USCIS_CASE_ID", "IOE0000000000").strip()
CASE_CATEGORY = os.getenv("CASE_CATEGORY", "").strip()
API_URL = f"https://my.uscis.gov/account/case-service/api/cases/{CASE_ID}"

PP_START_RAW = os.getenv("PP_START_DATE", "").strip()
PP_START_DATE = date.fromisoformat(PP_START_RAW) if PP_START_RAW else None
PP_BUSINESS_DAYS = int(os.getenv("PP_BUSINESS_DAYS", "15"))

USCIS_EMAIL = os.getenv("USCIS_EMAIL", "")
USCIS_PASSWORD = os.getenv("USCIS_PASSWORD", "")
TOTP_SECRET = os.getenv("TOTP_SECRET", "")

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = str(os.getenv("TELEGRAM_CHAT_ID", "")).strip()

TZ_LOCAL = ZoneInfo(os.getenv("TZ_NAME", "America/Los_Angeles"))
LOCAL_TZ_LABEL = os.getenv("LOCAL_TZ_LABEL", "Local").strip() or "Local"

TZ_SC = ZoneInfo(os.getenv("SERVICE_CENTER_TZ", "America/Chicago"))
SC_TZ_LABEL = os.getenv("SERVICE_CENTER_LABEL", "SC").strip() or "SC"

STATE_FILE = "uscis_state.json"
PROFILE_DIR = "uscis_profile"
BUTTON_TEXT = "🔄 Check now"

QUIET_START_HOUR_SC = 8
QUIET_END_HOUR_SC = 18

CHECK_LOCK = threading.Lock()

MONTHS_EN = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}

EVENT_LABELS = {
    "FTA0": "Initial review / officer queue",
    "IAF": "Case received / form registered",
    "RFE": "Request for Evidence (RFE)",
    "NOID": "Notice of Intent to Deny (NOID)",
    "APPR": "Approved",
    "DENY": "Denied",
}


def nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def observed_fixed_holiday(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def us_federal_holidays(year: int) -> set[date]:
    return {
        observed_fixed_holiday(date(year, 1, 1)),
        nth_weekday_of_month(year, 1, 0, 3),
        nth_weekday_of_month(year, 2, 0, 3),
        last_weekday_of_month(year, 5, 0),
        observed_fixed_holiday(date(year, 6, 19)),
        observed_fixed_holiday(date(year, 7, 4)),
        nth_weekday_of_month(year, 9, 0, 1),
        nth_weekday_of_month(year, 10, 0, 2),
        observed_fixed_holiday(date(year, 11, 11)),
        nth_weekday_of_month(year, 11, 3, 4),
        observed_fixed_holiday(date(year, 12, 25)),
    }


def is_us_business_day(d: date) -> bool:
    if d.weekday() >= 5:
        return False
    return d not in us_federal_holidays(d.year)


def fmt_en_date(d: date) -> str:
    return f"{MONTHS_EN[d.month]} {d.day}, {d.year}"


def get_pp_progress(today_sc: date) -> tuple[str, str] | None:
    if not PP_START_DATE or PP_BUSINESS_DAYS <= 0:
        return None

    cursor = PP_START_DATE
    counted = 0
    while counted < PP_BUSINESS_DAYS:
        cursor += timedelta(days=1)
        if is_us_business_day(cursor):
            counted += 1
    deadline = cursor

    elapsed = 0
    if today_sc > PP_START_DATE:
        step = PP_START_DATE
        while step < today_sc:
            step += timedelta(days=1)
            if is_us_business_day(step):
                elapsed += 1

    deadline_str = fmt_en_date(deadline)
    filled = min(max(elapsed, 0), PP_BUSINESS_DAYS)
    bar = "▰" * filled + "▱" * (PP_BUSINESS_DAYS - filled)

    if elapsed > PP_BUSINESS_DAYS:
        over = elapsed - PP_BUSINESS_DAYS
        label = f"<b>Business day {elapsed}</b> (+{over}d overdue, deadline was <b>{deadline_str}</b>)"
    else:
        label = f"<code>{elapsed} / {PP_BUSINESS_DAYS} business days</code> · deadline <b>{deadline_str}</b>"
    return label, bar


def reply_markup():
    return {
        "keyboard": [[{"text": BUTTON_TEXT}]],
        "resize_keyboard": True,
        "is_persistent": True,
    }


def send_tg(text: str, chat_id: str | None = None, parse_mode: str | None = "HTML"):
    target_chat = chat_id or CHAT_ID
    if not BOT_TOKEN or not target_chat:
        print(text)
        return
    payload = {
        "chat_id": target_chat,
        "text": text,
        "reply_markup": reply_markup(),
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json=payload,
        timeout=20,
    )
    if not r.ok and parse_mode:
        payload.pop("parse_mode", None)
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json=payload,
            timeout=20,
        )


async def fill_first_visible(page, selectors, value):
    for sel in selectors:
        loc = page.locator(sel).first
        if await loc.count() > 0 and await loc.is_visible():
            await loc.fill(value)
            return True
    return False


async def click_first_visible(page, selectors):
    for sel in selectors:
        loc = page.locator(sel).first
        if await loc.count() > 0 and await loc.is_visible():
            await loc.click()
            return True
    return False


async def perform_login(page):
    await page.goto("https://my.uscis.gov/oidc/login", wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(3000)

    if "/account/" in page.url and "login.gov" not in page.url and "login" not in page.url:
        return

    await fill_first_visible(page, [
        "input[type='email']",
        "input[name*='email' i]",
        "input[autocomplete='username']",
        "input[type='text']",
    ], USCIS_EMAIL)

    has_pass = await fill_first_visible(page, [
        "input[type='password']",
        "input[name*='password' i]",
        "input[autocomplete='current-password']",
    ], USCIS_PASSWORD)

    await click_first_visible(page, [
        "button[type='submit']",
        "input[type='submit']",
        "button:has-text('Sign in')",
        "button:has-text('Sign In')",
        "button:has-text('Continue')",
        "button:has-text('Next')",
    ])
    await page.wait_for_timeout(3000)

    if not has_pass:
        await fill_first_visible(page, [
            "input[type='password']",
            "input[name*='password' i]",
            "input[autocomplete='current-password']",
        ], USCIS_PASSWORD)
        await click_first_visible(page, [
            "button[type='submit']",
            "input[type='submit']",
            "button:has-text('Sign in')",
            "button:has-text('Sign In')",
            "button:has-text('Continue')",
        ])
        await page.wait_for_timeout(3000)

    if TOTP_SECRET:
        otp_code = pyotp.TOTP(TOTP_SECRET.replace(" ", "")).now()
        filled_otp = await fill_first_visible(page, [
            "input[autocomplete='one-time-code']",
            "input[name*='code' i]",
            "input[name*='otp' i]",
            "input[inputmode='numeric']",
            "input[type='text']",
        ], otp_code)
        if filled_otp:
            await click_first_visible(page, [
                "button[type='submit']",
                "input[type='submit']",
                "button:has-text('Submit')",
                "button:has-text('Verify')",
                "button:has-text('Continue')",
            ])
            await page.wait_for_timeout(4000)

    await click_first_visible(page, [
        "button:has-text('Continue')",
        "input[type='submit']",
    ])
    await page.wait_for_timeout(3000)


async def _fetch_case_json_async() -> dict:
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            await page.goto("https://my.uscis.gov/", wait_until="domcontentloaded", timeout=60000)
            data = await page.evaluate(
                """async (url) => {
                    const r = await fetch(url, { credentials: 'include' });
                    if (!r.ok) return { __error: r.status };
                    return await r.json();
                }""",
                API_URL,
            )
            if isinstance(data, dict) and data.get("__error"):
                await perform_login(page)
                await page.goto("https://my.uscis.gov/", wait_until="domcontentloaded", timeout=60000)
                data = await page.evaluate(
                    """async (url) => {
                        const r = await fetch(url, { credentials: 'include' });
                        if (!r.ok) return { __error: r.status };
                        return await r.json();
                    }""",
                    API_URL,
                )
            if isinstance(data, dict) and data.get("__error"):
                raise RuntimeError(f"API returned status {data['__error']} even after login")
            return data.get("data", data)
        finally:
            await context.close()


def fetch_case_json() -> dict:
    return asyncio.run(_fetch_case_json_async())


def fmt_dual_dt(dt: datetime) -> str:
    loc = dt.astimezone(TZ_LOCAL)
    sc = dt.astimezone(TZ_SC)
    loc_date = f"{MONTHS_EN[loc.month]} {loc.day}, {loc.year}"
    if loc.date() == sc.date():
        return f"{loc_date}, {loc.strftime('%H:%M')} {LOCAL_TZ_LABEL} ({sc.strftime('%H:%M')} {SC_TZ_LABEL})"
    sc_date = f"{MONTHS_EN[sc.month]} {sc.day}"
    return f"{loc_date}, {loc.strftime('%H:%M')} {LOCAL_TZ_LABEL} ({sc_date}, {sc.strftime('%H:%M')} {SC_TZ_LABEL})"


def fmt_ts(ts: str | None) -> str:
    if not ts:
        return "—"
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return fmt_dual_dt(dt)
    except Exception:
        return ts


def event_desc(code: str) -> str:
    label = EVENT_LABELS.get(code)
    return f"{code} — {label}" if label else code


def deduplicate_events(events: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for ev in events:
        key = (
            str(ev.get("eventCode", "")),
            str(ev.get("eventTimestamp") or ev.get("createdAtTimestamp") or ""),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(ev)
    return unique


def build_diff(prev_d: dict | None, curr_d: dict) -> list[str]:
    if not prev_d:
        return []
    changes = []

    if prev_d.get("updatedAtTimestamp") != curr_d.get("updatedAtTimestamp"):
        changes.append(
            f"🔸 <b>Last touched:</b> <code>{html.escape(fmt_ts(prev_d.get('updatedAtTimestamp')))}</code> ➔ "
            f"<code>{html.escape(fmt_ts(curr_d.get('updatedAtTimestamp')))}</code>"
        )

    prev_events = prev_d.get("events") or []
    curr_events = curr_d.get("events") or []
    prev_ids = {e.get("eventId") for e in prev_events if e.get("eventId")}
    new_events = deduplicate_events([e for e in curr_events if e.get("eventId") not in prev_ids])
    if new_events:
        for ev in new_events:
            code = str(ev.get("eventCode", ""))
            ts = html.escape(fmt_ts(ev.get("eventTimestamp") or ev.get("createdAtTimestamp")))
            changes.append(
                f"🔸 <b>New status:</b> <code>{html.escape(code)}</code> — "
                f"{html.escape(EVENT_LABELS.get(code, code))} (<code>{ts}</code>)"
            )
    elif len(curr_events) != len(prev_events):
        changes.append(f"🔸 <b>Events:</b> <code>{len(prev_events)}</code> ➔ <code>{len(curr_events)}</code>")

    for field, title in [
        ("closed", "Closed"),
        ("actionRequired", "Action required"),
        ("isPremiumProcessed", "Premium Processing"),
    ]:
        if prev_d.get(field) != curr_d.get(field):
            changes.append(f"🔸 <b>{title}:</b> <code>{prev_d.get(field)}</code> ➔ <code>{curr_d.get(field)}</code>")

    for arr_field, title in [
        ("documents", "Documents"),
        ("evidenceRequests", "RFE"),
        ("notices", "Notices"),
    ]:
        p_len = len(prev_d.get(arr_field) or [])
        c_len = len(curr_d.get(arr_field) or [])
        if p_len != c_len:
            changes.append(f"🔸 <b>{title}:</b> <code>{p_len}</code> ➔ <code>{c_len}</code>")

    return changes


def build_summary(d: dict, prev_d: dict | None = None, changed: bool = False, mode: str = "manual", now_str: str = "") -> str:
    receipt = html.escape(str(d.get("receiptNumber", CASE_ID)))
    form_type = html.escape(str(d.get("formType", "Case")))
    category_suffix = f" ({html.escape(CASE_CATEGORY)})" if CASE_CATEGORY else ""

    upd_str = html.escape(fmt_ts(d.get("updatedAtTimestamp") or d.get("updatedAt")))
    events = deduplicate_events(d.get("events") or [])
    latest = events[0] if events else {}
    latest_code = str(latest.get("eventCode", "—"))

    prev_ids = set()
    if prev_d:
        prev_ids = {e.get("eventId") for e in (prev_d.get("events") or []) if e.get("eventId")}

    events_lines = []
    for ev in events[:6]:
        ecode = str(ev.get("eventCode", "—"))
        ets = html.escape(fmt_ts(ev.get("eventTimestamp") or ev.get("createdAtTimestamp")))
        badge = " <code>NEW</code>" if (changed and ev.get("eventId") and ev.get("eventId") not in prev_ids) else ""
        events_lines.append(f"• <code>{ets}</code> — <b>{html.escape(ecode)}</b> ({html.escape(EVENT_LABELS.get(ecode, ecode))}){badge}")
    events_block = "\n".join(events_lines) if events_lines else "• No events"

    docs_cnt = len(d.get("documents") or [])
    rfe_cnt = len(d.get("evidenceRequests") or [])
    notices_cnt = len(d.get("notices") or [])

    source_tag = "On demand" if mode == "manual" else f"{SC_TZ_LABEL} auto-monitor"
    header = "🚨 <b>CASE UPDATE</b>" if changed else "ℹ️ <b>NO CHANGES</b>"
    pp_progress = get_pp_progress(datetime.now(TZ_SC).date())

    lines = [
        header,
        f"<code>{source_tag} • {html.escape(now_str)}</code>",
        "<s>━━━━━━━━━━━━━━━━━━━━</s>",
        "",
    ]

    if changed:
        diff_items = build_diff(prev_d, d)
        if diff_items:
            lines.append("<b>What changed:</b>")
            lines.append("<blockquote>" + "\n".join(diff_items) + "</blockquote>")
            lines.append("")

    lines.append(f"📁 <code>{receipt}</code> · <b>{form_type}{category_suffix}</b>")
    if d.get("isPremiumProcessed") and pp_progress:
        pp_label, pp_bar = pp_progress
        lines.append(f"⏳ <b>PP:</b> {pp_label}")
        lines.append(f"<code>{pp_bar}</code>")

    lines.extend([
        "",
        "<b>Current stage:</b>",
        "<blockquote>"
        f"🏷 <b>{html.escape(event_desc(latest_code))}</b>\n"
        f"🔄 Last touched: <code>{upd_str}</code>\n"
        f"📎 Documents: <code>{docs_cnt}</code> · RFE: <code>{rfe_cnt}</code> · Notices: <code>{notices_cnt}</code>"
        "</blockquote>",
        "",
        "<b>Event history:</b>",
        f"<blockquote expandable>{events_block}</blockquote>",
    ])

    return "\n".join(lines)


def make_fingerprint(d: dict) -> str:
    payload = {
        "updatedAtTimestamp": d.get("updatedAtTimestamp"),
        "closed": d.get("closed"),
        "actionRequired": d.get("actionRequired"),
        "isPremiumProcessed": d.get("isPremiumProcessed"),
        "events": [
            (e.get("eventId"), e.get("eventCode"), e.get("eventTimestamp"))
            for e in (d.get("events") or [])
        ],
        "documents_count": len(d.get("documents") or []),
        "evidenceRequests_count": len(d.get("evidenceRequests") or []),
        "notices_count": len(d.get("notices") or []),
    }
    return json.dumps(payload, sort_keys=True)


def run_check(mode: str = "manual"):
    now_str = fmt_dual_dt(datetime.now(TZ_LOCAL))
    with CHECK_LOCK:
        try:
            d = fetch_case_json()
            fp = make_fingerprint(d)

            prev_fp = None
            prev_d = None
            if os.path.exists(STATE_FILE):
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    prev_fp = saved.get("fingerprint")
                    prev_d = saved.get("last_data")

            changed = prev_fp is not None and fp != prev_fp
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"fingerprint": fp, "last_data": d}, f, ensure_ascii=False, indent=2)

            if mode == "quiet" and not changed:
                print(f"[{now_str}] Quiet check: no changes.")
                return

            msg = build_summary(d, prev_d=prev_d, changed=changed, mode=mode, now_str=now_str)
            send_tg(msg)
        except Exception as e:
            if mode == "quiet":
                print(f"[{now_str}] Quiet check error: {e}")
            else:
                err_text = html.escape(str(e))
                send_tg(f"⚠️ <b>USCIS check error</b> (<code>{html.escape(now_str)}</code>)\n<code>{err_text}</code>")


def telegram_polling_loop():
    if not BOT_TOKEN:
        return
    offset = None
    while True:
        try:
            params = {"timeout": 30}
            if offset is not None:
                params["offset"] = offset
            resp = requests.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
                params=params,
                timeout=40,
            ).json()

            for upd in resp.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or {}
                text = (msg.get("text") or "").strip()
                from_chat = str((msg.get("chat") or {}).get("id", ""))

                if CHAT_ID and from_chat != CHAT_ID:
                    continue

                if text == "/start":
                    send_tg(
                        "🤖 <b>USCIS Monitor active</b>\n"
                        f"• Quiet checks on weekdays: <b>08:00–17:45 {SC_TZ_LABEL}</b> every 15 min (alerts only on changes)\n"
                        f"• Manual check: <b>{BUTTON_TEXT}</b> button",
                        chat_id=from_chat,
                    )
                elif text == BUTTON_TEXT or text == "/check":
                    send_tg("⏳ <i>Checking USCIS status...</i>", chat_id=from_chat)
                    threading.Thread(target=run_check, kwargs={"mode": "manual"}, daemon=True).start()
        except Exception:
            time.sleep(5)


def scheduler_loop():
    last_quiet_slot = None

    while True:
        now_sc = datetime.now(TZ_SC)

        if (
            is_us_business_day(now_sc.date())
            and (
                (QUIET_START_HOUR_SC <= now_sc.hour < QUIET_END_HOUR_SC and now_sc.minute in (0, 15, 30, 45))
                or (now_sc.hour == QUIET_END_HOUR_SC and now_sc.minute == 0)
            )
        ):
            slot = (now_sc.date(), now_sc.hour, now_sc.minute)
            if last_quiet_slot != slot:
                last_quiet_slot = slot
                threading.Thread(target=run_check, kwargs={"mode": "quiet"}, daemon=True).start()

        time.sleep(15)


if __name__ == "__main__":
    import sys
    if "--now" in sys.argv:
        run_check(mode="manual")
    else:
        threading.Thread(target=telegram_polling_loop, daemon=True).start()
        send_tg(
            "🤖 <b>USCIS Monitor updated and started.</b>\n"
            f"• Quiet checks (Mon–Fri): <b>08:00–17:45 {SC_TZ_LABEL}</b> every 15 min (alerts only on changes)\n"
            f"• Manual check: <b>{BUTTON_TEXT}</b> button"
        )
        scheduler_loop()
