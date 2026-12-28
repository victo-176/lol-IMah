#!/usr/bin/env python3
"""
Anon...☆ SMS BOT – Final Fixed Version
- /start works reliably with error handling
- Premium emoji IDs for WhatsApp (5233354831984353090) and Togo flag (5294097669688415562)
- Number assignment message uses premium emojis in a clean layout
- OTPs delivered to both user DM and groups
- All previous fixes retained   

V8 (this build):
- DM OTP card carries CODE + money in the message body (not only buttons),
  money is resolved before the text is built, and delivery is layered so a
  client that rejects the inline keyboard still receives the code.
- Panel sender fields that are really a shortcode / phone number ("12018906517")
  are sanitised to a real app name instead of leaking into the card header.
- Balance crediting self-heals a missing users row, so an OTP can never be
  received without the credit landing. Every OTP pays exactly the price the
  admin set on its folder (or on that one file); there is no global default
  rate to fall back to, and stock cannot be saved without a price.
- "New Stock Added" broadcast is wired back to the upload flow (admin toggle
  `stock_broadcast_on`, default on) and the admin broadcast has 429 back-off,
  throttling and a real error report.
"""

import base64
import os
import sys
import time
import json
import re
import sqlite3
import threading
import traceback
import logging
import random
import requests
import uuid
import copy
import shutil
import html as html_mod
import hashlib
from datetime import datetime, timedelta
from collections import defaultdict

# All displayed and stored times use Nigeria time (West Africa Time, UTC+1).
os.environ["TZ"] = "Africa/Lagos"
try:
    time.tzset()
except Exception:
    pass

WATERMARK_DEFAULT = "Anon...\u2606"
import telebot
from telebot import types

try:
    import socketio
    SOCKETIO_AVAILABLE = True
except ImportError:
    SOCKETIO_AVAILABLE = False
    logging.warning("SocketIO not installed – OTP monitoring disabled.")

try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except ImportError:
    BS4_AVAILABLE = False

# Panel-format helpers for the admin "Add Panel" wizard: auto-captcha login,
# no-captcha login, REST API (auto-detects augestel_iprn / crapi /
# query_token / bearer_json) and live WebSocket panels. Kept in a standalone
# module so the builders are reusable and self-test (python3 all_formats.py).
try:
    from all_formats import (
        api_auth_headers,
        api_request_params,
        build_api_panel_config,
        build_login_panel_config,
        build_socket_panel_config,
        detect_api_style,
        resolve_signin_url,
        wizard_start,
    )
    ALL_FORMATS_OK = True
except Exception as _e:
    logging.error(f"all_formats missing: {_e}")
    ALL_FORMATS_OK = False

    def _af_missing(*_a, **_kw):
        raise RuntimeError("all_formats missing")

    api_auth_headers = _af_missing
    api_request_params = _af_missing
    build_api_panel_config = _af_missing
    build_login_panel_config = _af_missing
    build_socket_panel_config = _af_missing
    detect_api_style = _af_missing
    wizard_start = _af_missing

    def resolve_signin_url(url, *_a, **_kw):
        # Degraded but harmless: the login URL is already the POST target
        # for most panels, so the wizard can still resolve a step later.
        return url

# =========================== CONFIGURATION ===========================
# Bot token stored base64-encoded to avoid a plain-text token in source.
# Decodes to the bot token; env var BOT_TOKEN overrides it.
_BOT_TOKEN_ENC = "ODk1ODY2OTI2ODpBQUZQMjhuQmtHa1VOOHRCTS1oS1l3WEpVLWEtZkt0WG5Nbw=="
BOT_TOKEN = os.getenv("BOT_TOKEN") or base64.b64decode(_BOT_TOKEN_ENC).decode("utf-8")

# Temp email services - free, no API key required.
# Primary: mail.tm (account+token, full message bodies, reliable)
# Fallback: temp-mail.io (no auth, custom usernames)
MAILTM_BASE = "https://api.mail.tm"
TEMPMAILIO_BASE = "https://api.internal.temp-mail.io/api/v3"
TEMP_EMAIL_POLL_SECONDS = 2  # fast polling
TEMP_EMAIL_FULL_BODY = True  # deliver the complete email body, no OTP extraction
DEFAULT_ADMIN_ID = 8921746989
ADMIN_ID = int(os.getenv("ADMIN_ID", str(DEFAULT_ADMIN_ID)))
EXTRA_ADMINS = []

WSS_URL = "wss://ivasms.qzz.io:2087/livesms?token=eyJpdiI6InlUVmNva1RlSU8vMWZaVm1zTTB1QUE9PSIsInZhbHVlIjoicDZMSXNxWmJGZC81Qy9BbzhBUVR3N0hLTXpiU0xXdDUrZXBmNjd0MmZsS295ZGZ4ay9qcktSQ1p4cDFZVlJTYlQ4dFFBcUo1TzZaMHdEUXZxVy8xTXFKQng4ekoyU0FzL2VkRkhDRkQ2Wkdxc0s2TmpoSi9acGlydi9sN0FhMVJISHQ3TUJOSXNFamNndTlrVWRMeFpLTU83VkZROEtLUGtQbld0aU5JcGRLQ2lPL3dHdzk1ZXlXc3pYMy84VkduU3Z1dmllSlBDQ3RKVElEc215QTBvRVkyVkVHclQ0Z3ExOFVWNFpkb3lMdWpHeDhWTG1yWllUbEgwemtQYTNyL2ROQmZuRlp3M1VDbjc3RWdNK1JKRU5abGRHNFR0d1VWZE13K2tOdjVxSEE0clpWbUxPZDFvaXdJUjhtS3AvTllKY2dDNCs3b0N6QWptck9zN3Z0MDFqaUh0bVFZOUNMdTNITEVKWnMwdHJ3aHc5V29HL2s5OGZqN3NINmg1VEpyTHQwdXllV1NXR2hDZzVKSXpIblJUcUFZVlZ0NDhTNm1aeEhscXlyVVZDRVNlRFQvUngxQmNTL0FiZCtUOVB4SllwVmc4RjBtUDZLZDBKblh6WERjVWFXdk91Vk1aNVJwcGVFTGhxN3QrWmF5VVNRSTZWUG1PTXowNEptTmk1bE16TGZtRWZPZGN6aGUxSk5MWUtsSzJnPT0iLCJtYWMiOiI5YzdiYTE3M2E3OTViMDlmMmU4Yjc1N2FlZmMwNmUzOWU5NDE1ZDIyMWY0Yzk4ZjgzNGU4MDU3Yjg2YzMxZjY3IiwidGFnIjoiIn0%3D&user=81d1d9839bdd2141f706d3cf6ee686ef"
WSS_HEADERS = {
    "Origin": "https://ivasms.com",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://www.ivasms.qzz.io/",
}

ALLOWED_SERVICES = {
    "whatsapp", "facebook", "tiktok", "google", "instagram", "telegram",
    "twitter", "discord", "line", "viber", "skype", "snapchat", "amazon",
    "apple", "microsoft", "linkedin", "uber", "airbnb", "netflix", "spotify",
    "youtube", "github", "pinterest", "paypal", "booking", "tala", "olx",
    "stcpay", "unknown"
}
REFERRAL_REWARD = 0.10
REFERRAL_OTP_THRESHOLD = 3  # referrer earns when an invited user receives this many OTPs
MIN_WITHDRAWAL = 1.0
MAX_WITHDRAWAL = 5.0

def get_min_withdrawal():
    try:
        return float(get_setting('min_withdrawal') or MIN_WITHDRAWAL)
    except (TypeError, ValueError):
        return MIN_WITHDRAWAL

def get_max_withdrawal():
    try:
        v = get_setting('max_withdrawal')
        return float(v) if v else MAX_WITHDRAWAL
    except (TypeError, ValueError):
        return MAX_WITHDRAWAL

_NGN_RATE_CACHE = {"rate": None, "ts": 0}

def _fetch_live_ngn_rate():
    """Fetch live USD->NGN rate from a free API. Cached 30 minutes."""
    import time as _time
    now = _time.time()
    if _NGN_RATE_CACHE["rate"] and now - _NGN_RATE_CACHE["ts"] < 1800:
        return _NGN_RATE_CACHE["rate"]
    for url in ("https://open.er-api.com/v6/latest/USD",
                "https://api.exchangerate-api.com/v4/latest/USD"):
        try:
            r = requests.get(url, timeout=8)
            if r.status_code == 200:
                data = r.json()
                rate = (data.get("rates") or {}).get("NGN")
                if rate and 100 < float(rate) < 10000:
                    _NGN_RATE_CACHE["rate"] = float(rate)
                    _NGN_RATE_CACHE["ts"] = now
                    return float(rate)
        except Exception:
            continue
    return None

def get_ngn_rate():
    # Admin override takes priority if set explicitly
    admin_rate = get_setting('ngn_rate')
    if admin_rate:
        try:
            return float(admin_rate)
        except (TypeError, ValueError):
            pass
    live = _fetch_live_ngn_rate()
    if live:
        return live
    return 1325.98  # fallback
ADMIN_IDS = []
for _aid in (ADMIN_ID, DEFAULT_ADMIN_ID, *EXTRA_ADMINS):
    if _aid not in ADMIN_IDS:
        ADMIN_IDS.append(_aid)
# ======================== PERSISTENT STORAGE ========================
PERSISTENT_DIR = os.environ.get("PERSISTENT_DIR", "/app/data/")
os.makedirs(PERSISTENT_DIR, exist_ok=True)

DB_PATH = os.path.join(PERSISTENT_DIR, "bot.db")

# ======================== THREAD SAFETY & PERSISTENCE ========================
# Thread lock for all SQLite write operations
_db_lock = threading.Lock()

def _persist_db():
    """No-op — SQLite file persists on disk automatically."""
    pass

def _get_conn():
    """Get a SQLite connection with WAL mode for concurrent reads.

    The PRAGMAs are best-effort: switching the journal mode needs a quiet
    database, so under load (or on a synced folder) it can raise
    "database is locked" — that used to kill every caller (and /start with
    it). A connection that is merely slower is always better than no
    connection at all.
    """
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
    except Exception as e:
        logger.warning(f"sqlite pragma skipped: {e}")
    return conn

def get_balance(user_id):
    """Current balance read by column name (never by tuple index)."""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        row = conn.execute("SELECT COALESCE(balance, 0) FROM users WHERE user_id = ?",
                           (user_id,)).fetchone()
        return float(row[0] or 0) if row else 0.0
    finally:
        conn.close()

def debit_user_balance(user_id, amount, reason="debit", note=None):
    """Atomically subtract `amount` from a balance, refusing to go negative.

    Returns (ok, new_balance). The check and the subtraction are one guarded
    UPDATE so two debits racing each other cannot both pass the check.
    """
    try:
        amount = float(amount or 0)
    except (TypeError, ValueError):
        return False, get_balance(user_id)
    if amount < 0:
        return False, get_balance(user_id)
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("UPDATE users SET balance = COALESCE(balance, 0) - ? "
                      "WHERE user_id = ? AND COALESCE(balance, 0) >= ?",
                      (amount, user_id, amount))
            if c.rowcount == 0:
                conn.rollback()
                return False, get_balance(user_id)
            conn.commit()
            row = c.execute("SELECT COALESCE(balance, 0) FROM users WHERE user_id = ?",
                            (user_id,)).fetchone()
            new_bal = float(row[0]) if row else 0.0
            try:
                c.execute(
                    "INSERT INTO balance_ledger "
                    "(user_id, amount, balance_after, reason, number, service, otp, timestamp) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (user_id, -amount, new_bal, reason, None, None, note,
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
            except Exception as ledger_err:
                logger.warning(f"balance ledger write failed: {ledger_err}")
            return True, new_bal
        finally:
            conn.close()

def _apply_balance_credit(conn, user_id, amount, reason, number, service, otp,
                          *, require_ledger=False):
    c = conn.cursor()
    # Every user (admin or not) gets the same credit path. Make sure the
    # row exists first, then update it; both run inside the caller's txn.
    try:
        c.execute("INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0)",
                  (user_id,))
    except Exception as row_err:
        logger.warning(f"user row ensure failed for {user_id}: {row_err}")
    c.execute("UPDATE users SET balance = ROUND(COALESCE(balance, 0) + ?, 6) "
              "WHERE user_id = ?", (amount, user_id))
    if c.rowcount == 0:
        logger.error(f"credit hit 0 rows for user {user_id} - retrying insert")
        c.execute("INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0)",
                  (user_id,))
        c.execute("UPDATE users SET balance = ROUND(COALESCE(balance, 0) + ?, 6) "
                  "WHERE user_id = ?", (amount, user_id))
    row = c.execute("SELECT COALESCE(balance, 0) FROM users WHERE user_id = ?",
                    (user_id,)).fetchone()
    new_bal = float(row[0]) if row else amount
    try:
        c.execute(
            "INSERT INTO balance_ledger "
            "(user_id, amount, balance_after, reason, number, service, otp, timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, amount, new_bal, reason, str(number) if number else None,
             str(service) if service else None, str(otp) if otp else None,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    except Exception as ledger_err:
        if require_ledger:
            raise
        logger.warning(f"balance ledger write failed: {ledger_err}")
    return new_bal


def credit_user_balance(user_id, amount, reason="otp", number=None,
                        service=None, otp=None):
    """Atomically add `amount` to a user's balance and log it to the ledger."""
    try:
        amount = float(amount or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount <= 0:
        # No amount means no credit. There is no global rate to fall back to:
        # every number is paid at the price the admin set on its folder.
        logger.warning(f"credit for {user_id} had no usable amount - skipped")
        return get_balance(user_id)
    # Binary floats accumulate dust over thousands of credits (x.9999999), which
    # then shows on the card and can make a "0.018" balance read as 0.017.
    amount = round(float(amount), 6)
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            new_bal = _apply_balance_credit(
                conn, user_id, amount, reason, number, service, otp)
            conn.commit()
            return new_bal
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


# =========================== LOGGING ===========================
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s")
logger = logging.getLogger(__name__)

# =========================== PREMIUM EMOJI LOADER ===========================
# FIXED: Try persistent dir first, fall back to project root
_EMOJI_CANDIDATES = [os.path.join(PERSISTENT_DIR, "emoji.txt"), "emoji.txt"]
EMOJI_FILE = next((p for p in _EMOJI_CANDIDATES if os.path.isfile(p)), _EMOJI_CANDIDATES[0])

# Hardcoded premium emoji IDs for specific elements
PREMIUM_EMOJI_IDS = {
    "whatsapp": "5233354831984353090",
    "togo": "5294097669688415562",
    # The EARTH id from emoji.txt belongs to a set the client does not render
    # on inline buttons, so the CC button showed a plain earth glyph instead
    # of a premium one. Use the MovingIcons id that premiumize() already gives
    # every raw earth glyph in message bodies, so the button matches the rest
    # of the bot.
    "earth": "5780471598922337683",
    # Add more if needed
}

def load_premium_emojis(path=None):
    """Load premium emoji ids from emoji.txt.

    Without an explicit path every candidate file is merged: the persistent
    copy is read first and the repo copy last, so a repo emoji.txt update
    always wins over an older persisted copy.
    """
    icons, flags = {}, {}
    if path is not None:
        paths = [path]
    else:
        paths = [p for p in dict.fromkeys(_EMOJI_CANDIDATES) if os.path.isfile(p)]
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                content = f.read()
        except Exception:
            continue
        for m in re.finditer(r'(?:"([A-Za-z_][A-Za-z0-9_]*)"|([A-Za-z_][A-Za-z0-9_]*))\s*:\s*"(\d{15,})"', content):
            key = m.group(1) or m.group(2)
            val = m.group(3)
            if re.fullmatch(r"[A-Z]{2}(?:_2)?", key):
                flags[key.split('_')[0]] = val
            else:
                icons[key.lower()] = val
        for val, key in re.findall(r'(\d{15,})\s+-\s+([A-Za-z0-9_]+)', content):
            icons[key.lower()] = val
    return icons, flags

# The OTP group post format (text + inline keyboard) is built by the shared
# dep-free module so every sender — bot.py's three forwarders and
# temp_numbers_panel.py — posts exactly the same layout with the same ids.
try:
    from premium_emoji import (build_otp_group_message, APP_GLYPHS,
                               APP_ICON_ALIASES, ENVELOPE_APPS, COPY_STORE,
                               kb_without_copy as _kb_without_copy)
except Exception as _pe_err:
    logging.error(f"premium_emoji import failed: {_pe_err} — using built-in fallbacks")
    APP_GLYPHS = {"envelope": "✉️", "default": "🔥", "fire": "🔥"}
    APP_ICON_ALIASES = {}
    ENVELOPE_APPS = set()
    COPY_STORE = {}
    def _kb_without_copy(markup, otp=None):
        if not markup:
            return None
        rows = markup.get("inline_keyboard") if isinstance(markup, dict) else None
        if rows is None:
            return None
        out = []
        for row in rows:
            nr = []
            for b in row:
                if not isinstance(b, dict):
                    continue
                nb = {"text": str(b.get("text") or "OK")}
                if b.get("url"):
                    nb["url"] = b["url"]
                else:
                    nb["callback_data"] = str(b.get("callback_data") or (f"copy_{otp}" if otp else "noop"))[:64]
                nr.append(nb)
            if nr:
                out.append(nr)
        return {"inline_keyboard": out} if out else None
    def build_otp_group_message(number, otp, service=None, iso=None, number_link=None, channel_link=None, **kwargs):
        import re as _re
        digits = _re.sub(r"\D", "", str(number or ""))
        # Full number, no masking (same rule as the real card builder).
        disp = ("+" + digits) if digits else str(number or "")
        iso_v = str(iso or "UN").upper()
        svc = str(service or "OTP")
        otp_s = str(otp or "")
        text = f"#{iso_v} 🔥 {disp}"
        rows = []
        if otp_s:
            rows.append([{"text": f"🔥 {svc} | {otp_s}", "copy_text": {"text": otp_s}}])
        link_row = []
        if number_link:
            link_row.append({"text": "NUMBER", "url": number_link})
        if channel_link:
            link_row.append({"text": "CHANNEL", "url": channel_link})
        if link_row:
            rows.append(link_row)
        return text, ({"inline_keyboard": rows} if rows else None)


PREMIUM_ICONS, _flags_loaded = load_premium_emojis()

# Built-in country premium flags (ISO-2 → Telegram custom emoji id)
_DEFAULT_PREMIUM_FLAGS = {
    "AD": "5294215205763434181",
    "AE": "5294314831824835370",
    "AF": "5291937511591925566",
    "AG": "5294005972136647964",
    "AI": "5292186323342350940",
    "AL": "5294202819077756005",
    "AM": "5291978717508164018",
    "AO": "5294516785482062829",
    "AR": "5292208210495689627",
    "AS": "5291994273879709721",
    "AT": "5291975174160145850",
    "AU": "5294444247779399477",
    "AW": "5294007002928798927",
    "AX": "5294077418917616055",
    "AZ": "5294323533428579078",
    "BB": "5294526187165471742",
    "BD": "5291824687096027834",
    "BE": "5291774466043435275",
    "BF": "5294153164960848949",
    "BG": "5294308947719640437",
    "BH": "5294108398516720753",
    "BI": "5294051631933967760",
    "BJ": "5293984969746566866",
    "BN": "5292098293692650297",
    "BO": "5294201479047957700",
    "BR": "5291892229751723900",
    "BS": "5294031587321600012",
    "BT": "5294121983498277263",
    "BW": "5294026179957772585",
    "BY": "5294134426018536120",
    "BZ": "5294171848068584842",
    "CA": "5292290347450259214",
    "CF": "5294210571493724819",
    "CG": "5294035229453865597",
    "CH": "5291791748991835084",
    "CI": "5293991322003200135",
    "CK": "5292098684534675100",
    "CL": "5294231037012888049",
    "CM": "5291997306126626950",
    "CN": "5294068833277990704",
    "CO": "5294010206974397371",
    "CR": "5292063805105263554",
    "CU": "5291963947115631526",
    "CV": "5292203503211535593",
    "CY": "5294062721539526918",
    "CZ": "5294242852467923382",
    "DE": "5292013274815028523",
    "DJ": "5294127214768468283",
    "DK": "5294531860817268837",
    "DM": "5294485513825178032",
    "DO": "5294522197140857947",
    "DZ": "5294048127240655242",
    "EC": "5292083733753517221",
    "EE": "5291951143818123103",
    "EG": "5293992082212409502",
    "ER": "5291922054004625949",
    "ES": "5294513087515216901",
    "ET": "5292245976143124155",
    "EU": "5291992809295861098",
    "FI": "5294049961191690629",
    "FM": "5291838156113470124",
    "FR": "5291817660529533837",
    "GA": "5294321325815389139",
    "GB": "5293993521026453119",
    "GE": "5294349389131697267",
    "GH": "5294347396266873249",
    "GI": "5292055799286224027",
    "GL": "5292014752283774878",
    "GM": "5294399820637688352",
    "GN": "5291892096607739008",
    "GQ": "5292170045416297012",
    "GR": "5291948395039054764",
    "GT": "5294336633078831209",
    "GW": "5294409819321550432",
    "GY": "5292062692708736193",
    "HK": "5292166459118606932",
    "HN": "5291901034434682297",
    "HR": "5291999676948569127",
    "HT": "5292045130587462814",
    "HU": "5294229581018975260",
    "IE": "5294471971793293647",
    "IL": "5294069056616289553",
    "IM": "5294318478252070646",
    "IN": "5291933173674957761",
    "IQ": "5294325010897327367",
    "IR": "5294220170745630736",
    "IS": "5294354358408859664",
    "IT": "5291826830284709120",
    "JE": "5291950280529697493",
    "JM": "5294505107465982830",
    "JO": "5291988613112814801",
    "JP": "5291799063321139445",
    "KE": "5292111852904416801",
    "KG": "5292091954320922577",
    "KH": "5294225191562400452",
    "KI": "5294538934628405146",
    "KM": "5294351381996521508",
    "KP": "5294193812531333564",
    "KR": "5294408281723262763",
    "KW": "5292066437920218075",
    "KZ": "5294227175837290463",
    "LA": "5291981530711746037",
    "LB": "5294193108156699621",
    "LI": "5292048742654957785",
    "LK": "5292102670264328257",
    "LR": "5291793810576137439",
    "LS": "5292040693886247604",
    "LT": "5294343084119708700",
    "LU": "5294423709245787718",
    "LV": "5292236016113966127",
    "LY": "5291858711826946840",
    "MA": "5292108962391414885",
    "MC": "5294378161117614233",
    "MD": "5294158486425325375",
    "MG": "5291991568050312348",
    "MH": "5294180730060954484",
    "MK": "5294023611567332075",
    "ML": "5292086972158858331",
    "MM": "5294254478944393569",
    "MN": "5294316532631883496",
    "MR": "5294429743674840973",
    "MT": "5294532213004588353",
    "MU": "5294127824653797277",
    "MV": "5292004203844097218",
    "MW": "5294241881805312589",
    "MX": "5294535073452809778",
    "MY": "5291858351049696702",
    "MZ": "5294086708931874940",
    "NA": "5292021761670404922",
    "NE": "5291809418487290691",
    "NG": "5294456308047563965",
    "NI": "5294240825243358100",
    "NL": "5291917797692042265",
    "NO": "5291761718580502030",
    "NP": "5294458756178924088",
    "NR": "5294463274484521342",
    "NU": "5294471336138134209",
    "NZ": "5294189019347833274",
    "OM": "5291813666209946812",
    "PA": "5291959935616178405",
    "PE": "5292099427564018941",
    "PG": "5291917995260533077",
    "PH": "5291798075478661634",
    "PK": "5291825606219029010",
    "PL": "5292190970496963836",
    "PR": "5292121516580820347",
    "PS": "5294289826525238172",
    "PT": "5294436555492973610",
    "PY": "5294525611639852679",
    "QA": "5292166360334357676",
    "RO": "5294107724206856227",
    "RS": "5294458584380230360",
    "RU": "5294335323113807278",
    "RW": "5294191265615729158",
    "SA": "5294163983983463099",
    "SB": "5294283890880433237",
    "SC": "5291891186074672309",
    "SD": "5294177148058228060",
    "SE": "5291737091238026321",
    "SG": "5294451304410663668",
    "SI": "5294279359689938006",
    "SK": "5294538440707166931",
    "SL": "5294494314213167952",
    "SM": "5292147350809106831",
    "SN": "5292087023698466689",
    "SO": "5294058817414255960",
    "SR": "5294396668131692138",
    "ST": "5292183188016222701",
    "SV": "5294337307388695687",
    "SY": "5294013428199869487",
    "SZ": "5294312482477724867",
    "TC": "5294320866253884749",
    "TD": "5291780728105753403",
    "TG": "5294097669688415562",
    "TH": "5293994384314882755",
    "TJ": "5294120269806328883",
    "TM": "5294098958178603764",
    "TN": "5294484680601521871",
    "TO": "5294283689016973348",
    "TR": "5293993400767367408",
    "TT": "5294362935458548705",
    "TW": "5294095745543069603",
    "TZ": "5292146096678658977",
    "UA": "5294263837678131580",
    "UG": "5294192317882716626",
    "US": "5294244076533600593",
    "UY": "5291928449210932974",
    "UZ": "5294217645304864345",
    "VE": "5294476442854247878",
    "VI": "5294228039125718124",
    "VN": "5294235963340379688",
    "VU": "5294448585696368047",
    "YE": "5294058972033076492",
    "ZA": "5294325281480266304",
    "ZM": "5294100109229838880",
    "ZW": "5294422158762592930"
}
PREMIUM_FLAGS = dict(_DEFAULT_PREMIUM_FLAGS)
# File-loaded emoji.txt flags win over the built-in defaults.
PREMIUM_FLAGS.update(_flags_loaded or {})
# Toggle for premium emoji – set to False if Telegram keeps rejecting custom emoji
PREMIUM_EMOJI_OK = os.getenv("PREMIUM_EMOJI", "1") == "1"

# ADDED: Startup log for premium emoji status
logger.info(f"Premium emoji: {'ENABLED' if PREMIUM_EMOJI_OK else 'DISABLED'}, icons={len(PREMIUM_ICONS)}, flags={len(PREMIUM_FLAGS)}, file={EMOJI_FILE}")

# Explicit Unicode fallbacks for when premium emoji IDs aren't available.
# Only mapped where a specific visual symbol is needed — no blanket replacements.
UNICODE_FALLBACKS = {
    "stars": "\U0001F451", "star": "\u2B50", "wave": "\U0001F44B",
    "stats": "\U0001F4CA", "lock": "\U0001F510", "top": "\U0001F3C6",
    "chart_up": "\U0001F4C8", "chart_down": "\U0001F4C9",
    "wrench": "\U0001F6E0\uFE0F", "people": "\U0001F465", "users": "\U0001F465",
    "card": "\U0001F4B3", "record": "\U0001F534", "live": "\U0001F7E2",
    "ban": "\U0001F6AB", "cancel": "\u274C", "cross": "\u274C",
    "checkmark": "\u2705", "verified": "\u2705",
    "exclamation": "\u2757", "double_excl": "\u203C\uFE0F",
    "question": "\u2753", "warning_yellow": "\u26A0\uFE0F",
    "warning_red": "\U0001F6A8", "urgent": "\U0001F6A8",
    "breaking": "\U0001F4F0", "announcement": "\U0001F4E2",
    "bell": "\U0001F514", "pin": "\U0001F4CC",
    "dollar": "\U0001F4B5", "euro": "\U0001F4B6",
    "fire": "\U0001F525", "explosion": "\U0001F4A5",
    "secret": "\U0001F512", "flash": "\u26A1",
    "chat": "\U0001F4AC", "support": "\U0001F3A7",
    "headphones": "\U0001F3A7", "admin": "\U0001F6E1\uFE0F",
    "settings": "\u2699\uFE0F", "refresh": "\U0001F504",
    "back": "\u2B05\uFE0F", "link": "\U0001F517",
    "new_badge": "\U0001F195", "strelka_right": "\u27A1\uFE0F",
    "phone": "\U0001F4DE", "earth": "\U0001F30D",
    "calendar": "\U0001F4C5", "withdraw": "\U0001F4B8",
    "referral": "\U0001F91D", "default": "\U0001F4F1",
    "archive": "\U0001F4C2", "hourglass": "\u23F3",
}

# =========================== PREMIUM EMOJI MAPS ===========================
# These live in source (not only in the gitignored emoji.txt) so the IDs ship
# with the repository and survive a fresh deploy.
#
# PREMIUM_NAMED maps a semantic icon name used by pe()/ibtn() to a
# <tg-emoji> id and its plain-unicode fallback.
PREMIUM_NAMED = {
    "dollar": ("\U0001F4B5", "5348469219761626211"),
    "ok":     ("✅", "5352694861990501856"),
    "no":     ("❌", "6267000941547885720"),
    "warn":   ("⚠️", "5336944168944047463"),
    "admin":  ("\U0001F4CA", "5353032893096567467"),
    "user":   ("\U0001F464", "5352861489541714456"),
    "file":   ("\U0001F4C1", "5352721946054268944"),
    "rocket": ("\U0001F680", "5352597830089347330"),
    "graph":  ("\U0001F4CA", "5352877703043258544"),
    "money":  ("\U0001F4B8", "5348469219761626211"),
    "gift":   ("\U0001F381", "5420396762189831222"),
    "msg":    ("\U0001F4AC", "5337302974806922068"),
    "gear":   ("⚙️", "5420155432272438703"),
    "link":   ("\U0001F517", "5420517437885943844"),
    "trash":  ("\U0001F5D1", "5422557736330106570"),
    "upload": ("\U0001F4E4", "5353001161878182134"),
    "world":  ("\U0001F310", "5336972142066047577"),
    "lock":   ("\U0001F510", "5353022963132174959"),
    "phone":  ("\U0001F4F1", "4969841369850840381"),
    "num":    ("\U0001F522", "5352862640592949843"),
    "pin":    ("\U0001F4CD", "5352922460897452503"),
    "star":   ("✨", "5352552689983067014"),
    "hi":     ("\U0001F44B", "5353027129250453493"),
}

# Every plain unicode emoji that should be upgraded to its premium twin in
# outbound message bodies.
GLOBAL_BODY_EMOJIS = {
    "➖": "5870818207383686839", "🚫": "5334807341109908955", "😒": "5334763399299506604",
    "🖥": "5334880948259427772", "🌐": "5334590977837403844", "🌟": "5337102391244263212",
    "🕓": "5336983442125001376", "⌛": "4958503072801228000", "💬": "5337302974806922068",
    "🔐": "5337255927735163754", "🍏": "5337132498965010628", "❔": "5336850036145823599",
    "⚠️": "5336944168944047463", "🔥": "5337267511261960341", "💸": "5348469219761626211",
    "🥚": "5348390922507817684", "👨‍⚖": "5334763399299506604", "🐁": "5348494358205207761",
    "🧻": "5348486915026884464", "⚗": "5346311574221000149", "🛴": "5348075478634766440",
    "📊": "5353032893096567467", "🔢": "5352862640592949843", "👤": "5352861489541714456",
    "📁": "5352721946054268944", "🚀": "5352597830089347330", "💎": "5352838545826420397",
    "📍": "5352922460897452503", "👋": "5353027129250453493", "✅": "5352694861990501856",
    "1️⃣": "5352651766288652742", "2️⃣": "5355186458418257716", "3️⃣": "5352867219028091093",
    "4️⃣": "5352566657216714037", "5️⃣": "5353086880835474989", "6️⃣": "5354859211975071385",
    "7️⃣": "5352859127309707652", "8️⃣": "5352957533600389988", "9️⃣": "5353060913463204207",
    "🔤": "5352727417842606016", "📣": "5352980533150259581", "📤": "5353001161878182134",
    "✨": "5352552689983067014", "🔹": "5352638632278660622", "🎙": "5355102594886833928",
    "💴": "5352985330628730418", "📅": "5352585194295564660", "📴": "5352974971167611327",
    "✏️": "5395444784611480792", "📱": "5337132498965010628", "🔗": "5420517437885943844",
    "❌": "5420130255174145507", "⚙️": "5420155432272438703", "🫂": "5420145051336485498",
    "➕": "5420323438508155202", "🗑": "5422557736330106570", "🎁": "5420396762189831222",
    "➤": "5420618897898381296", "🏢": "5420156334215565595", "💳": "5190899075968441286",
    "📝": "5192739271886282680", "🛡": "5190447043545438788", "🤝": "5192805934073685937",
    "💰": "5190576863226933563", "👀": "5190645917711114179", "🕹": "5193100774988617665",
    "🟢": "5192812028632274956", "🧪": "5190781475468915802", "🎨": "5190751148704833975",
    "📂": "5257969839313526622", "🌍": "5780471598922337683", "📌": "5318986077455795572",
    "📢": "5789428375261023681", "🆔": "5352862640592949843", "📈": "5352877703043258544",
    "🔔": "5352980533150259581", "🏦": "5348469219761626211", "🧾": "5192739271886282680",
    "👨‍⚖️": "5334763399299506604"
}

# Remaining glyphs the bot writes as literal text, paired with the ids that
# already exist in emoji.txt (name in the comment). Lowest priority: these
# never override an operator-supplied id above. Several mail glyphs share one
# envelope id, and each still renders inside its own <tg-emoji> tag.
EXTRA_BODY_EMOJIS = {
    "\U0001F4CB": "5877597667231534929",   # list
    "\U0001F4E8": "5967280668885913944",   # envelope
    "\U0001F4E9": "5967280668885913944",   # envelope
    "\U0001F4E7": "5967280668885913944",   # envelope
    "\U0001F4EA": "5967280668885913944",   # envelope
    "\U0001F4ED": "5967280668885913944",   # envelope
    "\U0001F4DE": "5411604122321302582",   # telefon
    "\U0001F511": "6005570495603282482",   # key
    "\U0001F4E5": "5386367538735104399",   # download
    "\U0001F916": "5931415565955503486",   # bot_ai
    "\U0001F6A8": "5460755126761312667",   # red_flag
    "\U0001F534": "5411225014148014586",   # record
    "\U0001F50D": "5874960879434338403",   # search
    "\U0001F504": "5375338737028841420",   # refresh
    "\U0001F4F8": "5843506780931363129",   # image
    "\U0001F3B5": "5891249688933305846",   # music
    "\U0001F6E0\ufe0f": "5988023995125993550",  # wrench
    "\U0001F512": "5296369303661067030",   # lock
    "\U0001F4F0": "5456140674028019486",   # breaking
    "\U0001F4E1": "5447410659077661506",   # internet
    "\U0001F4DB": "5879770735999717115",   # profile
    "\U0001F4C9": "5447183459602669338",   # chart_down
    "\U0001F4BE": "5877485980901971030",   # data
    "\U0001F4B6": "5409048419211682843",   # dollar
    "\U0001F4AD": "5443038326535759644",   # chat
    "\U0001F4A5": "5276032951342088188",   # explosion
    "\U0001F465": "5942877472163892475",   # people
    "\U0001F195": "5382357040008021292",   # new_badge
    "❗": "5274099962655816924",        # exclamation
    "❓": "5436113877181941026",        # question
    "✍\ufe0f": "5395444784611480792",  # pencil
    "\U0001F4E6": "5967456680940671207",   # archive
    "\u2139\ufe0f": "5323442290708985472",   # info
    "⬅\ufe0f": "5875082500023258804",   # back
    "➡\ufe0f": "5875506366050734240",   # strelka_right
    "✈\ufe0f": "5330237710655306682",   # telegram
    # The shield is already mapped above under its bare form; this VS16 form
    # must match whole so the trailing variation selector is not left outside
    # the tag. Same id on purpose.
    "\U0001F6E1\ufe0f": "5190447043545438788",  # c_shield
}

# Icon names used by ibtn()/rbtn()/pe() that no emoji.txt entry covers, mapped
# to the id of the same picture already used in the body map above.
ICON_ALIASES = {
    "mail": "5967280668885913944",        # envelope  (📧)
    "clipboard": "5877597667231534929",   # list
    "bot": "5931415565955503486",         # bot_ai   (🤖)
    "call": "5411604122321302582",        # telefon  (📞)
    "flag": "5460755126761312667",        # red_flag (🚨)
    "flag_green": "5192812028632274956",  # 🟢
    "clock_alarm": "5879785854284599288",  # info_bw, used as ⏰ elsewhere
}

# Character -> premium id, used to upgrade plain emoji in message bodies.
# Named entries are added first so they win over GLOBAL_BODY_EMOJIS for the
# same character, and the first-named entry wins when two names share one.
PREMIUM_BODY_IDS = {}
for _n, (_c, _i) in PREMIUM_NAMED.items():
    if _c not in PREMIUM_BODY_IDS:
        PREMIUM_BODY_IDS[_c] = _i
UNICODE_FALLBACKS.setdefault("mail", "\U0001F4E7")
UNICODE_FALLBACKS.setdefault("clipboard", "\U0001F4CB")
UNICODE_FALLBACKS.setdefault("bot", "\U0001F916")
UNICODE_FALLBACKS.setdefault("call", "\U0001F4DE")
UNICODE_FALLBACKS.setdefault("flag", "\U0001F6A8")
UNICODE_FALLBACKS.setdefault("flag_green", "\U0001F7E2")
UNICODE_FALLBACKS.setdefault("clock_alarm", "⏰")
for _c, _i in GLOBAL_BODY_EMOJIS.items():
    if _c not in PREMIUM_BODY_IDS:
        PREMIUM_BODY_IDS[_c] = _i
for _c, _i in EXTRA_BODY_EMOJIS.items():
    if _c not in PREMIUM_BODY_IDS:
        PREMIUM_BODY_IDS[_c] = _i
# Country flags from emoji.txt ("NG": "id" entries) become body glyphs too, so
# a flag written anywhere in a message is upgraded, not just flag_icon_id().
for _iso, _fid in PREMIUM_FLAGS.items():
    if isinstance(_iso, str) and len(_iso) == 2 and _iso.isalpha():
        _glyph = "".join(chr(0x1F1E6 + ord(c.upper()) - ord("A")) for c in _iso)
        if _glyph not in PREMIUM_BODY_IDS:
            PREMIUM_BODY_IDS[_glyph] = _fid

# Named ids must also be reachable by name through premium_icon()/pe().
PREMIUM_EMOJI_IDS.update({n: i for n, (_c, i) in PREMIUM_NAMED.items()})
PREMIUM_EMOJI_IDS.update(ICON_ALIASES)
# Keep the degraded (non-premium) glyph in step with the premium one, so a
# client without custom-emoji support still sees the intended symbol.
for _n, (_c, _i) in PREMIUM_NAMED.items():
    UNICODE_FALLBACKS.setdefault(_n, _c)
    UNICODE_FALLBACKS[_n] = _c

# Longest sequences first so multi-codepoint emoji (⚠️, ✏️, 👨‍⚖️) match whole.
_BODY_EMOJI_RE = None
if PREMIUM_BODY_IDS:
    _alts = sorted(PREMIUM_BODY_IDS, key=len, reverse=True)
    _BODY_EMOJI_RE = re.compile(
        "(" + "|".join(re.escape(c) for c in _alts) + ")"
    )

_LOGGED = set()
if _BODY_EMOJI_RE is not None:
    for _n, (_c, _i) in PREMIUM_NAMED.items():
        _g = GLOBAL_BODY_EMOJIS.get(_c)
        if _g and _g != _i:
            _LOGGED.add(f"premium emoji '{_n}' ({_c}): named={_i} overrides global={_g}")
if _LOGGED:
    logger.info("Premium emoji id resolutions: %s", " | ".join(sorted(_LOGGED)))

_TG_EMOJI_ANY = re.compile(r'<tg-emoji emoji-id="\d+">.*?</tg-emoji>', re.S)
# <pre>...</pre> is stashed verbatim by premiumize(): Telegram rejects
# nested entities inside preformatted blocks.
_PRE_BLOCK_RE = re.compile(r"<pre[^>]*>.*?</pre>", re.S | re.I)

_STASH_OPEN = "\ue000"
_STASH_CLOSE = "\ue001"
_HTML_MODES = {"HTML", "HTML_4", "html", "html4"}


def premiumize(text, force=False):
    """Upgrade plain unicode emoji in *text* to their premium <tg-emoji>.

    Idempotent: text already inside a <tg-emoji> tag is stashed and restored
    untouched, so it is never double-wrapped. Multi-codepoint emoji match whole.
    """
    if not PREMIUM_EMOJI_OK or _BODY_EMOJI_RE is None:
        return text
    if not isinstance(text, str) or not text:
        return text
    stash = None
    work = text
    # <pre> blocks are verbatim: Telegram rejects nested entities inside them,
    # so stash the whole block before any emoji upgrade runs.
    if "<pre" in work:
        stash = []
        def _keep_pre(m):
            stash.append(m.group(0))
            return f"{_STASH_OPEN}{len(stash) - 1}{_STASH_CLOSE}"
        work = _PRE_BLOCK_RE.sub(_keep_pre, work)
    if "<tg-emoji" in work:
        stash = stash if stash is not None else []
        def _keep(m):
            stash.append(m.group(0))
            return f"{_STASH_OPEN}{len(stash) - 1}{_STASH_CLOSE}"
        work = _TG_EMOJI_ANY.sub(_keep, work)
    work = _BODY_EMOJI_RE.sub(
        lambda m: f'<tg-emoji emoji-id="{PREMIUM_BODY_IDS[m.group(0)]}">'
                  f'{m.group(0)}</tg-emoji>',
        work,
    )

    # Country flags (regional indicators) → premium
    try:
        def _flag_sub(m):
            uni = m.group(0)
            # decode ISO from regional indicators
            if len(uni) >= 2:
                try:
                    iso = "".join(chr(ord(c) - 0x1F1E6 + 65) for c in uni[:2] if 0x1F1E6 <= ord(c) <= 0x1F1FF)
                    if len(iso) == 2:
                        eid = PREMIUM_FLAGS.get(iso.upper())
                        if eid:
                            return '<tg-emoji emoji-id="%s">%s</tg-emoji>' % (eid, uni)
                except Exception:
                    pass
            return uni
        work = re.sub(r"[\U0001F1E6-\U0001F1FF]{2}", _flag_sub, work)
    except Exception:
        pass

    if stash:
        for i, original in enumerate(stash):
            work = work.replace(f"{_STASH_OPEN}{i}{_STASH_CLOSE}", original)
    return work


def _premiumize_arg(text, kwargs):
    """Premiumize one text value, but only when the send uses HTML parse_mode.

    Injecting <tg-emoji> into a plain-text send would show the tag literally,
    so anything not going out as HTML is left untouched.
    """
    mode = kwargs.get("parse_mode")
    if mode is None or str(mode).upper() not in _HTML_MODES:
        return text
    return premiumize(text)

def _premium_id_for_glyph(glyph):
    """Return the premium id for a raw Unicode glyph, or None."""
    if not isinstance(glyph, str) or not glyph or _BODY_EMOJI_RE is None:
        return None
    m = _BODY_EMOJI_RE.match(glyph)
    return PREMIUM_BODY_IDS.get(m.group(0)) if m else None

UNICODE_FALLBACKS.update({
    "mail": "\U0001F4E7", "minus": "\u2796",
    "england": "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F",
    "scotland": "\U0001F3F4\U000E0067\U000E0062\U000E0073\U000E0063\U000E0074\U000E007F",
    "wales": "\U0001F3F4\U000E0067\U000E0062\U000E0077\U000E006C\U000E0073\U000E007F",
})

def premium_icon(name):
    if not name:
        return None
    n = str(name).strip()
    # Check hardcoded IDs first
    if n.lower() in PREMIUM_EMOJI_IDS:
        return PREMIUM_EMOJI_IDS[n.lower()]
    if n in ICON_ALIASES:
        return ICON_ALIASES[n]
    direct = PREMIUM_FLAGS.get(n) or PREMIUM_ICONS.get(n.lower())
    if direct:
        return direct
    # Last resort: the name's own Unicode glyph may carry a premium id in the
    # body map (e.g. "earth" -> 🌍). Keeps names and glyphs from drifting.
    return _premium_id_for_glyph(UNICODE_FALLBACKS.get(n.lower()) or n)

def pe(name, fallback=None, emoji_id=None):
    """Return a safe <tg-emoji> tag with given ID or fallback.

    If *name* is already a numeric emoji-id string it is used directly.
    Otherwise it is resolved via premium_icon().
    Falls back to UNICODE_FALLBACKS for the matching icon name,
    never strips or re-encodes the text.
    """
    if not PREMIUM_EMOJI_OK:
        return fallback or UNICODE_FALLBACKS.get(str(name).lower(), "•") if name else (fallback or "•")
    eid = emoji_id
    if not eid:
        n_str = str(name).strip() if name else ""
        if n_str and n_str.isdigit():
            eid = n_str
        else:
            eid = premium_icon(name)
    # Resolve the Unicode fallback from the dictionary
    fb = fallback or UNICODE_FALLBACKS.get(str(name).lower(), "•") if name else (fallback or "•")
    if not eid:
        # The resolved glyph itself may be in the premium body map even when the
        # name is not (e.g. pe("minus", "➖") / pe("warning", "⚠️")).
        eid = _premium_id_for_glyph(fb)
    if eid:
        return f'<tg-emoji emoji-id="{eid}">{fb}</tg-emoji>'
    return fb

def flag_icon_id(iso):
    if iso is not None and len(str(iso).strip()) == 2 and str(iso).strip().isalpha():
        return PREMIUM_FLAGS.get(str(iso).strip().upper()) or premium_icon("XX")
    return premium_icon(iso) or premium_icon("XX")

def _norm_app(name):
    """Service label -> emoji.txt key: `Apple Music` -> `apple_music`."""
    return re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")

def app_icon_id(app_name):
    """Premium id for an app/service: the emoji.txt app-icon ids win, then
    the generic maps, then the envelope for unknown/email-style OTPs (the
    reference format uses an envelope there), then fire. Mirrors
    premium_emoji.app_icon_id() with bot's own id maps."""
    key = _norm_app(app_name)
    if not key:
        return premium_icon("fire")
    target = APP_ICON_ALIASES.get(key, key)
    eid = PREMIUM_ICONS.get(key) or PREMIUM_ICONS.get(target)
    if not eid:
        eid = premium_icon(str(app_name).strip())
    if not eid and (key in ENVELOPE_APPS or target in ENVELOPE_APPS):
        eid = ICON_ALIASES.get("mail")
    if not eid:
        eid = premium_icon(target)
    return eid or premium_icon("fire")

def flag_emoji_html(iso):
    """Return the country's flag, as a premium <tg-emoji> when an id exists."""
    glyph = flag_unicode(iso)
    eid = flag_icon_id(iso) if iso else None
    if eid and PREMIUM_EMOJI_OK:
        return f'<tg-emoji emoji-id="{eid}">{glyph}</tg-emoji>'
    return glyph


def flag_unicode(iso):
    """Plain unicode flag for the country ISO code."""
    if iso and len(str(iso)) == 2:
        code = str(iso).upper()
        return "".join(chr(0x1F1E6 + ord(ch) - 65) for ch in code)
    return "\U0001F30D"

def app_emoji_html(app_name):
    """The app's icon as <tg-emoji> when an id exists, else its plain glyph."""
    key = _norm_app(app_name)
    target = APP_ICON_ALIASES.get(key, key)
    if key in ENVELOPE_APPS:
        fb = APP_GLYPHS["envelope"]
    else:
        fb = APP_GLYPHS.get(target) or APP_GLYPHS["default"]
    eid = app_icon_id(app_name)
    if eid and PREMIUM_EMOJI_OK:
        return f'<tg-emoji emoji-id="{eid}">{fb}</tg-emoji>'
    return fb

# =========================== LIVE CHAT STEP HANDLERS ===========================
# =========================== CUSTOM BUTTON HELPERS ===========================
_old_inline_dict = types.InlineKeyboardButton.to_dict
def _new_inline_dict(self):
    d = _old_inline_dict(self)
    for attr in ("style", "icon_custom_emoji_id"):
        val = getattr(self, attr, None)
        if val and attr not in d:
            d[attr] = val
    if getattr(self, "custom_copy_text", None) and not d.get("copy_text"):
        d["copy_text"] = {"text": str(self.custom_copy_text)}
        d.pop("callback_data", None)
    return d
types.InlineKeyboardButton.to_dict = _new_inline_dict

_old_kb_dict = types.KeyboardButton.to_dict
def _new_kb_dict(self):
    d = _old_kb_dict(self)
    for attr in ("style", "icon_custom_emoji_id"):
        val = getattr(self, attr, None)
        if val and attr not in d:
            d[attr] = val
    return d
types.KeyboardButton.to_dict = _new_kb_dict

_BTN_STRIP_RE = re.compile(r'<tg-emoji emoji-id="[^"]*">([^<]*)</tg-emoji>')

def _derive_icon_id(text):
    """Return the premium id for the first emoji in *text* (label glyph)."""
    if not isinstance(text, str) or not text or _BODY_EMOJI_RE is None:
        return None
    stripped = text.lstrip()
    m = _BODY_EMOJI_RE.match(stripped)
    return PREMIUM_BODY_IDS.get(m.group(0)) if m else None

def _btn_text_and_icon(text, icon, icon_id):
    """Strip <tg-emoji> from button text and resolve a premium icon id.

    Buttons cannot render HTML, so the premium tag in a label is replaced by
    its plain glyph and the id is carried on icon_custom_emoji_id instead.
    When no icon is named, one is derived from the label's leading emoji so
    buttons still get a premium icon.

    A leading glyph that is already rendered by the resolved icon is dropped
    from the label: otherwise the button shows the emoji twice (the premium
    icon plus the leftover plain unicode). The glyph is only kept when it is
    the label's entire text, since a button cannot have an empty label.
    """
    if isinstance(text, str):
        text = _BTN_STRIP_RE.sub(r'\1', text)
    if icon_id is None:
        icon_id = premium_icon(icon) or _derive_icon_id(text)
    # The label's own leading glyph is always dropped once an icon is set:
    # matching on id equality left the dup in place whenever the caller's
    # icon name ("phone") mapped to a different id than the label's emoji
    # sent the button out with two glyphs. Never empty the label, though.
    if icon_id and isinstance(text, str) and _BODY_EMOJI_RE is not None:
        lead = text.lstrip()
        m = _BODY_EMOJI_RE.match(lead)
        if m:
            rest = lead[m.end():].lstrip(" \t\u2013\u2014-|\u00b7:")
            if rest:
                text = rest
    return text, icon_id

# Telegram caps callback_data at 64 BYTES. A long folder/user/app value in a
# callback used to make Telegram reject the whole keyboard. Long callbacks are
# stored under a short cb_<hash> token and expanded again on click.
_CALLBACK_STORE = {}

def _safe_callback_data(data):
    raw = str(data).encode("utf-8")
    if len(raw) <= 64:
        return str(data)
    key = hashlib.md5(raw).hexdigest()[:16]
    _CALLBACK_STORE[key] = str(data)
    if len(_CALLBACK_STORE) > 2000:
        for old in list(_CALLBACK_STORE.keys())[:500]:
            _CALLBACK_STORE.pop(old, None)
    return "cb_" + key

def ibtn(text, callback_data=None, url=None, style=None, copy_text_str=None, icon=None, icon_id=None):
    # Fixed: Strip premium emoji HTML tags from button text (buttons don't support HTML)
    text, icon_id = _btn_text_and_icon(text, icon, icon_id)
    if callback_data:
        callback_data = _safe_callback_data(callback_data)
    kwargs = {"text": text}
    if copy_text_str:
        # Fallback path only: if this telebot cannot attach a copy_text
        # button the click still lands somewhere sensible (handled in
        # handle_callback); prefer a caller-supplied callback when given.
        kwargs["callback_data"] = callback_data or "fake_copy_btn"
    else:
        if callback_data:
            kwargs["callback_data"] = callback_data
        if url:
            kwargs["url"] = url
    try:
        copy_btn = types.CopyTextButton(text=str(copy_text_str)) if copy_text_str and hasattr(types, "CopyTextButton") else None
        return types.InlineKeyboardButton(
            text=text, url=url,
            callback_data=None if copy_btn else callback_data,
            copy_text=copy_btn, style=style, icon_custom_emoji_id=icon_id
        )
    except TypeError:
        b = types.InlineKeyboardButton(**kwargs)
        if style:
            b.style = style
        if icon_id:
            b.icon_custom_emoji_id = icon_id
        if copy_text_str:
            b.custom_copy_text = copy_text_str
        return b

def rbtn(text, style=None, icon=None, icon_id=None):
    # Fixed: Strip premium emoji HTML tags from button text
    text, icon_id = _btn_text_and_icon(text, icon, icon_id)
    try:
        return types.KeyboardButton(text=text, style=style, icon_custom_emoji_id=icon_id)
    except TypeError:
        b = types.KeyboardButton(text=text)
        if style:
            b.style = style
        if icon_id:
            b.icon_custom_emoji_id = icon_id
        return b

def raw_btn(text, url=None, callback_data=None, style=None, icon=None):
    b = {"text": text}
    if url:
        b["url"] = url
    if callback_data:
        b["callback_data"] = _safe_callback_data(callback_data)
    if style:
        b["style"] = style
    # Note: icon_custom_emoji_id omitted for raw API calls (no safe wrapper)
    return b

# =========================== DB SETUP ===========================
def init_db():
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            country_code TEXT,
            assigned_number TEXT,
            is_banned INTEGER DEFAULT 0,
            private_combo_country TEXT,
            join_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            balance REAL DEFAULT 0.0,
            remove_cc INTEGER DEFAULT 0
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS combos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            country_code TEXT,
            combo_index INTEGER DEFAULT 1,
            numbers TEXT,
            app_name TEXT DEFAULT 'WhatsApp',
            added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(country_code, combo_index)
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS otp_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT,
            otp TEXT,
            full_message TEXT,
            timestamp TEXT,
            assigned_to INTEGER,
            service TEXT,
            country TEXT,
            panel TEXT
        )''')
        # Migration: add the panel column to otp_logs if the table predates it,
        # so OTPs can be grouped by the panel that delivered them.
        try:
            c.execute("ALTER TABLE otp_logs ADD COLUMN panel TEXT")
        except Exception:
            pass  # column already exists
        c.execute('''CREATE TABLE IF NOT EXISTS referrals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            referrer_id INTEGER NOT NULL,
            referred_id INTEGER NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            reward_claimed INTEGER DEFAULT 1,
            UNIQUE(referred_id)
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            address TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            processed_at TIMESTAMP,
            admin_reason TEXT,
            admin_id INTEGER
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY)''')
        # Temporary (time-limited) admin access granted via /raigo
        c.execute('''CREATE TABLE IF NOT EXISTS temp_admins (
            user_id INTEGER PRIMARY KEY,
            expires_at REAL NOT NULL,
            granted_at REAL
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS methods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            country_code TEXT NOT NULL,
            method_name TEXT NOT NULL,
            solution TEXT,
            added_by INTEGER,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(country_code, method_name)
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS bot_settings (key TEXT PRIMARY KEY, value TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS private_combos (
            user_id INTEGER, country_code TEXT, numbers TEXT,
            PRIMARY KEY (user_id, country_code)
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS force_sub_channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_url TEXT UNIQUE NOT NULL,
            description TEXT DEFAULT '',
            enabled INTEGER DEFAULT 1
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS user_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action TEXT,
            details TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            ip_address TEXT,
            country TEXT
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS response_times (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            endpoint TEXT,
            response_time REAL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS balances (
            user_id INTEGER PRIMARY KEY,
            balance REAL DEFAULT 0.0
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS leaderboard (
            user_id INTEGER PRIMARY KEY,
            name TEXT,
            count INTEGER DEFAULT 0
        )''')
        # Seen OTP hashes table - replaces JSON file storage for deduplication
        c.execute('''CREATE TABLE IF NOT EXISTS seen_otps (
            hash TEXT PRIMARY KEY,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS idx_seen_otps_ts ON seen_otps(timestamp)")

        # Temp email addresses per user (mail.tm / temp-mail.io)
        c.execute('''CREATE TABLE IF NOT EXISTS temp_emails (
            user_id INTEGER,
            email TEXT PRIMARY KEY,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            last_seen_message_id TEXT
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS idx_temp_emails_user ON temp_emails(user_id)")
        c.execute('''CREATE TABLE IF NOT EXISTS temp_email_creds (
            email TEXT PRIMARY KEY,
            service TEXT,
            token TEXT,
            account_id TEXT,
            password TEXT
        )''')

        c.execute('''CREATE TABLE IF NOT EXISTS traffic_rates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            rate_pct REAL DEFAULT 0.0,
            UNIQUE(kind, name)
        )
        ''')
        c.execute('''CREATE TABLE IF NOT EXISTS traffic_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            app_name TEXT,
            country TEXT,
            count INTEGER DEFAULT 1,
            UNIQUE(app_name, country)
        )''')
        # Rolling traffic events: traffic_log stays the lifetime counter, this
        # table keeps the raw hits so the Traffic screen can show only the
        # last hour and age the rest out instead of growing forever.
        c.execute('''CREATE TABLE IF NOT EXISTS traffic_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            app_name TEXT,
            country TEXT,
            ts INTEGER NOT NULL
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS idx_traffic_events_ts ON traffic_events(ts)")
        c.execute('''CREATE TABLE IF NOT EXISTS withdrawal_requests (
            id TEXT PRIMARY KEY,
            user_id INTEGER,
            amount REAL,
            status TEXT,
            payment_method TEXT,
            phone TEXT,
            full_name TEXT,
            address TEXT,
            admin_id INTEGER,
            admin_reason TEXT,
            processed_at TIMESTAMP,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS otp_counts (
            user_id INTEGER PRIMARY KEY,
            count INTEGER DEFAULT 0
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS sms_panels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            url TEXT,
            login_type TEXT DEFAULT 'client',
            username TEXT,
            password TEXT,
            sesskey TEXT DEFAULT '',
            enabled INTEGER DEFAULT 1,
            created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        # FIXED: Add sesskey column if table existed before without it
        try:
            c.execute("ALTER TABLE sms_panels ADD COLUMN sesskey TEXT DEFAULT ''")
        except Exception:
            pass  # Column already exists

        c.execute('''CREATE TABLE IF NOT EXISTS broadcasts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message TEXT,
            sent_by INTEGER,
            sent_count INTEGER DEFAULT 0,
            failed_count INTEGER DEFAULT 0,
            created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS admin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            action TEXT,
            details TEXT,
            created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS group_settings (
            group_id TEXT PRIMARY KEY,
            name TEXT,
            otp_enabled INTEGER DEFAULT 1,
            forward_enabled INTEGER DEFAULT 1,
            created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS number_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            number TEXT,
            country_code TEXT,
            assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            released_at TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS blacklist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            reason TEXT,
            added_by INTEGER,
            created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS bulk_operations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            operation TEXT,
            target_count INTEGER DEFAULT 0,
            success_count INTEGER DEFAULT 0,
            failed_count INTEGER DEFAULT 0,
            details TEXT,
            created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        # Backfill columns on tables restored from older backups.
        # CREATE TABLE IF NOT EXISTS cannot alter an existing table, so a
        # restored DB with an old schema (e.g. users without username/
        # first_name/last_name) breaks every INSERT and /start dies with
        # "no such column". Parse our own CREATE statements above as the
        # single source of truth and add whatever is missing.
        try:
            import inspect as _inspect
            _src = _inspect.getsource(init_db)
            _expected = {}
            for _m in re.finditer(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\(", _src):
                _tbl = _m.group(1)
                _i = _m.end()
                _depth, _j = 1, _i
                while _j < len(_src) and _depth:
                    if _src[_j] == '(':
                        _depth += 1
                    elif _src[_j] == ')':
                        _depth -= 1
                    _j += 1
                _parts, _buf, _d = [], "", 0
                for _ch in _src[_i:_j - 1]:
                    if _ch == '(':
                        _d += 1
                    elif _ch == ')':
                        _d -= 1
                    if _ch == ',' and _d == 0:
                        _parts.append(_buf)
                        _buf = ""
                    else:
                        _buf += _ch
                _parts.append(_buf)
                for _p in _parts:
                    _p = _p.strip()
                    if not _p:
                        continue
                    _name = _p.split()[0].strip('`"[]')
                    if _name.upper() in ("PRIMARY", "UNIQUE", "CHECK", "FOREIGN", "CONSTRAINT"):
                        continue  # table-level constraint, not a column
                    _expected.setdefault(_tbl, {})[_name] = _p
            for _tbl, _cols in _expected.items():
                _have = {r[1] for r in c.execute(f"PRAGMA table_info({_tbl})")}
                if not _have:
                    continue  # table did not exist — the CREATE above made it complete
                for _name, _decl in _cols.items():
                    if _name not in _have:
                        try:
                            c.execute(f"ALTER TABLE {_tbl} ADD COLUMN {_decl}")
                            logger.info(f"Schema backfill: added {_tbl}.{_name}")
                        except Exception:
                            pass  # e.g. a constraint column ALTER cannot add
        except Exception as e:
            logger.warning(f"Schema backfill skipped: {e}")

        # Default/owner admins always persist, including after a DB restore.
        for _admin_id in ADMIN_IDS:
            c.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (_admin_id,))
        c.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (DEFAULT_ADMIN_ID,))
        c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('force_sub_enabled', '0')")
        c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('otp_groups', '[]')")
        c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('watermark', ?)",
                  (WATERMARK_DEFAULT,))
        # Move the old default watermark over to the new one.
        c.execute("UPDATE bot_settings SET value=? WHERE key='watermark' "
                  "AND (value IS NULL OR TRIM(value)='' OR value='MATRIXX PREMIUM')",
                  (WATERMARK_DEFAULT,))
        c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('support_link', 'https://t.me/Jibohu1')")
        c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('cooldown', '60')")
        c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('num_per_request', '1')")
        # OTP card format knobs (Admin Panel -> OTP Card)
        for _k, _v in (
            ('otp_card_on', '1'),
            ('otp_card_header', 'Matrixx'),
            ('otp_card_lang', 'EN'),
            ('otp_card_show_app', '1'),
            ('otp_card_show_number', '1'),
            ('otp_card_show_time', '1'),
            ('otp_card_mask', 'none'),
            ('otp_card_copy', '1'),
            ('otp_card_money', '1'),
            ('otp_card_full_sms', '1'),
            ('otp_card_box_premium', '0'),
            ('otp_card_botlink', '0'),
            ('traffic_window_minutes', '60'),
            # Dedupe stops a re-polled OTP from paying twice. Every OTP is
            # paid at the price set on its folder/file. Service filter ships
            # OFF so real traffic is never dropped silently.
            ('credit_dedupe', '1'),
            ('credit_dedupe_seconds', '90'),
            # A message with no code is still a delivered SMS, so it pays at
            # the same folder/file rate unless the admin switches this off.
            ('credit_no_code', '1'),
            ('otp_group_autodelete', '0'),
            ('service_filter_on', '0'),
        ):
            c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES (?, ?)", (_k, _v))
        # OTP group posts are kept forever now: clear the old 300s default.
        c.execute("UPDATE bot_settings SET value='0' WHERE key='otp_group_autodelete' "
                  "AND TRIM(COALESCE(value, ''))='300'")
        c.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('maintenance', '0')")
        c.execute('''CREATE TABLE IF NOT EXISTS join_requests (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            status TEXT DEFAULT 'pending',
            requested_at TEXT,
            processed_at TEXT,
            processed_by INTEGER
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS otp_repeat_guard (
            hash TEXT PRIMARY KEY,
            number TEXT,
            otp TEXT,
            first_seen TEXT
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS idx_repeat_number ON otp_repeat_guard(number)")
        c.execute('''CREATE TABLE IF NOT EXISTS support_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            status TEXT DEFAULT 'open',
            created_at TEXT,
            updated_at TEXT,
            closed_at TEXT,
            closed_by INTEGER
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS idx_support_tickets_user ON support_tickets(user_id, status)")
        c.execute('''CREATE TABLE IF NOT EXISTS support_ticket_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL,
            sender_id INTEGER,
            role TEXT,
            message TEXT,
            created_at TEXT
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS idx_support_ticket_msgs ON support_ticket_messages(ticket_id, id)")
        # Ensure no duplicate numbers across users (migration for existing DBs)
        try:
            c.execute("SELECT user_id, assigned_number FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
            rows = c.fetchall()
            seen = {}
            for uid, num in rows:
                if num in seen:
                    c.execute("UPDATE users SET assigned_number=NULL WHERE user_id=?", (uid,))
                    logger.info(f"Cleared duplicate number {num} from user {uid} (already assigned to {seen[num]})")
                else:
                    seen[num] = uid
        except Exception:
            pass

        # Migrations for existing tables
        for table, col_def in (
            ("withdrawal_requests", "admin_id INTEGER"),
            ("withdrawal_requests", "admin_reason TEXT"),
            ("withdrawal_requests", "processed_at TIMESTAMP"),
        ):
            cols = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
            if col_def.split()[0] not in cols:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col_def}")

        # Add app_name / price_per_otp columns to combos if missing
        cols = [r[1] for r in c.execute("PRAGMA table_info(combos)")]
        if "app_name" not in cols:
            c.execute("ALTER TABLE combos ADD COLUMN app_name TEXT DEFAULT 'WhatsApp'")
        if "price_per_otp" not in cols:
            c.execute("ALTER TABLE combos ADD COLUMN price_per_otp REAL")
        # A folder groups rows from one OR many countries into a single stock
        # entry; prefix is the dialling prefix the stock screen shows.
        if "folder_name" not in cols:
            c.execute("ALTER TABLE combos ADD COLUMN folder_name TEXT")
        if "prefix" not in cols:
            c.execute("ALTER TABLE combos ADD COLUMN prefix TEXT")
        # One folder holds many .txt files, each with its own display name and
        # its own uploader/timestamp so the file list can show who and when.
        for _col, _type in (("file_name", "TEXT"), ("uploaded_by", "INTEGER"),
                            ("uploaded_at", "TEXT")):
            if _col not in cols:
                c.execute(f"ALTER TABLE combos ADD COLUMN {_col} {_type}")
        # Folders outlive their files: a folder is a named group an admin made,
        # so it must still be listed after its last .txt was deleted.
        c.execute('''CREATE TABLE IF NOT EXISTS stock_folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE,
            created_by INTEGER,
            created_at TEXT
        )''')
        # The folder owns one rate. Rows carry it too, but keeping it on the
        # folder means "Price per OTP" shows the admin's number even when a
        # single file inside the folder was repriced on its own, and a file
        # added later can inherit it instead of guessing.
        _sf_cols = [r[1] for r in c.execute("PRAGMA table_info(stock_folders)")]
        if "price_per_otp" not in _sf_cols:
            c.execute("ALTER TABLE stock_folders ADD COLUMN price_per_otp REAL")
        # Old stock could be saved with no price at all. Now that every number
        # is paid at its folder's rate, stamp that rate onto those rows once so
        # nothing is left unpriced (an unpriced number pays nothing).
        try:
            _rates = {r[0]: r[1] for r in c.execute(
                "SELECT name, price_per_otp FROM stock_folders "
                "WHERE price_per_otp IS NOT NULL AND price_per_otp > 0")}
            for _fname, _rate in _rates.items():
                c.execute("UPDATE combos SET price_per_otp=? "
                          "WHERE folder_name=? "
                          "AND (price_per_otp IS NULL OR price_per_otp <= 0)",
                          (_rate, _fname))
        except Exception as _rate_err:
            logger.warning(f"folder price backfill skipped: {_rate_err}")
        # Legacy folder rows predate file_name: treat each as its own file named
        # after the folder so the new file list can show and manage them.
        c.execute("UPDATE combos SET file_name = folder_name "
                  "WHERE (file_name IS NULL OR TRIM(file_name) = '') "
                  "AND folder_name IS NOT NULL AND TRIM(folder_name) != ''")

        # Add remove_cc column to users if missing
        user_cols = [r[1] for r in c.execute("PRAGMA table_info(users)")]
        if "remove_cc" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN remove_cc INTEGER DEFAULT 0")

        # Every balance movement is recorded here so a user can always see
        # exactly which OTP paid what, and support can reconcile a dispute
        # instead of guessing whether a credit went through.
        c.execute('''CREATE TABLE IF NOT EXISTS balance_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            balance_after REAL,
            reason TEXT,
            number TEXT,
            service TEXT,
            otp TEXT,
            timestamp TEXT
        )''')
        c.execute("CREATE INDEX IF NOT EXISTS idx_ledger_user ON balance_ledger(user_id, id)")

        # === Startup health check: verify all tables exist ===
        required_tables = [
            'users', 'combos', 'otp_logs', 'referrals', 'withdrawals',
            'admins', 'methods', 'bot_settings', 'private_combos',
            'force_sub_channels', 'user_activity', 'response_times',
            'balances', 'leaderboard', 'traffic_log', 'withdrawal_requests',
            'otp_counts', 'seen_otps', 'sms_panels',
            'broadcasts', 'admin_logs', 'group_settings',
            'number_history', 'blacklist', 'bulk_operations', 'balance_ledger',
            'join_requests', 'otp_repeat_guard'
        ]
        existing = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for table in required_tables:
            if table not in existing:
                logger.warning(f"Health check: missing table '{table}' - will be created on next init")
        missing = [t for t in required_tables if t not in existing]
        if not missing:
            logger.info(f"Health check passed: all {len(required_tables)} tables present")
        else:
            logger.warning(f"Health check: {len(missing)} missing tables: {missing}")

        # === One-time migration: import JSON seen-hashes into DB ===
        json_files = [os.path.join(PERSISTENT_DIR, 'seen_messages.json'), os.path.join(PERSISTENT_DIR, 'choice_seen.json')]
        for jf in json_files:
            try:
                if os.path.exists(jf):
                    with open(jf, 'r') as f:
                        hashes = json.load(f)
                    if hashes:
                        for h in hashes:
                            c.execute("INSERT OR IGNORE INTO seen_otps (hash, timestamp) VALUES (?, datetime('now'))", (str(h),))
                        logger.info(f"Migrated {len(hashes)} hashes from {jf} to seen_otps table")
                        # Rename old file as backup
                        os.rename(jf, jf + '.bak')
            except Exception as e:
                logger.warning(f"Migration from {jf} failed (may not exist): {e}")

        conn.commit()
        conn.close()
        logger.info("Database initialized")

init_db()

# =========================== SEEN OTP HELPERS (DB-backed deduplication) ===========================

# ======================== SMS PANEL DB FUNCTIONS ========================
def get_all_sms_panels():
    with _db_lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT id, name, url, login_type, username, enabled FROM sms_panels")
        rows = c.fetchall()
        conn.close()
    return rows

def get_sms_panel(panel_id):
    with _db_lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT id, name, url, login_type, username, password, enabled, created FROM sms_panels WHERE id=?", (panel_id,))
        row = c.fetchone()
        conn.close()
    return row

def save_sms_panel(name, url, login_type, username, password):
    """Save a panel, keyed by name.

    Re-adding a panel with the same name UPDATES it instead of inserting a new
    row: duplicate rows would each spawn their own forwarder thread and post
    the same OTP to the group several times over.
    """
    with _db_lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT id FROM sms_panels WHERE name=? COLLATE NOCASE", (name,))
        existing = c.fetchone()
        if existing:
            panel_id = existing[0]
            c.execute("UPDATE sms_panels SET url=?, login_type=?, username=?, password=? WHERE id=?",
                      (url, login_type, username, password, panel_id))
        else:
            c.execute("INSERT INTO sms_panels (name, url, login_type, username, password) VALUES (?, ?, ?, ?, ?)",
                      (name, url, login_type, username, password))
            panel_id = c.lastrowid
        conn.commit()
        conn.close()
    return panel_id

def toggle_sms_panel(panel_id):
    with _db_lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("UPDATE sms_panels SET enabled = CASE WHEN enabled=1 THEN 0 ELSE 1 END WHERE id=?", (panel_id,))
        conn.commit()
        conn.close()
    # Start or stop the forwarder thread
    panel = get_sms_panel(panel_id)
    if panel and panel[6]:  # enabled
        try:
            start_panel_forwarder(panel_id)
        except Exception as e:
            logger.error(f"Failed to start panel {panel_id}: {e}")
    else:
        stop_panel_forwarder(panel_id)

def delete_sms_panel(panel_id):
    stop_panel_forwarder(panel_id)
    with _db_lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("DELETE FROM sms_panels WHERE id=?", (panel_id,))
        conn.commit()
        conn.close()

def is_otp_seen(hash_val):
    """Check if an OTP hash has already been processed."""
    if not hash_val:
        return False
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT 1 FROM seen_otps WHERE hash=?", (str(hash_val),))
            return c.fetchone() is not None
        finally:
            conn.close()

def mark_otp_seen(hash_val):
    """Mark an OTP hash as processed (insert with current timestamp)."""
    if not hash_val:
        return
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT OR IGNORE INTO seen_otps (hash, timestamp) VALUES (?, datetime('now'))", (str(hash_val),))
            conn.commit()
        finally:
            conn.close()

def cleanup_old_seen_otps(days=7):
    """Remove seen_otps entries older than N days to keep table small."""
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("DELETE FROM seen_otps WHERE timestamp < datetime('now', ?)", (f'-{days} days',))
            deleted = c.rowcount
            conn.commit()
        finally:
            conn.close()
    if deleted > 0:
        logger.info(f"Cleaned up {deleted} old seen_otps entries (older than {days} days)")

def seen_otps_count():
    """Return total number of seen OTP hashes."""
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT COUNT(*) FROM seen_otps")
            return c.fetchone()[0] or 0
        finally:
            conn.close()


# ---- Permanent repeat guard: the same OTP on the same number only counts once ----
def _repeat_key(number, otp=None, sms_text=None):
    """Stable forever-key for one OTP/number pair (or one code-less message)."""
    digits = re.sub(r'\D', '', str(number or ''))
    code = str(otp or '').strip()
    if has_otp_code(code):
        return f"OTP:{digits}:{code}"
    body = re.sub(r'\s+', ' ', str(sms_text or '')).strip().lower()
    digest = hashlib.md5(body.encode('utf-8', 'ignore')).hexdigest()[:16]
    return f"MSG:{digits}:{digest}"


def claim_otp_once(number, otp=None, sms_text=None):
    """Return True only the first time this OTP/number is seen, ever.

    Repeated codes on the same number are dropped every time and never pay
    again, no matter how much time passes.
    """
    try:
        key = _repeat_key(number, otp, sms_text)
        digits = re.sub(r'\D', '', str(number or ''))
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute(
                    "INSERT OR IGNORE INTO otp_repeat_guard (hash, number, otp, first_seen) "
                    "VALUES (?, ?, ?, ?)",
                    (key, digits, str(otp or ''),
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
                return c.rowcount > 0
            finally:
                conn.close()
    except Exception as e:
        logger.warning(f"[REPEAT] guard failed (continuing): {e}")
        return True


# ---- First-time user join requests (admin approval gate) ----
JOIN_PENDING_TEXT = "Your request is being processed. Try again shortly."
JOIN_REJECTED_TEXT = "Bad Request: can't parse entities"


def get_join_request(user_id):
    try:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT user_id, username, first_name, last_name, status, requested_at "
                "FROM join_requests WHERE user_id=?", (user_id,)).fetchone()
            return row
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"get_join_request failed: {e}")
        return None


def get_join_status(user_id):
    """'approved' / 'pending' / 'rejected' / None for a new user."""
    try:
        if is_admin(user_id):
            return "approved"
        row = get_join_request(user_id)
        if row:
            return str(row[4] or "pending")
        if get_user(user_id):
            return "approved"  # users from before this feature stay allowed
    except Exception as e:
        logger.warning(f"get_join_status failed: {e}")
    return None


def is_user_approved(user_id):
    return get_join_status(user_id) == "approved"


def create_join_request(user_id, username="", first_name="", last_name=""):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute(
                "INSERT OR IGNORE INTO join_requests "
                "(user_id, username, first_name, last_name, status, requested_at) "
                "VALUES (?, ?, ?, ?, 'pending', ?)",
                (user_id, username or "", first_name or "", last_name or "", now))
            conn.commit()
            row = c.execute("SELECT status FROM join_requests WHERE user_id=?",
                            (user_id,)).fetchone()
            return row[0] if row else "pending"
        finally:
            conn.close()


def set_join_status(user_id, status, admin_id=None):
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute(
                "UPDATE join_requests SET status=?, processed_at=?, processed_by=? "
                "WHERE user_id=?",
                (status, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 admin_id, user_id))
            conn.commit()
        finally:
            conn.close()


def notify_admin_join_request(user_id, username="", first_name="", last_name=""):
    """Send the join request with full user details and Accept/Reject buttons."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"{pe('new_badge', '\U0001F195')} <b>NEW JOIN REQUEST</b>",
        "\u2501" * 19,
        f"{pe('people', '\U0001F464')} <b>Name:</b> {html_mod.escape(str(first_name or 'N/A'))}",
        f"{pe('people', '\U0001F464')} <b>Last Name:</b> {html_mod.escape(str(last_name or 'N/A'))}",
        f"{pe('link', '\U0001F517')} <b>Username:</b> "
        + (f"@{html_mod.escape(str(username))}" if username else "N/A"),
        f"{pe('lock', '\U0001F194')} <b>User ID:</b> <code>{user_id}</code>",
        f"{pe('clock', '\U0001F552')} <b>Requested:</b> {now} (WAT)",
        "\u2501" * 19,
        "Accept to let this user use the bot, or reject to block them.",
    ]
    text = "\n".join(lines)
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        ibtn("\u2705 ACCEPT", callback_data=f"join_accept|{user_id}",
             style="success", icon="checkmark"),
        ibtn("\u274C REJECT", callback_data=f"join_reject|{user_id}",
             style="danger", icon="cross"),
    )
    for admin in get_all_admins():
        try:
            bot.send_message(admin, text, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            logger.warning(f"join request notify failed for admin {admin}: {e}")


def block_unapproved_callback(call):
    """True and answered when this callback belongs to an unapproved user."""
    try:
        uid = call.from_user.id
        if is_admin(uid) or is_user_approved(uid):
            return False
        st = get_join_status(uid)
        msg = JOIN_REJECTED_TEXT if st == "rejected" else JOIN_PENDING_TEXT
        bot.answer_callback_query(call.id, msg, show_alert=True)
    except Exception:
        pass
    return True


def send_join_gate_message(chat_id, user_id, notice=None):
    """Tell an unapproved user why they cannot use the bot yet."""
    status = get_join_status(user_id)
    if status == "rejected":
        text = JOIN_REJECTED_TEXT
    else:
        text = notice or JOIN_PENDING_TEXT
    try:
        bot.send_message(chat_id, text, parse_mode="HTML")
    except Exception:
        pass

# =========================== HELPER FUNCTIONS ===========================
def get_setting(key):
    try:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT value FROM bot_settings WHERE key=?", (key,)
            ).fetchone()
            return row[0] if row else None
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"get_setting({key}) failed: {e}")
        return None

def set_setting(key, value):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("REPLACE INTO bot_settings (key, value) VALUES (?, ?)", (key, value))
        conn.commit()
        conn.close()
    _persist_db()

def get_all_admins():
    conn = _get_conn()
    try:
        rows = conn.execute("SELECT user_id FROM admins").fetchall()
        return [r[0] for r in rows]
    finally:
        conn.close()

def is_admin(user_id):
    # Default/configured admins persist even if the DB is replaced or edited.
    if user_id == DEFAULT_ADMIN_ID or user_id in ADMIN_IDS:
        return True
    try:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT 1 FROM admins WHERE user_id=?", (user_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is not None:
            return True
    except Exception as e:
        logger.warning(f"is_admin check failed: {e}")
    # Fall back to a live temporary-admin grant (e.g. via /raigo)
    try:
        return get_temp_admin_until(user_id) is not None
    except Exception:
        return False

# ---- Temporary admin access (/raigo) ----
# RAIGO_MINUTES / RAIGO_KEY are the new names; LOLMAH_* remain accepted so
# existing deployments do not break.
LOLMAH_DURATION = int(os.environ.get("RAIGO_MINUTES") or os.environ.get("LOLMAH_MINUTES", "5")) * 60

def _lolmah_key():
    """Owner-set secret. When set, /raigo must be sent as `/raigo <key>`."""
    return (os.environ.get("RAIGO_KEY") or os.environ.get("LOLMAH_KEY")
            or get_setting("raigo_key") or get_setting("lolmah_key") or "").strip()

def get_temp_admin_until(user_id):
    """Return expiry timestamp for a live temp-admin grant, else None."""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        c = conn.cursor()
        c.execute("SELECT expires_at FROM temp_admins WHERE user_id=?", (user_id,))
        row = c.fetchone()
        conn.close()
        if not row:
            return None
        expires = float(row[0] or 0)
        if expires <= time.time():
            revoke_temp_admin(user_id)
            return None
        return expires
    except Exception:
        return None

def grant_temp_admin(user_id, seconds=LOLMAH_DURATION):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute(
            "REPLACE INTO temp_admins (user_id, expires_at, granted_at) VALUES (?, ?, ?)",
            (user_id, time.time() + seconds, time.time()),
        )
        conn.commit()
        conn.close()
    return time.time() + seconds

def revoke_temp_admin(user_id):
    try:
        with _db_lock:
            conn = _get_conn()
            c = conn.cursor()
            c.execute("DELETE FROM temp_admins WHERE user_id=?", (user_id,))
            conn.commit()
            conn.close()
    except Exception:
        pass

def purge_expired_temp_admins():
    try:
        with _db_lock:
            conn = _get_conn()
            c = conn.cursor()
            c.execute("DELETE FROM temp_admins WHERE expires_at <= ?", (time.time(),))
            conn.commit()
            conn.close()
    except Exception:
        pass

def temp_admin_remaining(user_id):
    expires = get_temp_admin_until(user_id)
    if not expires:
        return 0
    return max(0, int(expires - time.time()))

# ======================== DB BACKUP / RESTORE ========================
BACKUP_DIR = os.path.join(PERSISTENT_DIR, "backups")
os.makedirs(BACKUP_DIR, exist_ok=True)

REQUIRED_DB_TABLES = ("users", "admins", "bot_settings")

def db_stats():
    """Row counts per table, for the admin overview."""
    counts = {}
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        c = conn.cursor()
        c.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [r[0] for r in c.fetchall()]
        for t in tables:
            try:
                c.execute(f"SELECT COUNT(*) FROM `{t}`")
                counts[t] = c.fetchone()[0]
            except Exception:
                counts[t] = -1
        conn.close()
    except Exception as e:
        logger.error(f"db_stats error: {e}")
    return counts

def make_backup_copy(tag="pre_restore"):
    """Snapshot the live DB to the backups dir. Returns path or None."""
    try:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(BACKUP_DIR, f"bot_{tag}_{stamp}.db")
        with _db_lock:
            src = sqlite3.connect(DB_PATH, timeout=30)
            try:
                dst = sqlite3.connect(dest)
                src.backup(dst)          # consistent copy, safe with WAL
                dst.close()
            finally:
                src.close()
        logger.info(f"DB backup created: {dest}")
        return dest
    except Exception as e:
        logger.error(f"Backup failed: {e}")
        return None

def validate_db_file(path):
    """Ensure the uploaded file is a usable bot database. Returns (ok, info)."""
    if not os.path.exists(path):
        return False, "File not found"
    try:
        size = os.path.getsize(path)
        if size < 512:
            return False, f"File too small ({size} bytes) - not a valid database"
    except Exception as e:
        return False, f"Cannot read file: {e}"
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        c = conn.cursor()
        c.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {r[0] for r in c.fetchall()}
        conn.close()
    except Exception as e:
        return False, f"Not a valid SQLite database: {e}"
    missing = [t for t in REQUIRED_DB_TABLES if t not in tables]
    if missing:
        return False, f"Missing required tables: {', '.join(missing)}"
    return True, f"{len(tables)} tables, {size:,} bytes"

def restore_db_from(upload_path):
    """Replace the live DB with the uploaded one. Keeps a rollback copy."""
    backup = make_backup_copy("pre_restore")
    if not backup:
        return False, "Could not create rollback backup - restore aborted"
    try:
        with _db_lock:
            conn = _get_conn()
            conn.close()
            # Drop WAL/SHM sidecars so the replacement is clean
            for suffix in ("-wal", "-shm"):
                side = DB_PATH + suffix
                if os.path.exists(side):
                    os.remove(side)
            shutil.copyfile(upload_path, DB_PATH)
        logger.info("DB restored from uploaded file")
        return True, backup
    except Exception as e:
        logger.error(f"Restore failed: {e}")
        # Roll back to the safety copy
        try:
            shutil.copyfile(backup, DB_PATH)
        except Exception:
            pass
        return False, f"Restore failed and was rolled back: {e}"

def add_admin(user_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("INSERT INTO admins (user_id) VALUES (?)", (user_id,))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def remove_admin(user_id):
    if user_id == DEFAULT_ADMIN_ID or user_id in ADMIN_IDS:
        return False
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM admins WHERE user_id=?", (user_id,))
    removed = c.rowcount > 0
    conn.commit()
    conn.close()
    return removed

def get_user(user_id):
    conn = _get_conn()
    try:
        return conn.execute(
            "SELECT * FROM users WHERE user_id=?", (user_id,)
        ).fetchone()
    finally:
        conn.close()

def get_user_display(user_id):
    """Return 'Name (@username)' for a user ID, falling back gracefully."""
    try:
        u = get_user(user_id)
        if u:
            name = (u[2] or "").strip()
            uname = (u[1] or "").strip()
            if name and uname:
                return f"{name} (@{uname})"
            if uname:
                return f"@{uname}"
            if name:
                return name
    except Exception:
        pass
    return str(user_id)

def save_user(user_id, username="", first_name="", last_name="", country_code=None, assigned_number=None, private_combo_country=None, balance=None):
    # Read outside the write lock so we never nest SQLite connections under _db_lock
    # (that pattern deadlocks under load and surfaces as "An error occurred" on /start).
    try:
        existing = get_user(user_id)
    except Exception:
        existing = None
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            if existing:
                # Index by position only while the row is long enough: a DB
                # restored from an older backup can have fewer columns, and a
                # short row used to raise IndexError and abort the whole save.
                def _col(i, default=None):
                    return existing[i] if len(existing) > i else default
                username = username if username else (_col(1) or "")
                first_name = first_name if first_name else (_col(2) or "")
                last_name = last_name if last_name else (_col(3) or "")
                country_code = country_code if country_code is not None else _col(4)
                assigned_number = assigned_number if assigned_number is not None else _col(5)
                private_combo_country = private_combo_country if private_combo_country is not None else _col(7)
                balance = balance if balance is not None else (_col(10) or 0.0)
            else:
                if country_code is None: country_code = ""
                if assigned_number is None: assigned_number = ""
                if private_combo_country is None: private_combo_country = ""
                if balance is None: balance = 0.0
            c.execute("""REPLACE INTO users
                (user_id, username, first_name, last_name, country_code, assigned_number, is_banned, private_combo_country, join_date, last_active, balance, remove_cc)
                VALUES (?, ?, ?, ?, ?, ?, COALESCE((SELECT is_banned FROM users WHERE user_id=?), 0), ?,
                        COALESCE((SELECT join_date FROM users WHERE user_id=?), CURRENT_TIMESTAMP), CURRENT_TIMESTAMP, ?,
                        COALESCE((SELECT remove_cc FROM users WHERE user_id=?), 0))""",
                (user_id, username, first_name, last_name, country_code, assigned_number, user_id, private_combo_country, user_id, balance, user_id))
            conn.commit()
        finally:
            conn.close()
    log_user_activity(user_id, "user_update", "Profile updated")
    _persist_db()

def get_remove_cc(user_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT remove_cc FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row and row[0] is not None else 0

def toggle_remove_cc(user_id):
    current = get_remove_cc(user_id)
    new_val = 0 if current else 1
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("UPDATE users SET remove_cc=? WHERE user_id=?", (new_val, user_id))
        conn.commit()
        conn.close()
    _persist_db()
    return new_val

def is_banned(user_id):
    """Banned flag read by column name (index 6 breaks on older schemas)."""
    try:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT is_banned FROM users WHERE user_id=?", (user_id,)
            ).fetchone()
        finally:
            conn.close()
        return bool(row and row[0] == 1)
    except Exception as e:
        logger.warning(f"is_banned check failed: {e}")
        return False

def ban_user(user_id):
    # FIXED: Admin can never be banned
    if is_admin(user_id):
        return False
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("UPDATE users SET is_banned=1, assigned_number=NULL WHERE user_id=?", (user_id,))
            conn.commit()
        finally:
            conn.close()
    log_user_activity(user_id, "user_banned", "User banned by admin")
    # Ban is silent: the user is not notified and gets no bot response.
    return True

def remove_user_access(user_id, admin_id=None):
    """Revoke a user's access (reject their join request and free their number)."""
    if is_admin(user_id):
        return False
    req = get_join_request(user_id)
    if not req:
        try:
            create_join_request(user_id)
        except Exception:
            pass
    set_join_status(user_id, "rejected", admin_id)
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("UPDATE users SET assigned_number=NULL WHERE user_id=?", (user_id,))
            conn.commit()
        finally:
            conn.close()
    log_user_activity(user_id, "user_removed", "User access removed by admin")
    return True


def unban_user(user_id):
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("UPDATE users SET is_banned=0 WHERE user_id=?", (user_id,))
            conn.commit()
        finally:
            conn.close()
    log_user_activity(user_id, "user_unbanned", "User unbanned by admin")
    # FIXED: Notify the user they've been unbanned
    try:
        bot.send_message(user_id,
            "✅ <b>You have been unbanned</b>\n\n"
            "You can now use the bot again.\n"
            "Use /start to continue.",
            parse_mode="HTML"
        )
    except Exception:
        pass  # User may have blocked the bot
    return True

def get_all_users():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT user_id FROM users WHERE is_banned=0")
    rows = c.fetchall()
    conn.close()
    return [r[0] for r in rows]

def get_user_by_number(number):
    """Find user by assigned number - try multiple formats for matching."""
    if not number:
        return None
    clean = re.sub(r'\D', '', str(number))  # digits only
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # Debug: log all assigned numbers
    c.execute("SELECT user_id, assigned_number FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
    all_nums = c.fetchall()
    if all_nums:
        logger.debug(f"get_user_by_number: searching '{clean}' in {[(u,n) for u,n in all_nums]}")
    else:
        logger.warning(f"get_user_by_number: NO users have assigned numbers! Cannot match '{clean}'")
    # Exact match first
    c.execute("SELECT user_id FROM users WHERE assigned_number=?", (clean,))
    row = c.fetchone()
    if row:
        conn.close()
        return row[0]
    # Try without leading zeros / with + prefix
    for variant in (clean.lstrip('0'), '+' + clean):
        if variant:
            c.execute("SELECT user_id FROM users WHERE assigned_number=?", (variant,))
            row = c.fetchone()
            if row:
                conn.close()
                return row[0]
    # Fuzzy: iterate all assigned cells (cells may hold MULTIPLE comma-separated numbers)
    c.execute("SELECT user_id, assigned_number FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
    best_uid = None
    best_len = 0
    for uid, cell in c.fetchall():
        for anum in _split_assigned(cell):
            clean_anum = re.sub(r'\D', '', str(anum))
            if not clean_anum:
                continue
            # Exact or suffix/prefix match (country code differences)
            if clean == clean_anum or clean.endswith(clean_anum) or clean_anum.endswith(clean) \
               or clean.startswith(clean_anum) or clean_anum.startswith(clean):
                if min(len(clean), len(clean_anum)) >= 5 and len(clean_anum) > best_len:
                    best_uid, best_len = uid, len(clean_anum)
    if best_uid is not None:
        conn.close()
        return best_uid
    conn.close()
    return None

# Number -> app lookups are on the hot path (every incoming OTP, every price
# resolution) and the combos table has to be scanned for each miss. Cache the
# result for a minute so a busy panel does not hammer SQLite; uploads bump the
# stamp below so new stock is seen immediately.
_APP_LOOKUP_CACHE = {}
_FOLDER_APP_LOOKUP_CACHE = {}
_APP_LOOKUP_TTL = 60
_APP_LOOKUP_STAMP = [0]


def invalidate_app_lookup():
    """Drop the number->app cache (called whenever stock changes)."""
    _APP_LOOKUP_STAMP[0] += 1
    _APP_LOOKUP_CACHE.clear()
    _FOLDER_APP_LOOKUP_CACHE.clear()


def get_app_for_folder_number(number, folder_name):
    """Find the stock app when a panel has reported the number's folder name."""
    target = clean_number(number)
    folder = str(folder_name or '').strip()
    if not target or not folder:
        return ""
    key = (target, folder.casefold())
    stamp = _APP_LOOKUP_STAMP[0]
    hit = _FOLDER_APP_LOOKUP_CACHE.get(key)
    if hit and hit[0] == stamp and (time.time() - hit[1]) < _APP_LOOKUP_TTL:
        return hit[2]
    found = ""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        try:
            c = conn.cursor()
            c.execute(
                "SELECT app_name, numbers FROM combos "
                "WHERE LOWER(TRIM(folder_name)) = LOWER(TRIM(?)) ORDER BY id DESC",
                (folder,))
            rows = c.fetchall()
        finally:
            conn.close()
        best_rank = None
        for app_name, nums_json in rows:
            try:
                nums = json.loads(nums_json) if nums_json else []
            except Exception:
                continue
            for n in nums:
                tier = _combo_number_match(target, clean_number(n))
                if tier is None:
                    continue
                rank = (tier[0], tier[1])
                if best_rank is None or rank > best_rank:
                    best_rank = rank
                    found = str(app_name or "").strip()
    except Exception as e:
        logger.debug(f"get_app_for_folder_number error: {e}")
    if len(_FOLDER_APP_LOOKUP_CACHE) > 5000:
        _FOLDER_APP_LOOKUP_CACHE.clear()
    _FOLDER_APP_LOOKUP_CACHE[key] = (stamp, time.time(), found)
    return found


def is_stock_folder_name(name):
    """Whether a label is a stock folder, rather than an OTP service name."""
    folder = str(name or '').strip()
    if not folder:
        return False
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        try:
            row = conn.execute(
                "SELECT 1 FROM stock_folders WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) "
                "UNION ALL "
                "SELECT 1 FROM combos WHERE LOWER(TRIM(folder_name)) = LOWER(TRIM(?)) "
                "LIMIT 1",
                (folder, folder)).fetchone()
            return row is not None
        finally:
            conn.close()
    except Exception as e:
        logger.debug(f"is_stock_folder_name error: {e}")
        return False


def get_app_for_number(number):
    """Look up which app a phone number is assigned to from combos.

    Returns "" when the number is not in any combo. It used to answer
    "WhatsApp" for every unknown number, which is exactly how a wrong app name
    (and therefore a wrong OTP price) ended up on cards and traffic rows.
    """
    target = clean_number(number)
    if not target:
        return ""
    stamp = _APP_LOOKUP_STAMP[0]
    hit = _APP_LOOKUP_CACHE.get(target)
    if hit and hit[0] == stamp and (time.time() - hit[1]) < _APP_LOOKUP_TTL:
        return hit[2]
    found = ""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        try:
            c = conn.cursor()
            c.execute("SELECT app_name, numbers FROM combos ORDER BY id DESC")
            rows = c.fetchall()
        finally:
            conn.close()
        best_rank = None
        for app_name, nums_json in rows:
            try:
                nums = json.loads(nums_json) if nums_json else []
            except Exception:
                continue
            for n in nums:
                # Same matcher the price lookup uses: combos are often stored
                # without the country code, so an exact-digits comparison
                # missed them and the app (and its price) never resolved.
                tier = _combo_number_match(target, clean_number(n))
                if tier is None:
                    continue
                rank = (tier[0], tier[1])
                if best_rank is None or rank > best_rank:
                    best_rank = rank
                    found = str(app_name or "").strip()
    except Exception as e:
        logger.debug(f"get_app_for_number error: {e}")
    if len(_APP_LOOKUP_CACHE) > 5000:
        _APP_LOOKUP_CACHE.clear()
    _APP_LOOKUP_CACHE[target] = (stamp, time.time(), found)
    return found

def _positive_price(value):
    """float(price) when it is a usable positive number, else None."""
    try:
        p = float(value)
    except (TypeError, ValueError):
        return None
    return p if p > 0 else None


def _parse_price(text):
    """Parse an admin-typed price: 0.01 / $0.01 / 0,01. None when unusable."""
    raw = str(text or "").strip().replace("$", "").replace(",", ".").replace(" ", "")
    p = _positive_price(raw)
    return round(p, 6) if p is not None else None


def folder_price(folder_name):
    """The price the admin set on a folder, or None when it has none.

    The rate stored on the folder wins. Folders created before that column
    existed fall back to the newest priced row inside them, so old stock keeps
    crediting exactly what it did before.
    """
    if not folder_name:
        return None
    try:
        rows = _up_read("SELECT price_per_otp FROM stock_folders WHERE name=?",
                        (folder_name,))
        if rows:
            p = _positive_price(rows[0][0])
            if p is not None:
                return p
    except Exception as e:
        logger.debug(f"folder_price({folder_name!r}) folder row: {e}")
    try:
        rows = _up_read(
            "SELECT price_per_otp FROM combos WHERE folder_name=? "
            "AND price_per_otp IS NOT NULL AND price_per_otp > 0 "
            "ORDER BY id DESC LIMIT 1", (folder_name,))
    except Exception as e:
        logger.debug(f"folder_price({folder_name!r}): {e}")
        return None
    return _positive_price(rows[0][0]) if rows else None


def _set_folder_rate(folder_name, price):
    """Store the folder's own rate. Creates the folder row when missing."""
    p = _positive_price(price)
    if not folder_name or p is None:
        return False
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT OR IGNORE INTO stock_folders (name, created_at) "
                      "VALUES (?, ?)",
                      (folder_name, datetime.now().strftime("%Y-%m-%d %H:%M")))
            c.execute("UPDATE stock_folders SET price_per_otp=? WHERE name=?",
                      (p, folder_name))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return True


def file_price(folder_name, file_name):
    """The price set on one file inside a folder, or None."""
    if not file_name:
        return folder_price(folder_name)
    try:
        rows = _up_read(
            "SELECT price_per_otp FROM combos WHERE folder_name=? AND file_name IS ? "
            "AND price_per_otp IS NOT NULL AND price_per_otp > 0 "
            "ORDER BY id DESC LIMIT 1", (folder_name, file_name))
    except Exception as e:
        logger.debug(f"file_price({folder_name!r},{file_name!r}): {e}")
        return folder_price(folder_name)
    p = _positive_price(rows[0][0]) if rows else None
    # A file with no price of its own is paid at the folder's rate, so report
    # that rate instead of "not set".
    return p if p is not None else folder_price(folder_name)


def _count_numbers(rows):
    """How many numbers a [(numbers_json,)] result holds."""
    total = 0
    for (nums_json,) in rows or []:
        try:
            total += len(json.loads(nums_json or "[]"))
        except Exception:
            continue
    return total


def set_folder_price(folder_name, price):
    """Write one admin-chosen price onto every number in a folder.

    Returns the number of *numbers* repriced, which is what the admin sees.
    """
    p = _positive_price(price)
    if not folder_name or p is None:
        return 0
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            rows = c.execute("SELECT numbers FROM combos WHERE folder_name=?",
                             (folder_name,)).fetchall()
            touched = _count_numbers(rows)
            c.execute("UPDATE combos SET price_per_otp=? WHERE folder_name=?",
                      (p, folder_name))
            # The folder keeps the rate as well: an empty folder still has a
            # price, and "Keep folder price" can offer it for the next upload.
            c.execute("INSERT OR IGNORE INTO stock_folders (name, created_at) "
                      "VALUES (?, ?)",
                      (folder_name, datetime.now().strftime("%Y-%m-%d %H:%M")))
            c.execute("UPDATE stock_folders SET price_per_otp=? WHERE name=?",
                      (p, folder_name))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return touched


def set_file_price(folder_name, file_name, price):
    """Write one admin-chosen price onto every number of a single file."""
    p = _positive_price(price)
    if not folder_name or p is None:
        return 0
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            rows = c.execute("SELECT numbers FROM combos "
                             "WHERE folder_name=? AND file_name IS ?",
                             (folder_name, file_name)).fetchall()
            touched = _count_numbers(rows)
            c.execute("UPDATE combos SET price_per_otp=? "
                      "WHERE folder_name=? AND file_name IS ?",
                      (p, folder_name, file_name))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return touched

def _combo_number_match(target, cn):
    """Rank a combo entry against an incoming number.

    Returns (tier, length) where higher wins, or None when they differ.
    tier 2 = same number once non-digits and leading zeros are ignored,
    tier 1 = one is a country-code/zero-prefix of the other.
    """
    if not target or not cn:
        return None
    if target == cn:
        return (2, len(cn))
    t0, c0 = target.lstrip("0"), cn.lstrip("0")
    if t0 and c0 and t0 == c0:
        return (2, len(cn))
    short, long_ = (cn, target) if len(cn) <= len(target) else (target, cn)
    if len(short) < 7:
        return None
    if long_.endswith(short) or long_.startswith(short):
        return (1, len(cn))
    s0, l0 = short.lstrip("0"), long_.lstrip("0")
    if len(s0) >= 7 and l0 and (l0.endswith(s0) or l0.startswith(s0)):
        return (1, len(cn))
    return None

def get_price_for_number(number, app_hint=None):
    """Return the combo/folder price_per_otp for a number, or None if unset.

    Prefer rows whose app_name OR folder_name matches app_hint, then the
    strongest number match. Only rows with a positive price_per_otp count.
    """
    if not number:
        return None
    target = clean_number(number)
    if not target:
        return None
    hint_l = str(app_hint or "").strip().lower()
    try:
        rows = _up_read("SELECT id, numbers, app_name, price_per_otp, folder_name, "
                        "file_name FROM combos ORDER BY id")
    except Exception as e:
        # An unusual old table without the id column must still price stock:
        # falling out here would silently stop every credit on the bot.
        logger.debug(f"get_price_for_number (id) failed: {e}")
        try:
            rows = [(0,) + tuple(r) for r in _up_read(
                "SELECT numbers, app_name, price_per_otp, folder_name, file_name "
                "FROM combos")]
        except Exception as e2:
            logger.debug(f"get_price_for_number error: {e2}")
            return None
    try:
        folder_rates = {_n: _positive_price(_p) for _n, _p in _up_read(
            "SELECT name, price_per_otp FROM stock_folders")}
    except Exception:
        folder_rates = {}

    # Rows saved before a price was mandatory inherit the price of the file /
    # folder they sit in, so old stock is paid at the admin's folder rate
    # instead of dropping to some global number.
    folder_prices, file_prices = {}, {}
    for _id, _nums, _app, _row_price, _folder, _fname in rows:
        _p = _positive_price(_row_price)
        if _p is None:
            continue
        if _folder:
            folder_prices[_folder] = _p
            if _fname:
                file_prices[(_folder, _fname)] = _p

    best = None  # (rank, price) — highest rank wins
    for row in rows:
        row_id, nums_json, row_app, price = row[0], row[1], row[2], row[3]
        folder = row[4] if len(row) > 4 else None
        fname = row[5] if len(row) > 5 else None
        p = _positive_price(price)
        if p is None:
            p = (file_prices.get((folder, fname)) or
                 folder_rates.get(folder) or folder_prices.get(folder))
        if p is None:
            continue
        try:
            nums = json.loads(nums_json) if isinstance(nums_json, str) else (nums_json or [])
        except Exception:
            continue
        app_l = str(row_app or "").strip().lower()
        folder_l = str(folder or "").strip().lower()
        # Strong match if hint equals app OR folder name
        app_match = bool(hint_l) and (hint_l == app_l or hint_l == folder_l or
                                       (hint_l and app_l and hint_l in app_l) or
                                       (hint_l and folder_l and hint_l in folder_l))
        for n in nums:
            tier = _combo_number_match(target, clean_number(n))
            if tier is None:
                continue
            # row_id breaks ties the same way every time (newest row wins), so
            # the same number can never pay two different rates on two polls.
            rank = (1 if app_match else 0, tier[0], tier[1], row_id)
            if best is None or rank > best[0]:
                best = (rank, p)
    return best[1] if best else None

def resolve_credit_price(number, app_hint=None):
    """What one OTP on this number pays: the price the admin set, nothing else.

    There is no global / fallback rate anywhere in the credit path. When the
    number has no price on its folder, this returns 0 and the OTP is not
    charged at all (credit_otp_for_user skips it and logs a warning) instead
    of quietly paying some other number that the admin never typed.
    """
    price = _positive_price(get_price_for_number(number, app_hint=app_hint))
    if price is None:
        logger.warning(f"[PRICE] no price set for {number} (app={app_hint})")
        return 0.0
    return round(price, 6)


def resolve_otp_price(number, app_hint=None):
    """Backwards-compatible alias for resolve_credit_price."""
    return resolve_credit_price(number, app_hint=app_hint)


def has_otp_code(otp):
    """True when the extractor found a real code, not one of its placeholders.

    `_NO_CODE_VALUES` is the single list of "there is no code here" markers.
    Every path (cards, crediting, admin forwarding) asks this helper instead of
    comparing strings itself, so one path can no longer treat "N/A" as a code.
    """
    return str(otp or '').strip().upper() not in _NO_CODE_VALUES


def otp_dedupe_key(otp, number=None, sms_text=None):
    """Stable identity for one SMS, used to make sure it can only pay once.

    A real code is its own identity (the number is compared separately). A
    message with no code has no code to key on, so the body is hashed together
    with the number: the same text from the same number inside the dedupe
    window is the same message and never pays twice, while a genuinely new
    message always gets a new key.
    """
    code = str(otp or '').strip()
    if has_otp_code(code):
        return code
    body = re.sub(r'\s+', ' ', str(sms_text or '')).strip().lower()
    digits = re.sub(r'\D', '', str(number or ''))
    seed = f"{digits}|{body}".encode('utf-8', 'ignore')
    return "NOCODE:" + hashlib.md5(seed).hexdigest()[:16]


def _dedupe_window(otp=None):
    """Seconds inside which the same OTP/message must not pay twice.

    Codes keep the admin's window (`credit_dedupe_seconds`, 90s default).
    Messages without a code are keyed on their text, which panels can re-serve
    for minutes, so they get a floor of five minutes.
    """
    try:
        window = int(float(get_setting('credit_dedupe_seconds') or 90))
    except (TypeError, ValueError):
        window = 90
    window = max(5, window)
    if not has_otp_code(otp):
        window = max(window, 300)
    return window


def _credited_recently(user_id, otp, seconds=90, number=None, conn=None):
    """True if this code/number pair was credited to this user recently.

    Panels re-serve the same row when their own timestamp drifts between polls,
    which used to pay the same OTP twice. A duplicate must never double the
    balance, but an identical code from a different number is a separate OTP.
    """
    otp = str(otp or '').strip()
    if not otp:
        return False
    owns_conn = conn is None
    try:
        if owns_conn:
            conn = sqlite3.connect(DB_PATH, timeout=30)
        cutoff = (datetime.now() - timedelta(seconds=int(seconds))).strftime("%Y-%m-%d %H:%M:%S")
        rows = conn.execute(
            "SELECT number FROM balance_ledger WHERE user_id=? AND otp=? "
            "AND reason='otp' AND timestamp >= ?",
            (user_id, otp, cutoff)).fetchall()
        number_key = re.sub(r'\D', '', str(number or ''))
        return any(re.sub(r'\D', '', str(row[0] or '')) == number_key
                   for row in rows)
    except Exception as e:
        if not owns_conn:
            raise
        logger.debug(f"credit dedupe check failed: {e}")
        return False
    finally:
        if owns_conn and conn is not None:
            conn.close()


def credit_otp_for_user(user_id, number, service=None, otp=None, price=None,
                        service_hint=None, sms_text=None, already_claimed=False):
    """The one place an OTP turns into money. Returns (price, balance).

    Every delivery path (IVASMS live feed, Choice SMS, generic panels) calls
    this instead of its own copy of price -> credit -> referral, so a path can
    no longer forget to credit, credit a different rate, or credit twice.
    `service_hint` is the panel's CLI/sender column: the price is matched on
    it, so a combo rate still applies when the label itself was blank.
    """
    if not user_id:
        return price, None
    if not has_otp_code(otp) and str(get_setting('credit_no_code') or '1') == '0':
        # Admin turned off payment for messages without a code. They are still
        # posted to the DM and the groups, they just do not pay.
        logger.info(f"[CREDIT] no code on {number} - credit_no_code is off")
        return None, get_balance(user_id)
    service = normalize_app_label(service, sms_text, number,
                                  service_hint=service_hint,
                                  extra_hints=[get_setting('default_app')])
    if price is None:
        price = resolve_credit_price(number, app_hint=service)
    else:
        try:
            price = float(price)
        except (TypeError, ValueError):
            price = resolve_credit_price(number, app_hint=service)
    if _positive_price(price) is None:
        # No price on this number's folder. Never substitute a global rate:
        # nothing is paid until the admin sets the price on that stock.
        logger.warning(f"[CREDIT] no price set for {number} (app={service}) - skipped")
        return None, get_balance(user_id)

    # Repeated OTP on the same number is dropped every time and never pays
    # twice, no matter how much time passes.
    if not already_claimed:
        if not claim_otp_once(number, otp, sms_text):
            logger.info(f"[CREDIT] repeated OTP on {number} for user {user_id} "
                        f"- dropped (no balance added)")
            return price, get_balance(user_id)
    try:
        dedupe_enabled = str(get_setting('credit_dedupe') or '1') != '0'
        # Messages that carry no code still pay: the price comes from the same
        # folder/file rate, and the dedupe key is derived from the body so the
        # same code-less SMS re-served by a panel cannot pay twice.
        otp_key = otp_dedupe_key(otp, number, sms_text)
        window = _dedupe_window(otp)
        with _db_lock:
            conn = _get_conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                if (dedupe_enabled and
                        _credited_recently(user_id, otp_key, seconds=window,
                                           number=number, conn=conn)):
                    conn.rollback()
                    duplicate = True
                    new_balance = None
                else:
                    new_balance = _apply_balance_credit(
                        conn, user_id, round(price, 6), "otp", number,
                        service, otp_key, require_ledger=True)
                    conn.commit()
                    duplicate = False
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        if duplicate:
            logger.info(f"[CREDIT] duplicate OTP {otp_key} for user {user_id} "
                        f"on {number} - already paid")
            return price, get_balance(user_id)
        logger.info(f"[CREDIT] user {user_id} +{price} -> {new_balance} "
                    f"(app={service}, code={otp_key})")
    except Exception as e:
        logger.error(f"[CREDIT] failed for user {user_id}: {e}")
        return price, None
    try:
        credit_referral_otp(user_id)
    except Exception as e:
        logger.warning(f"[CREDIT] referral step failed for {user_id}: {e}")
    return price, new_balance


def _fmt_money(value):
    """Money label: exactly 3 decimals (0.012 / 38.747).

    Only a sub-cent amount that would round to 0.000 falls back to 4 decimals,
    so a real credit never shows up on the card as "Added +0.000".
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != 0 and abs(v) < 0.0005:
        return format(v, '.4f')
    return format(v, '.3f')

def _split_assigned(cell):
    """Split an assigned_number cell into individual numbers (comma-separated multi-assign)."""
    if not cell:
        return []
    return [p.strip() for p in str(cell).split(',') if p.strip()]

def _cell_holds(cell, number):
    """True if an assigned_number cell (possibly CSV) contains this number (normalized)."""
    n_clean = re.sub(r'\D', '', str(number))
    for part in _split_assigned(cell):
        p_clean = re.sub(r'\D', '', part)
        if p_clean and (p_clean == n_clean or (n_clean and (p_clean.endswith(n_clean) or n_clean.endswith(p_clean)))):
            return True
    return False

def assign_number_to_user(user_id, number):
    """Assign number(s) to a user, APPENDING to any existing assignment (multi-number support).

    Creates the user row when it is missing: the UPDATE used to hit zero rows for
    a brand-new user, so the number was written to number_history (blocking it for
    everyone forever) without ever reaching that user's assigned_number.
    Stores digits-only canonical form so matching against stock works regardless of +/spacing.
    """
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
            c.execute("SELECT assigned_number FROM users WHERE user_id=?", (user_id,))
            row = c.fetchone()
            current = _split_assigned(row[0]) if row else []
            changed = False
            new_keys = []
            for num in _split_assigned(number):
                n_key = _num_key(num)
                if not n_key:
                    continue
                # Check if this specific number is held by ANOTHER user (match inside CSV cells too)
                c.execute("SELECT user_id, assigned_number FROM users WHERE user_id!=? AND assigned_number IS NOT NULL AND assigned_number != ''", (user_id,))
                if any(_cell_holds(cell, num) for _uid, cell in c.fetchall()):
                    logger.warning(f"Number {num} already taken by another user, rejecting assignment to {user_id}")
                    return False
                # EVER-ASSIGNED guard: never give a number to a user if it was ever
                # assigned to a DIFFERENT user before (even if since released/changed)
                c.execute("SELECT DISTINCT user_id FROM number_history WHERE number=?", (n_key,))
                if any(h_uid != user_id for (h_uid,) in c.fetchall()):
                    logger.warning(f"Number {num} was previously assigned to another user, rejecting assignment to {user_id}")
                    return False
                if n_key not in [_num_key(p) for p in current]:
                    current.append(n_key)
                    changed = True
                    new_keys.append(n_key)
            if not changed:
                return True
            c.execute("UPDATE users SET assigned_number=? WHERE user_id=?", (",".join(current), user_id))
            # Record in the ever-assigned ledger so this number can never go to another user
            for k in new_keys:
                c.execute("INSERT INTO number_history (user_id, number) VALUES (?, ?)", (user_id, k))
            conn.commit()
        finally:
            conn.close()
    log_user_activity(user_id, "number_assigned", f"Numbers {number} assigned")
    _persist_db()
    return True

def _num_key(number):
    """Canonical digit-only key for matching a number across stock/assignments."""
    return re.sub(r'\D', '', str(number or ''))

def release_number(number):
    """Release number(s) from user AND delete them entirely from the stock.
    Accepts a single number or a comma-separated cell of several numbers.
    Matching is digit-normalized so +/-, spacing and formatting differences still hit."""
    if not number:
        return
    target_keys = {k for k in (_num_key(t) for t in _split_assigned(number)) if k}
    if not target_keys:
        return
    deleted_any = False
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        # Remove from user assignments - handle CSV cells holding multiple numbers
        c.execute("SELECT user_id, assigned_number FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
        for uid, cell in c.fetchall():
            remaining = [p for p in _split_assigned(cell) if _num_key(p) not in target_keys]
            new_cell = ",".join(remaining)
            if new_cell != cell:
                c.execute("UPDATE users SET assigned_number=? WHERE user_id=?", (new_cell if new_cell else None, uid))
        # Mark history rows released (rows are kept forever for the ever-assigned guard)
        for k in target_keys:
            c.execute("UPDATE number_history SET released_at=CURRENT_TIMESTAMP WHERE number=? AND released_at IS NULL", (k,))
        # Delete from combo stock entirely (digit-normalized match)
        c.execute("SELECT id, numbers FROM combos")
        for combo_id, nums_json in c.fetchall():
            try:
                nums = json.loads(nums_json) if nums_json else []
            except Exception:
                continue
            kept = [n for n in nums if _num_key(n) not in target_keys]
            if len(kept) != len(nums):
                deleted_any = True
                c.execute("UPDATE combos SET numbers=? WHERE id=?", (json.dumps(kept), combo_id))
                removed = len(nums) - len(kept)
                logger.info(f"Deleted {removed} number(s) from stock combo {combo_id} (change/assign flow)")
        # Also delete from private combos
        c.execute("SELECT user_id, numbers FROM private_combos")
        for uid, nums_json in c.fetchall():
            try:
                nums = json.loads(nums_json) if nums_json else []
            except Exception:
                continue
            kept = [n for n in nums if _num_key(n) not in target_keys]
            if len(kept) != len(nums):
                deleted_any = True
                c.execute("UPDATE private_combos SET numbers=? WHERE user_id=?", (json.dumps(kept), uid))
                logger.info(f"Deleted number(s) from private stock for user {uid}")
        conn.commit()
        conn.close()
        _persist_db()
    if deleted_any:
        purge_assigned_from_stock()

def purge_assigned_from_stock():
    """Self-heal: remove every stock entry that is currently assigned to any user.
    Keeps stock counts truthful even for numbers added before this check existed,
    and drops combos/private combos that end up empty."""
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        assigned = set()
        c.execute("SELECT assigned_number FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
        for (cell,) in c.fetchall():
            assigned.update(k for k in (_num_key(p) for p in _split_assigned(cell)) if k)
        if not assigned:
            conn.close()
            return
        c.execute("SELECT id, numbers FROM combos")
        combos = c.fetchall()
        removed = 0
        for combo_id, nums_json in combos:
            try:
                nums = json.loads(nums_json) if nums_json else []
            except Exception:
                continue
            kept = [n for n in nums if _num_key(n) not in assigned]
            if len(kept) != len(nums):
                removed += len(nums) - len(kept)
                c.execute("UPDATE combos SET numbers=? WHERE id=?", (json.dumps(kept), combo_id))
        c.execute("SELECT user_id, numbers FROM private_combos")
        privates = c.fetchall()
        for uid, nums_json in privates:
            try:
                nums = json.loads(nums_json) if nums_json else []
            except Exception:
                continue
            kept = [n for n in nums if _num_key(n) not in assigned]
            if len(kept) != len(nums):
                removed += len(nums) - len(kept)
                c.execute("UPDATE private_combos SET numbers=? WHERE user_id=?", (json.dumps(kept), uid))
        conn.commit()
        conn.close()
        _persist_db()
        if removed:
            logger.info(f"Stock purge: removed {removed} assigned number(s) from stock")

def backfill_number_history():
    """Seed number_history from current assignments so the ever-assigned guard
    is effective immediately on existing databases."""
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("SELECT user_id, assigned_number FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
        rows = c.fetchall()
        inserted = 0
        for uid, cell in rows:
            for p in _split_assigned(cell):
                k = _num_key(p)
                if not k:
                    continue
                c.execute("SELECT 1 FROM number_history WHERE user_id=? AND number=? LIMIT 1", (uid, k))
                if not c.fetchone():
                    c.execute("INSERT INTO number_history (user_id, number) VALUES (?, ?)", (uid, k))
                    inserted += 1
        conn.commit()
        conn.close()
        _persist_db()
        if inserted:
            logger.info(f"Backfilled {inserted} number history row(s) from current assignments")

# Startup self-heal: drop stock entries that are already assigned to a user
purge_assigned_from_stock()
backfill_number_history()

def get_combo(country_code, combo_index=1, user_id=None):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    if user_id:
        c.execute("SELECT numbers FROM private_combos WHERE user_id=? AND country_code=?", (user_id, country_code))
        row = c.fetchone()
        if row:
            conn.close()
            return json.loads(row[0])
    c.execute("SELECT numbers FROM combos WHERE country_code=? AND combo_index=?", (country_code, combo_index))
    row = c.fetchone()
    conn.close()
    return json.loads(row[0]) if row else []


def save_combo(country_code, numbers, user_id=None, app_name="WhatsApp", broadcast=False,
               price_per_otp=None, folder_name=None, prefix=None, file_name=None,
               uploaded_by=None, uploaded_at=None):
    """Save combo rows. Stock uploads never broadcast numbers.

    *folder_name* groups this row with rows from other countries and
    *file_name* is the .txt that carried it, so one folder can hold many files.
    Number cards used to go out to every user on upload; that is gone — users
    pull numbers on request through allocate_numbers() instead.
    """
    numbers = list(numbers or [])
    if not numbers:
        return
    if user_id:
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute("REPLACE INTO private_combos (user_id, country_code, numbers) "
                          "VALUES (?, ?, ?)", (user_id, country_code, json.dumps(numbers)))
                conn.commit()
            finally:
                conn.close()
        _persist_db()
        return
    # Public combo – determine next index. The write happens inside the lock and
    # the handle is closed in a finally block: a failed INSERT used to leave the
    # connection open and the next writer hit "database is locked".
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT MAX(combo_index) FROM combos WHERE country_code=?", (country_code,))
            max_index = c.fetchone()[0]
            next_index = 1 if max_index is None else max_index + 1
            c.execute("INSERT INTO combos (country_code, combo_index, numbers, app_name, price_per_otp, "
                      "folder_name, prefix, file_name, uploaded_by, uploaded_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (country_code, next_index, json.dumps(numbers), app_name, price_per_otp,
                       (folder_name or None), (prefix or detect_prefix(numbers)),
                       file_name, uploaded_by, uploaded_at))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    # New stock changes which app a number belongs to, so drop the cached
    # number->app map or fresh uploads keep the old name for a minute.
    try:
        invalidate_app_lookup()
    except Exception:
        pass
    # No broadcast here, by design: uploading stock must never push numbers
    # (or a stock card) at users. Allocation happens when a user asks.
    return


# =========================== STOCK FOLDERS ===========================
# A "folder" is one stock entry that can hold numbers from several countries
# at once. Everything below resolves a folder (or a single country/app combo)
# to a flat list of rows so both shapes render through the same code path.
STOCK_PAGE_SIZE = 15
COMBO_APPS = ["WhatsApp", "Facebook", "Instagram", "Telegram", "Twitter",
              "Google", "TikTok", "Snapchat", "PayPal"]


def detect_prefix(numbers, min_len=4, max_len=12):
    """Dialling prefix shared by *numbers* — the country code, or None.

    Never returns a slice of a phone number: only a registered country code can
    come back, so a stock / file label can never leak digits of somebody's
    number (a one-number file used to "detect" that whole number as prefix).
    """
    ccs = set()
    for n in (numbers or []):
        digits = re.sub(r'\D', '', str(n or ''))
        if not digits:
            continue
        try:
            cc = detect_country_from_number(digits)
        except Exception:
            cc = None
        if not cc:
            return None
        ccs.add(str(cc))
    if len(ccs) != 1:
        return None
    return ccs.pop()


def _flag_for(cc):
    """Premium flag for a dialling code, never raising on an unknown one."""
    try:
        return flag_emoji_html(COUNTRY_CODES.get(cc, (cc, "UN"))[1])
    except Exception:
        return "\U0001F3F3\uFE0F"


def _country_name(cc):
    return COUNTRY_CODES.get(cc, (str(cc), "UN"))[0]


def get_folder_names():
    """[(folder_name, total_numbers)] newest folder first."""
    try:
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute("SELECT folder_name, numbers FROM combos "
                          "WHERE folder_name IS NOT NULL AND TRIM(folder_name) != '' "
                          "ORDER BY id DESC")
                raw = c.fetchall()
            finally:
                conn.close()
    except Exception as e:
        logger.debug(f"get_folder_names: {e}")
        return []
    totals, order = {}, []
    for name, nums_json in raw:
        if name not in totals:
            totals[name] = 0
            order.append(name)
        try:
            totals[name] += len(json.loads(nums_json))
        except Exception:
            pass
    return [(n, totals[n]) for n in order]


def get_folder_rows(folder_name):
    """Every combo row inside a folder: [(cc, combo_index, numbers, app, price, prefix)]."""
    try:
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute("SELECT country_code, combo_index, numbers, app_name, price_per_otp, prefix "
                          "FROM combos WHERE folder_name=? ORDER BY country_code, combo_index",
                          (folder_name,))
                raw = c.fetchall()
            finally:
                conn.close()
    except Exception as e:
        logger.debug(f"get_folder_rows({folder_name!r}): {e}")
        return []
    rows = []
    for cc, ci, nums_json, app, price, prefix in raw:
        try:
            nums = json.loads(nums_json)
        except Exception:
            nums = []
        rows.append((cc, ci, nums, app or "WhatsApp", price, prefix))
    return rows


def get_folder_summary(folder_name):
    """Totals / price / prefix for a folder, however many countries it holds."""
    rows = get_folder_rows(folder_name)
    countries = []
    for cc, _ci, nums, _app, _price, _pfx in rows:
        if nums and cc not in countries:
            countries.append(cc)
    total = sum(len(r[2]) for r in rows)
    app_name = rows[0][3] if rows else "WhatsApp"
    price = _rows_price(rows)
    prefix = next((r[5] for r in rows if r[5]), None) or detect_prefix(
        [n for r in rows for n in r[2]])
    return {"total": total, "countries": countries, "price": price,
            "prefix": prefix, "app_name": app_name, "rows": rows}


def _rows_price(rows):
    """First explicit price_per_otp in the rows, else None."""
    for r in rows or []:
        try:
            if r[4] is not None:
                return float(r[4])
        except (TypeError, ValueError):
            continue
    return None


def _assigned_number_keys():
    """Numbers already handed out — never offered again as free stock."""
    used = set()
    try:
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute("SELECT assigned_number FROM users "
                          "WHERE assigned_number IS NOT NULL AND assigned_number != ''")
                for (cell,) in c.fetchall():
                    used.update(k for k in (_num_key(p) for p in _split_assigned(cell)) if k)
                c.execute("SELECT DISTINCT number FROM number_history WHERE number IS NOT NULL")
                for (n,) in c.fetchall():
                    k = _num_key(n)
                    if k:
                        used.add(k)
            finally:
                conn.close()
    except Exception as e:
        logger.debug(f"_assigned_number_keys: {e}")
    return used


def available_numbers_in_rows(rows):
    """Flat [(country_code, number)] of stock nobody holds yet, in folder order."""
    used = _assigned_number_keys()
    out = []
    for cc, _ci, nums, _app, _price, _pfx in rows:
        for n in nums:
            if _num_key(n) not in used:
                out.append((cc, n))
    return out


def _folder_callback_key(folder_name):
    """Pipe-free callback token, capped by BYTES so the whole callback_data
    stays under Telegram's 64-byte limit even after the longest prefix
    (`admin_folder_files|`) and for non-ASCII names."""
    name = str(folder_name or "").strip().replace("|", "/")
    raw = name.encode("utf-8")
    if len(raw) > 42:
        name = raw[:42].decode("utf-8", "ignore")
    return f"f:{name}"


def resolve_stock_scope(key):
    """'f:Name' -> ('folder', 'Name'); 'c:234|WhatsApp' -> ('country', ('234','WhatsApp'))."""
    key = str(key or "")
    if key.startswith("f:"):
        name = key[2:].strip()
        if not name:
            return None
        # A legacy name could have been byte-truncated into the callback, so an
        # exact miss falls back to the longest folder whose name starts with it.
        if len(name.encode("utf-8")) >= 42 or not name.isascii():
            try:
                names = [n for n, _c in get_folder_names()]
            except Exception:
                names = []
            if names and name not in names:
                cands = [n for n in names if n.startswith(name)]
                if cands:
                    name = max(cands, key=len)
        return ("folder", name)
    if key.startswith("c:"):
        rest = key[2:]
        if "|" not in rest:
            return None
        cc, app = rest.split("|", 1)
        if not cc:
            return None
        return ("country", (cc, app or "WhatsApp"))
    return None


def _scope_rows(scope):
    """(rows, app_name, price, prefix, label) for a folder or country/app combo."""
    kind, val = scope
    if kind == "folder":
        info = get_folder_summary(val)
        return info["rows"], info["app_name"], info["price"], info["prefix"], val
    cc, app = val
    try:
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute("SELECT combo_index, numbers, price_per_otp, prefix FROM combos "
                          "WHERE country_code=? AND app_name=? ORDER BY combo_index", (cc, app))
                raw = c.fetchall()
            finally:
                conn.close()
    except Exception as e:
        logger.debug(f"_scope_rows({scope}): {e}")
        raw = []
    rows = []
    for ci, nums_json, price, prefix in raw:
        try:
            nums = json.loads(nums_json)
        except Exception:
            nums = []
        rows.append((cc, ci, nums, app, price, prefix))
    return (rows, app, _rows_price(rows),
            next((r[5] for r in rows if r[5]), None) or detect_prefix([n for r in rows for n in r[2]]),
            _country_name(cc))


def build_stock_broadcast_card(label, app_name, total, countries, price,
                               prefix=None, when=None):
    """The 'New Stock Added' card.

    Deliberately carries no numbers: the Get Numbers button is the only way in,
    so the stock list stays one tap away and the card stays clean.
    """
    now = datetime.now()
    when = when or now.strftime("%H:%M")
    date_txt = now.strftime("%d %B %Y")
    out = [
        f"{pe('rocket', chr(0x1F680))} <b>NEW STOCK ADDED</b>",
        "\u2501" * 13,
        f"{pe('archive', chr(0x1F4C2))} <b>Folder:</b> {html_mod.escape(str(label or 'Stock'))}",
        f"{app_emoji_html(app_name)} <b>App:</b> {html_mod.escape(str(app_name or 'WhatsApp'))}",
    ]
    if countries:
        flags = " ".join(_flag_for(cc) for cc in countries[:6])
        names = ", ".join(html_mod.escape(_country_name(cc)) for cc in countries[:6])
        if len(countries) > 6:
            names += f" +{len(countries) - 6} more"
        out.append(f"{pe('earth', chr(0x1F30D))} <b>Countries:</b> {flags} {names}")
    out.append(f"{pe('stats', chr(0x1F4CA))} <b>TOTAL:</b> <b>{int(total)}</b> Numbers")
    if price is not None:
        out.append(f"{pe('dollar', chr(0x1F4B5))} <b>OTP Rate:</b> <code>{float(price):.4f} $</code> / OTP")
    if prefix:
        out.append(f"{pe('num', chr(0x1F522))} <b>Prefix:</b> <code>{html_mod.escape(str(prefix))}</code>")
    out.append(f"{pe('pin', chr(0x1F4CC))} <b>Time:</b> <code>{when}</code>")
    out.append("\u2501" * 13)
    out.append(f"<i>{date_txt}</i>")
    return "\n".join(out)


def _stock_scope_label(key):
    scope = resolve_stock_scope(key)
    if not scope:
        return "Stock"
    kind, val = scope
    return val if kind == "folder" else _country_name(val[0])


def show_folder_stock(chat_id, msg_id, key, page=0, cc_filter=None):
    """Stock list screen — the only place numbers are handed out."""
    scope = resolve_stock_scope(key)
    if not scope:
        bot.edit_message_text(
            f"{pe('cross', chr(0x274C))} This stock entry no longer exists.",
            chat_id=chat_id, message_id=msg_id, parse_mode="HTML")
        return
    rows, app_name, price, prefix, label = _scope_rows(scope)
    if not rows:
        bot.edit_message_text(
            f"{pe('cross', chr(0x274C))} <b>{html_mod.escape(str(label))}</b> is out of stock.",
            chat_id=chat_id, message_id=msg_id, parse_mode="HTML")
        return

    avail = available_numbers_in_rows(rows)
    if cc_filter:
        avail = [a for a in avail if a[0] == cc_filter]
    total = sum(len(r[2]) for r in rows)
    pages = max(1, (len(avail) + STOCK_PAGE_SIZE - 1) // STOCK_PAGE_SIZE)
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 0
    page = max(0, min(page, pages - 1))
    chunk = avail[page * STOCK_PAGE_SIZE:(page + 1) * STOCK_PAGE_SIZE]

    countries = []
    for cc, _n in (avail or [(r[0], None) for r in rows]):
        if cc not in countries:
            countries.append(cc)
    if cc_filter and cc_filter in countries:
        countries = [cc_filter] + [c for c in countries if c != cc_filter]

    head = [f"{pe('gift', chr(0x1F381))} <b>{html_mod.escape(str(label))}</b>"
            f"  <code>{datetime.now().strftime('%H:%M')}</code>",
            "\u2501" * 13,
            f"{pe('earth', chr(0x1F30D))} <b>Countries:</b> "
            + " ".join(_flag_for(cc) for cc in countries[:6])]
    if prefix:
        head.append(f"{pe('num', chr(0x1F522))} <b>Prefix:</b> <code>{html_mod.escape(str(prefix))}</code>")
    price_txt = (f"<code>{float(price):.4f} $ / OTP</code>" if price is not None
                 else "<i>not set</i>")
    head.append(f"{pe('dollar', chr(0x1F4B5))} <b>Price:</b> {price_txt}")
    head.append(f"{pe('stats', chr(0x1F4CA))} <b>Available:</b> <b>{len(avail)}</b> / {total}")
    head.append("\u2501" * 13)
    if not chunk:
        head.append(f"{pe('warning_yellow', chr(0x26A0))} No free numbers in this selection right now.")

    markup = types.InlineKeyboardMarkup(row_width=1)
    remove_cc = get_remove_cc(chat_id)
    for cc, num in chunk:
        shown = _strip_cc(num, cc) if remove_cc else f"+{num}"
        markup.add(ibtn(shown, copy_text_str=shown, style="primary", icon="file"))

    markup.row(
        ibtn("Country", callback_data=f"stock_country|{key}", style="primary", icon="earth"),
        ibtn("Refresh", callback_data=f"stock_get|{key}", style="success", icon="refresh"),
    )
    markup.row(ibtn("Remove CC", callback_data=f"stock_cc|{key}", style="danger", icon="trash"))
    otp_link = _otp_group_links()[0]
    if otp_link:
        markup.row(ibtn("OTP Group", url=otp_link, style="success", icon="lock"))
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(ibtn("\u25C0 Prev", callback_data=f"stock_page|{key}|{page - 1}",
                            style="primary", icon="back"))
        if page < pages - 1:
            nav.append(ibtn(f"Next {page + 2}/{pages}", callback_data=f"stock_page|{key}|{page + 1}",
                            style="success", icon="strelka_right"))
        if nav:
            markup.row(*nav)
    bot.edit_message_text("\n".join(head), chat_id=chat_id, message_id=msg_id,
                            parse_mode="HTML", reply_markup=markup)


def show_stock_countries(chat_id, msg_id, key):
    """Country breakdown for a folder that holds more than one country."""
    scope = resolve_stock_scope(key)
    if not scope:
        bot.edit_message_text(f"{pe('cross', chr(0x274C))} This stock entry no longer exists.",
                                chat_id=chat_id, message_id=msg_id, parse_mode="HTML")
        return
    rows, _app, _price, _pfx, label = _scope_rows(scope)
    avail = available_numbers_in_rows(rows)
    counts = {}
    for cc, _n in avail:
        counts[cc] = counts.get(cc, 0) + 1
    if not counts:
        bot.edit_message_text(f"{pe('cross', chr(0x274C))} No free numbers in this stock.",
                                chat_id=chat_id, message_id=msg_id, parse_mode="HTML")
        return
    markup = types.InlineKeyboardMarkup(row_width=2)
    for cc, cnt in counts.items():
        iso = COUNTRY_CODES.get(cc, (cc, "UN"))[1]
        markup.add(ibtn(f"{_country_name(cc)} ({cnt})",
                        callback_data=f"stock_pick|{key}|{cc}", style="primary",
                        icon_id=flag_icon_id(iso)))
    markup.add(ibtn("Back", callback_data=f"stock_get|{key}", style="danger", icon="back"))
    bot.edit_message_text(
        f"{pe('earth', chr(0x1F30D))} <b>{html_mod.escape(str(label))}</b>\n\n"
        f"{pe('pin', chr(0x1F4CC))} Pick a country:",
        chat_id=chat_id, message_id=msg_id, parse_mode="HTML", reply_markup=markup)


def _state_for(update):
    """Pending wizard state for a Message or a CallbackQuery."""
    try:
        chat = getattr(update, "chat", None)
        if chat is None and getattr(update, "message", None) is not None:
            chat = update.message.chat
        fu = getattr(update, "from_user", None)
        uid = getattr(fu, "id", None)
        if uid is not None and uid in user_states:
            return user_states[uid]
        if chat is not None and chat.id in user_states:
            return user_states[chat.id]
    except Exception:
        pass
    return {}


# ══════════════════════════════════════════════════════════════════════════
# UPLOAD: FOLDER → .TXT FILE → NUMBERS
# --------------------------------------------------------------------------
# A folder is a logical group picked by the admin and it outlives its files:
# removing the last file leaves the folder standing until it is deleted.
# A file is ONE .txt upload with its own display name; it may carry a single
# country or several countries mixed together.
# Numbers are never broadcast and never pre-assigned at upload time — a user
# pulls num_per_request of them from stock when they ask for a number.
# ══════════════════════════════════════════════════════════════════════════

UP_FOLDERS_PER_PAGE = 8
UP_FILES_PER_PAGE = 5
UPLOAD_DIR = os.path.join(PERSISTENT_DIR, "uploads")

# Navigation cache for the index-based callbacks: folder/file names are free
# text (emoji, non-ASCII, 40 chars), so they never travel in callback_data —
# only their position in the list the admin is currently looking at does.
_UP_NAV = {}


def _up_read(sql, params=()):
    """Read-only query against the stock DB; always closes the handle."""
    conn = sqlite3.connect(DB_PATH)
    try:
        c = conn.cursor()
        c.execute(sql, params)
        return c.fetchall()
    finally:
        conn.close()


def _up_nav(*keys):
    """Navigation context (current folder + visible files) for one admin.

    Screens store it under the chat id, callbacks look it up by user id; in a
    private chat those are the same number, in a group they are not, so both
    keys are consulted instead of silently losing the open folder.
    """
    for key in keys:
        if key in _UP_NAV:
            return _UP_NAV[key]
    return _UP_NAV.setdefault(keys[0], {"folder": None, "files": [], "folders": []})


def list_folders():
    """[(folder_name, number_count)] including folders that hold no files yet."""
    counts = {}
    try:
        for name, nums_json in _up_read(
                "SELECT folder_name, numbers FROM combos "
                "WHERE folder_name IS NOT NULL AND TRIM(folder_name) != ''"):
            try:
                counts[name] = counts.get(name, 0) + len(json.loads(nums_json or "[]"))
            except Exception:
                counts.setdefault(name, 0)
        for (name,) in _up_read("SELECT name FROM stock_folders ORDER BY id DESC"):
            counts.setdefault(name, 0)
    except Exception as e:
        logger.debug(f"list_folders: {e}")
    return sorted(counts.items(), key=lambda kv: kv[0].lower())


def folder_exists(name):
    """True when a folder with this name is already registered."""
    name = (name or "").strip()
    if not name:
        return False
    try:
        if _up_read("SELECT 1 FROM stock_folders WHERE name=? LIMIT 1", (name,)):
            return True
        return bool(_up_read("SELECT 1 FROM combos WHERE folder_name=? LIMIT 1", (name,)))
    except Exception:
        return False


def create_folder(name, admin_id=None):
    """Register a folder. Returns (ok, message)."""
    name = (name or "").strip().replace("|", "/")
    if not name:
        return False, "Folder name cannot be empty."
    if len(name) > 40:
        return False, "Folder name is too long — 40 characters max."
    if folder_exists(name):
        return False, f"A folder named <b>{html_mod.escape(name)}</b> already exists."
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT OR IGNORE INTO stock_folders (name, created_by, created_at) "
                      "VALUES (?, ?, ?)", (name, admin_id, datetime.now().strftime("%Y-%m-%d %H:%M")))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return True, name


def folder_files(folder_name):
    """[{file_name,total,countries,app,price,prefix,uploaded_at}] newest file first."""
    try:
        rows = _up_read(
            "SELECT file_name, country_code, numbers, app_name, price_per_otp, prefix, "
            "uploaded_at FROM combos WHERE folder_name=? ORDER BY id DESC", (folder_name,))
    except Exception as e:
        logger.debug(f"folder_files({folder_name!r}): {e}")
        rows = []
    out, seen = [], {}
    for fname, cc, nums_json, app, price, prefix, up_at in rows:
        try:
            nums = json.loads(nums_json or "[]")
        except Exception:
            nums = []
        if fname not in seen:
            meta = {"file_name": fname, "total": 0, "countries": [], "app": app,
                    "price": price, "prefix": prefix, "uploaded_at": up_at}
            seen[fname] = meta
            out.append(meta)
        meta = seen[fname]
        meta["total"] += len(nums)
        if cc not in meta["countries"]:
            meta["countries"].append(cc)
        if not meta["prefix"] and prefix:
            meta["prefix"] = prefix
    return out


def file_rows(folder_name, file_name):
    """Stock rows behind one file: [(cc, combo_index, numbers, app, price, prefix)]."""
    sql = ("SELECT country_code, combo_index, numbers, app_name, price_per_otp, prefix "
           "FROM combos WHERE folder_name=? AND file_name IS ?")
    try:
        raw = _up_read(sql, (folder_name, file_name))
    except Exception as e:
        logger.debug(f"file_rows({folder_name!r},{file_name!r}): {e}")
        raw = []
    rows = []
    for cc, ci, nums_json, app, price, prefix in raw:
        try:
            nums = json.loads(nums_json or "[]")
        except Exception:
            nums = []
        rows.append((cc, ci, nums, app, price, prefix))
    return rows


def file_exists(folder_name, file_name):
    """True when this folder already holds a file with that display name."""
    if not file_name:
        return False
    try:
        return bool(_up_read("SELECT 1 FROM combos WHERE folder_name=? AND file_name=? LIMIT 1",
                             (folder_name, file_name)))
    except Exception:
        return False


def _file_label(file_name):
    """Human label for a file; legacy rows without a name get a placeholder."""
    return html_mod.escape(str(file_name)) if file_name else "<i>unnamed file</i>"


def show_upload_home(chat_id, msg_id=None, notice=None, page=0):
    """Upload hub: add a folder, or open one to manage its .txt files."""
    folders = list_folders()
    total = sum(c for _n, c in folders)
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 0
    pages = max(1, (len(folders) + UP_FOLDERS_PER_PAGE - 1) // UP_FOLDERS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    start = page * UP_FOLDERS_PER_PAGE
    chunk = folders[start:start + UP_FOLDERS_PER_PAGE]
    lines = [f"{pe('upload', chr(0x1F4E4))} <b>UPLOAD NUMBER</b>",
             "\u2501" * 19,
             f"{pe('archive', chr(0x1F4C2))} <b>Folders:</b> {len(folders)}  \u00b7  "
             f"{pe('stats', chr(0x1F4CA))} <b>Numbers:</b> {total}"]
    if pages > 1:
        lines.append(f"Page {page + 1}/{pages}")
    if notice:
        lines.append(notice)
    if not folders:
        lines.append("")
        lines.append("No folders yet \u2014 tap <b>\U0001F4C1 Add Folder</b> to create your first one.")
    else:
        lines.append("")
        lines.append("Pick a folder to see its .txt files.")

    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(ibtn("\U0001F4C1 Add Folder", callback_data="up_folder_new",
                    style="success", icon="plus"))
    for idx, (name, _cnt) in enumerate(chunk, start):
        markup.add(ibtn(f"\U0001F4C2 {name}", callback_data=f"up_f|{idx}",
                        style="primary", icon="file"))
    if pages > 1:
        pager = []
        if page > 0:
            pager.append(ibtn("\u25c0 Prev", callback_data=f"up_fp|{page - 1}",
                              style="primary", icon="back"))
        if page < pages - 1:
            pager.append(ibtn("Next \u25b6", callback_data=f"up_fp|{page + 1}", style="primary"))
        if pager:
            markup.row(*pager)
    markup.add(ibtn("Back", callback_data="admin_combos", style="danger", icon="back"))

    text = "\n".join(lines)
    if msg_id:
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
            return
        except Exception:
            pass
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


def show_folder_files(chat_id, msg_id, folder_name, notice=None, page=0):
    """File list of one folder, with Preview / Rename / Delete per file.

    Files are paged; only the current page contributes buttons, but
    nav["files"] keeps the *whole* list so an index still resolves after the
    admin opens a file detail screen (which cannot carry a page number).
    """
    files = folder_files(folder_name)
    nav = _UP_NAV.setdefault(chat_id, {"folder": None, "files": [], "folders": []})
    nav["folder"] = folder_name
    nav["files"] = [(folder_name, f["file_name"]) for f in files]

    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 0
    pages = max(1, (len(files) + UP_FILES_PER_PAGE - 1) // UP_FILES_PER_PAGE)
    page = max(0, min(page, pages - 1))
    nav["page"] = page
    start = page * UP_FILES_PER_PAGE
    chunk = files[start:start + UP_FILES_PER_PAGE]

    lines = [f"{pe('archive', chr(0x1F4C2))} <b>{html_mod.escape(folder_name)}</b>",
             "\u2501" * 19,
             f"{pe('file', chr(0x1F4C4))} <b>Files:</b> {len(files)}  \u00b7  "
             f"{pe('stats', chr(0x1F4CA))} <b>Numbers:</b> "
             f"{sum(f['total'] for f in files)}"]
    if pages > 1:
        lines.append(f"Page {page + 1}/{pages}")
    if notice:
        lines.append(notice)
    _folder_rate = folder_price(folder_name)
    if files:
        lines.append("")
        for i, meta in enumerate(chunk, start + 1):
            flags = " ".join(_flag_for(cc) for cc in meta["countries"][:4]) or "\u2014"
            price = meta["price"] if meta["price"] is not None else _folder_rate
            price_txt = f"${float(price):.4f}" if price is not None else "not set"
            when = (meta["uploaded_at"] or "")[:10]
            lines.append(f"<b>{i}. {_file_label(meta['file_name'])}</b>")
            lines.append(f"    {flags} \u00b7 {meta['total']} numbers \u00b7 "
                         f"{html_mod.escape(str(meta['app'] or 'WhatsApp'))} \u00b7 "
                         f"{price_txt} \u00b7 {when}")
    else:
        lines.append("")
        lines.append("No files in this folder yet \u2014 add a .txt to fill it.")

    markup = types.InlineKeyboardMarkup(row_width=1)
    for offset, meta in enumerate(chunk):
        idx = start + offset
        label = (meta["file_name"] or "unnamed")[:18]
        markup.row(
            ibtn(f"\U0001F441 {label}", callback_data=f"up_v|{idx}",
                 style="primary", icon="eye"),
            ibtn("Rename", callback_data=f"up_r|{idx}", style="success", icon="settings"),
            ibtn("Delete", callback_data=f"up_d|{idx}", style="danger", icon="trash"),
        )
    if pages > 1:
        pager = []
        if page > 0:
            pager.append(ibtn("\u25c0 Prev", callback_data=f"up_p|{page - 1}",
                              style="primary", icon="back"))
        if page < pages - 1:
            pager.append(ibtn("Next \u25b6", callback_data=f"up_p|{page + 1}",
                              style="primary"))
        if pager:
            markup.row(*pager)
    _fp_now = _folder_rate
    _fp_lbl = f"${_fp_now:.4f}" if _fp_now is not None else "not set"
    markup.add(ibtn(f"\U0001F4B0 Price per OTP ({_fp_lbl})",
                    callback_data="up_fprice", style="success", icon="dollar"))
    markup.add(ibtn("\u2795 Add another .txt file", callback_data="up_file_new",
                    style="success", icon="plus"))
    markup.add(ibtn("\U0001F5D1 Delete folder", callback_data="up_folder_del",
                    style="danger", icon="trash"))
    markup.add(ibtn("Back", callback_data="up_home", style="primary", icon="back"))

    text = "\n".join(lines)
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


def show_file_detail(chat_id, msg_id, folder_name, file_name):
    """One file: its metadata plus the first numbers, and its actions."""
    rows = file_rows(folder_name, file_name)
    nums, countries = [], []
    app, price, prefix = "WhatsApp", None, None
    for cc, _ci, ns, a, p, pre in rows:
        nums.extend(ns)
        if cc not in countries:
            countries.append(cc)
        app, price = a or app, (p if p is not None else price)
        prefix = prefix or pre
    if _positive_price(price) is None:
        # Rows without their own price are paid at the folder rate - show that,
        # not "not set", which looked like the file paid nothing.
        price = folder_price(folder_name)
    nav = _UP_NAV.setdefault(chat_id, {"folder": None, "files": [], "folders": []})
    nav["folder"] = folder_name
    try:
        idx = [i for i, (_f, n) in enumerate(nav["files"])
               if _f == folder_name and n == file_name][0]
    except (IndexError, ValueError):
        idx = None

    flags = " ".join(_flag_for(cc) for cc in countries) or "\u2014"
    lines = [f"{pe('file', chr(0x1F4C4))} <b>{_file_label(file_name)}</b>",
             "\u2501" * 19,
             f"{pe('archive', chr(0x1F4C2))} <b>Folder:</b> {html_mod.escape(folder_name)}",
             f"{pe('earth', chr(0x1F30D))} <b>Countries:</b> {flags} "
             f"({len(countries)})",
             f"{app_emoji_html(app)} <b>App:</b> {html_mod.escape(str(app))}",
             f"{pe('dollar', chr(0x1F4B5))} <b>Price/OTP:</b> "
             + (f"<code>${float(price):.4f}</code>" if price is not None else "<i>not set</i>"),
             f"{pe('num', chr(0x1F522))} <b>Prefix:</b> "
             + (f"<code>{html_mod.escape(str(prefix))}</code>" if prefix else "\u2014"),
             f"{pe('stats', chr(0x1F4CA))} <b>Numbers:</b> {len(nums)}",
             "\u2501" * 19]
    for i, n in enumerate(nums[:15], 1):
        lines.append(f"{i}. <code>{html_mod.escape(str(n))}</code>")
    if len(nums) > 15:
        lines.append(f"\u2026 and {len(nums) - 15} more")

    markup = types.InlineKeyboardMarkup(row_width=1)
    if idx is not None:
        _fpr = _positive_price(price)
        _fpr_lbl = f"${_fpr:.4f}" if _fpr is not None else "not set"
        markup.add(ibtn(f"\U0001F4B0 Change price/OTP ({_fpr_lbl})",
                        callback_data=f"up_fpricef|{idx}", style="success", icon="dollar"))
        markup.row(
            ibtn("Rename", callback_data=f"up_r|{idx}", style="success", icon="settings"),
            ibtn("Delete", callback_data=f"up_d|{idx}", style="danger", icon="trash"),
        )
    markup.add(ibtn("Back", callback_data="up_folder_open", style="primary", icon="back"))
    text = "\n".join(lines)
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


def delete_file(folder_name, file_name):
    """Delete one file and release every number it had assigned to a user.

    Releasing also clears the number_history rows of those numbers: the stock
    they belonged to is gone, so keeping them as "ever-assigned" would only
    poison the ledger of a file that no longer exists.
    """
    rows = file_rows(folder_name, file_name)
    assigned = _assigned_number_keys()
    released_keys = set()
    for _cc, _ci, nums, _a, _p, _pre in rows:
        for num in nums:
            key = _num_key(num)
            if key not in assigned:
                continue
            try:
                release_number(num)
                released_keys.add(key)
            except Exception as e:
                logger.warning(f"delete_file: release {num} failed: {e}")
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("DELETE FROM combos WHERE folder_name=? AND file_name IS ?",
                      (folder_name, file_name))
            for key in released_keys:
                c.execute("DELETE FROM number_history WHERE number=?", (key,))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return len(released_keys)


def rename_file(folder_name, old_name, new_name):
    """Rename a file inside one folder. Returns (ok, message)."""
    new_name = (new_name or "").strip().replace("|", "/")
    if not new_name:
        return False, "File name cannot be empty."
    if len(new_name) > 40:
        return False, "File name is too long \u2014 40 characters max."
    if new_name != old_name and file_exists(folder_name, new_name):
        return False, f"This folder already has a file named <b>{html_mod.escape(new_name)}</b>."
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("UPDATE combos SET file_name=? WHERE folder_name=? AND file_name IS ?",
                      (new_name, folder_name, old_name))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return True, new_name


def delete_folder(folder_name):
    """Delete every row in a folder. Returns the number of numbers removed."""
    rows = get_folder_rows(folder_name)
    removed = sum(len(r[2]) for r in rows)
    assigned = _assigned_number_keys()
    released_keys = set()
    for _cc, _ci, nums, *_rest in rows:
        for num in nums:
            key = _num_key(num)
            if key not in assigned:
                continue
            try:
                release_number(num)
                released_keys.add(key)
            except Exception as e:
                logger.warning(f"delete_folder: release {num} failed: {e}")
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("DELETE FROM combos WHERE folder_name=?", (folder_name,))
            c.execute("DELETE FROM stock_folders WHERE name=?", (folder_name,))
            for key in released_keys:
                c.execute("DELETE FROM number_history WHERE number=?", (key,))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return removed


# ──────────────────────────── upload wizard ────────────────────────────

def _up_state(user_id):
    """The upload wizard state dict for an admin, created on demand."""
    state = user_states.get(user_id)
    if not isinstance(state, dict):
        state = {}
        user_states[user_id] = state
    return state


def _up_store(chat_id, user_id, state):
    """Keep the wizard state reachable from both chat and user keys."""
    user_states[chat_id] = state
    user_states[user_id] = state


def _up_pending(state):
    """The parsed-but-unsaved file being confirmed by the admin.

    Created and stored on demand: the wizard steps mutate the returned dict
    (app, price, prefix), and handing back a throwaway {} silently dropped
    those answers when the pending entry was missing.
    """
    pending = state.get("up_pending")
    if not isinstance(pending, dict):
        pending = {}
        state["up_pending"] = pending
    return pending


def parse_txt_numbers(text):
    """Split a .txt payload into digit-only numbers, deduped, order preserved.

    One number per line is the documented format, but admins paste all sorts of
    things: CSV-ish lines, comma/semicolon lists, "+234 803 123 4567" spacing,
    an index in front of the number. Long digit runs are taken as numbers on
    their own; otherwise the line's runs are glued back together, so a spaced
    number is not read as four numbers.
    """
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        runs = re.findall(r'\d+', line)
        if not runs:
            continue
        longs = [r for r in runs if 7 <= len(r) <= 15]
        if longs:
            candidates = longs
        else:
            joined = "".join(runs)
            candidates = [joined] if 7 <= len(joined) <= 15 else [
                r for r in runs if 5 <= len(r) <= 15]
        for digits in candidates:
            digits = digits.strip()
            if digits.startswith("00") and len(digits) > 11:
                digits = digits[2:]          # 0044… -> 44…
            if 5 <= len(digits) <= 15 and digits not in out:
                out.append(digits)
    return out


def group_numbers_by_country(numbers):
    """({cc: [digits]}, skipped) — numbers whose country cannot be resolved."""
    groups, skipped = {}, 0
    for digits in numbers:
        try:
            cc = detect_country_from_number(digits)
        except Exception:
            cc = None
        if not cc:
            skipped += 1
            continue
        groups.setdefault(cc, []).append(digits)
    return groups, skipped


def show_upload_countries(chat_id, msg_id, state):
    """Detected countries of the uploaded file — confirm or override."""
    pending = _up_pending(state)
    groups = pending.get("groups") or {}
    lines = [f"{pe('checkmark', chr(0x2705))} <b>FILE PARSED</b>",
             "\u2501" * 19,
             f"{pe('file', chr(0x1F4C4))} <b>File:</b> {_file_label(pending.get('file_name'))}",
             f"{pe('archive', chr(0x1F4C2))} <b>Folder:</b> "
             f"{html_mod.escape(str(pending.get('folder') or '\u2014'))}",
             f"{pe('stats', chr(0x1F4CA))} <b>Numbers:</b> "
             f"{sum(len(v) for v in groups.values())}",
             f"{pe('earth', chr(0x1F30D))} <b>Countries detected:</b> {len(groups)}"]
    for cc, nums in list(groups.items())[:10]:
        lines.append(f"  {_flag_for(cc)} {html_mod.escape(str(_country_name(cc)))} \u2014 {len(nums)}")
    if pending.get("skipped"):
        lines.append(f"{pe('warning_yellow', chr(0x26A0))} Skipped (no country match): "
                     f"{pending['skipped']}")
    lines.append("\u2501" * 19)
    lines.append("Confirm the countries above, or set one country code for every "
                 "number in this file.")

    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(ibtn("Confirm countries", callback_data="up_cc_ok", style="success", icon="checkmark"))
    markup.add(ibtn("Set country manually", callback_data="up_cc_manual", style="primary", icon="earth"))
    markup.add(ibtn("Cancel", callback_data="up_cancel", style="danger", icon="cross"))
    text = "\n".join(lines)
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


def show_upload_apps(chat_id, msg_id, state):
    """App picker for the file being added (default WhatsApp)."""
    pending = _up_pending(state)
    total = sum(len(v) for v in (pending.get("groups") or {}).values())
    markup = types.InlineKeyboardMarkup(row_width=2)
    for app in COMBO_APPS:
        markup.add(ibtn(app, callback_data=f"up_app|{app}", style="primary", icon_id=app_icon_id(app)))
    markup.add(ibtn("Custom App", callback_data="up_app_custom", style="success", icon="fire"))
    markup.add(ibtn("Cancel", callback_data="up_cancel", style="danger", icon="cross"))
    text = (f"{pe('fire', chr(0x1F525))} <b>SELECT APP</b>\n"
            + "\u2501" * 19 + "\n"
            f"{pe('archive', chr(0x1F4C2))} <b>Folder:</b> "
            f"{html_mod.escape(str(pending.get('folder') or '\u2014'))}\n"
            f"{pe('file', chr(0x1F4C4))} <b>File:</b> {_file_label(pending.get('file_name'))}\n"
            f"{pe('stats', chr(0x1F4CA))} <b>Numbers:</b> {total}\n\n"
            f"{pe('dollar', chr(0x1F4B5))} Next: app, then the price per OTP.")
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


def show_upload_price(chat_id, msg_id, state):
    """Price prompt after the app is picked. A price is required: there is no
    global default anywhere, the file pays exactly what the admin types here."""
    pending = _up_pending(state)
    folder = pending.get("folder")
    current = folder_price(folder) if folder else None
    markup = types.InlineKeyboardMarkup(row_width=1)
    if current is not None:
        markup.add(ibtn(f"Keep folder price (${current:.4f})",
                        callback_data="up_price_keep", style="primary", icon="dollar"))
    markup.add(ibtn("Cancel", callback_data="up_cancel", style="danger", icon="cross"))
    text = (f"{pe('fire', chr(0x1F525))} <b>APP:</b> "
            f"{html_mod.escape(str(pending.get('app') or 'WhatsApp'))}\n\n"
            f"{pe('dollar', chr(0x1F4B5))} <b>PRICE PER OTP</b>\n"
            "Send the price per OTP for this file (e.g. <code>0.01</code>).\n"
            "This is the rate users are credited at, so it is required.")
    if current is not None:
        text += (f"\n\nThis folder is at <code>${current:.4f}</code> \u2014 "
                 "tap the button to reuse it.")
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


def show_upload_prefix(chat_id, msg_id, state):
    """Prefix confirmation — auto-detected, editable."""
    pending = _up_pending(state)
    prefix = pending.get("prefix")
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(ibtn(f"Keep {prefix}" if prefix else "No prefix",
                    callback_data="up_prefix_keep", style="success", icon="checkmark"))
    markup.add(ibtn("Cancel", callback_data="up_cancel", style="danger", icon="cross"))
    text = (f"{pe('num', chr(0x1F522))} <b>PREFIX</b>\n\n"
            f"Detected prefix: " + (f"<code>{html_mod.escape(str(prefix))}</code>"
                                    if prefix else "<i>none</i>") + "\n\n"
            "Send a prefix to show users (e.g. <code>234</code>), or keep the detected one.")
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


def _stock_number_keys():
    """Digits-only keys of every number currently sitting in stock."""
    keys = set()
    try:
        for (nums_json,) in _up_read("SELECT numbers FROM combos"):
            try:
                for n in json.loads(nums_json or "[]"):
                    k = _num_key(n)
                    if k:
                        keys.add(k)
            except Exception:
                continue
    except Exception as e:
        logger.debug(f"_stock_number_keys: {e}")
    return keys


def save_uploaded_file(pending, admin_id):
    """Write a parsed .txt into stock, one row per country. Never broadcasts.

    Numbers already present anywhere in stock are skipped: re-uploading the same
    .txt (or a file overlapping another folder) used to store the same lines
    twice, and the allocator could then hand one line to two different users.
    """
    folder = pending.get("folder")
    file_name = pending.get("file_name")
    groups = pending.get("groups") or {}
    app = pending.get("app") or "WhatsApp"
    price = _positive_price(pending.get("price"))
    if price is None and folder:
        price = folder_price(folder)
    prefix = pending.get("prefix")
    if not folder or not groups:
        return 0, 0
    if price is None:
        # Never write stock that has no admin-set price — it would be served free.
        logger.warning(f"save_uploaded_file: no price for {folder!r}/{file_name!r} - refused")
        return 0, 0
    # The first priced upload defines the folder's rate, so the folder screen
    # and "Keep folder price" have one admin number to show from then on.
    if folder_price(folder) is None:
        _set_folder_rate(folder, price)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    known = _stock_number_keys()
    cleaned = {}
    for cc, nums in groups.items():
        kept = []
        for n in nums:
            key = _num_key(n)
            if not key or key in known:
                continue
            known.add(key)
            kept.append(str(n))
        if kept:
            cleaned[cc] = kept
    if not cleaned:
        # Nothing new, but a re-upload is also how a file's rate gets changed:
        # write the price onto the rows that are already there.
        if price is None:
            return 0, 0
        return 0, set_file_price(folder, file_name, price)
    saved = 0
    updated = 0
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            if price is not None:
                existing = c.execute("SELECT numbers FROM combos "
                                     "WHERE folder_name=? AND file_name IS ?",
                                     (folder, file_name)).fetchall()
                updated = _count_numbers(existing)
                c.execute("UPDATE combos SET price_per_otp=? "
                          "WHERE folder_name=? AND file_name IS ?",
                          (price, folder, file_name))
            for cc, nums in cleaned.items():
                c.execute("SELECT MAX(combo_index) FROM combos WHERE country_code=?", (cc,))
                max_idx = c.fetchone()[0]
                next_idx = 1 if max_idx is None else max_idx + 1
                c.execute(
                    "INSERT INTO combos (country_code, combo_index, numbers, app_name, "
                    "price_per_otp, folder_name, prefix, file_name, uploaded_by, uploaded_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (cc, next_idx, json.dumps(nums), app, price, folder,
                     prefix or detect_prefix(nums), file_name, admin_id, stamp))
                saved += len(nums)
            c.execute("INSERT OR IGNORE INTO stock_folders (name, created_by, created_at) "
                      "VALUES (?, ?, ?)", (folder, admin_id, stamp))
            conn.commit()
        finally:
            conn.close()
    _persist_db()
    return saved, updated


def notify_admins_new_stock(folder, file_name):
    """Admin-only 'new stock' note. Carries no numbers and no per-file counts."""
    try:
        admins = get_all_admins() or [ADMIN_ID]
    except Exception:
        admins = [ADMIN_ID]
    text = (f"{pe('upload', chr(0x1F4E4))} <b>NEW STOCK ADDED</b>\n"
            f"{pe('archive', chr(0x1F4C2))} Folder: {html_mod.escape(str(folder))}\n"
            f"{pe('file', chr(0x1F4C4))} File: {_file_label(file_name)}")
    for aid in admins:
        try:
            bot.send_message(aid, text, parse_mode="HTML")
        except Exception:
            pass


def _up_finish(chat_id, msg_id, state, user_id):
    """Save the pending file, then show the folder's file list again."""
    pending = _up_pending(state)
    folder, file_name = pending.get("folder"), pending.get("file_name")
    price = _positive_price(pending.get("price"))
    if price is None and folder:
        price = folder_price(folder)
    if folder and price is None:
        # A file with no price would be paid at nothing — ask for the price.
        state["step"] = "up_price"
        _up_store(chat_id, user_id, state)
        bot.send_message(chat_id, f"{pe('warning_yellow', chr(0x26A0))} <b>PRICE REQUIRED</b>\n\n"
                                  "Send the price per OTP for this file (e.g. <code>0.01</code>) "
                                  "before it is saved:", parse_mode="HTML")
        return
    saved, priced = save_uploaded_file(pending, user_id)
    state.pop("up_pending", None)
    state.pop("step", None)
    _up_store(chat_id, user_id, state)
    if not folder:
        show_upload_home(chat_id, msg_id)
        return
    price_txt = f" \u00b7 <code>${price:.4f}</code> / OTP" if price is not None else ""
    if saved:
        notice = (f"\n{pe('checkmark', chr(0x2705))} <b>Saved {saved} numbers</b> "
                  f"to {_file_label(file_name)}{price_txt}.")
    elif priced:
        notice = (f"\n{pe('checkmark', chr(0x2705))} <b>Price updated</b> to "
                  f"<code>${price:.4f}</code> on {priced} existing rows of "
                  f"{_file_label(file_name)}.")
    else:
        notice = (f"\n{pe('warning_yellow', chr(0x26A0))} <b>Nothing new to add</b> \u2014 "
                  f"every number in {_file_label(file_name)} is already in stock.")
    show_folder_files(chat_id, msg_id, folder, notice=notice)
    if saved:
        notify_admins_new_stock(folder, file_name)
        _dispatch_stock_broadcast(pending, saved)


def _dispatch_stock_broadcast(pending, saved):
    """Push the 'New Stock Added' card to users after a successful upload.

    This call site is the whole point: save_uploaded_file() only writes rows, so
    the broadcast function existed but was never invoked - nothing ever reached
    users. It runs in a thread so the admin's upload screen returns instantly.
    """
    try:
        groups = pending.get("groups") or {}
        app = pending.get("app") or "WhatsApp"
        price = pending.get("price")
        folder = pending.get("folder")
        first_cc = list(groups.keys())[0] if groups else None
        t = threading.Thread(
            target=broadcast_stock_update,
            kwargs={"country_code": first_cc, "app_name": app,
                    "number_count": int(saved or 0), "price": price,
                    "folder_name": folder, "groups": groups},
            daemon=True)
        t.start()
        logger.info(f"[STOCK BROADCAST] dispatched for {folder} ({saved} numbers)")
    except Exception as e:
        logger.error(f"stock broadcast dispatch failed: {e}")


def _up_resolve_file(call, idx):
    """(folder, file_name) for a callback index, or None when the list changed."""
    chat_id = call.message.chat.id if call.message else call.from_user.id
    nav = _up_nav(call.from_user.id, chat_id)
    files = nav.get("files") or []
    try:
        folder, file_name = files[int(idx)]
    except (IndexError, TypeError, ValueError):
        bot.answer_callback_query(call.id, "List changed \u2014 open the folder again.",
                                  show_alert=True)
        return None
    return folder, file_name


def up_callback(call):
    """All upload-wizard callbacks (folder/file navigation and confirmation)."""
    data = call.data or ""
    user_id = call.from_user.id
    chat_id = call.message.chat.id if call.message else user_id
    msg_id = call.message.message_id if call.message else None
    state = _up_state(user_id)
    nav = _up_nav(user_id, chat_id)

    if not is_admin(user_id):
        bot.answer_callback_query(call.id, "\u274c Admins only.", show_alert=True)
        return

    if data == "up_home":
        show_upload_home(chat_id, msg_id)
        return

    if data.startswith("up_p|"):
        if not nav.get("folder"):
            show_upload_home(chat_id, msg_id)
            return
        show_folder_files(chat_id, msg_id, nav["folder"],
                          page=data.split("|", 1)[1])
        return

    if data.startswith("up_fp|"):
        show_upload_home(chat_id, msg_id, page=data.split("|", 1)[1])
        return

    if data == "up_folder_new":
        state["step"] = "up_folder_name"
        _up_store(chat_id, user_id, state)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="up_home", style="danger", icon="cross"))
        text = (f"{pe('archive', chr(0x1F4C2))} <b>NEW FOLDER</b>\n\n"
                "Send the folder name (1\u201340 characters).\n"
                "Example: <code>All In One</code>")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("up_f|"):
        try:
            name = list_folders()[int(data.split("|", 1)[1])][0]
        except (IndexError, TypeError, ValueError):
            bot.answer_callback_query(call.id, "Folder list changed \u2014 reopen Upload.",
                                      show_alert=True)
            show_upload_home(chat_id, msg_id)
            return
        show_folder_files(chat_id, msg_id, name)
        return

    if data == "up_folder_open":
        if not nav.get("folder"):
            show_upload_home(chat_id, msg_id)
            return
        show_folder_files(chat_id, msg_id, nav["folder"], page=nav.get("page", 0))
        return

    if data == "up_file_new":
        if not nav.get("folder"):
            show_upload_home(chat_id, msg_id)
            return
        state["up_folder"] = nav["folder"]
        state["step"] = "up_file_name"
        _up_store(chat_id, user_id, state)
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(ibtn("Use the .txt file's own name", callback_data="up_file_autoname",
                        style="primary", icon="file"))
        markup.add(ibtn("Cancel", callback_data="up_folder_open", style="danger", icon="cross"))
        text = (f"{pe('file', chr(0x1F4C4))} <b>NEW .TXT FILE</b>\n\n"
                f"Folder: <b>{html_mod.escape(nav['folder'])}</b>\n\n"
                "Send the display name for this file (1\u201340 characters), "
                "or tap below to use the uploaded file's own name.")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data == "up_file_autoname":
        folder = state.get("up_folder") or nav.get("folder")
        if not folder:
            show_upload_home(chat_id, msg_id)
            return
        state["up_folder"] = folder
        state["up_file_name"] = None          # resolved from the upload itself
        state["step"] = "up_wait_file"
        _up_store(chat_id, user_id, state)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="up_folder_open", style="danger", icon="cross"))
        text = (f"{pe('upload', chr(0x1F4E4))} <b>UPLOAD .TXT</b>\n\n"
                f"Folder: <b>{html_mod.escape(folder)}</b>\n\n"
                "Send the <b>.txt</b> file now (one number per line, any country).\n"
                "Only .txt is accepted.")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data == "up_cc_ok":
        pending = _up_pending(state)
        if not pending.get("groups"):
            bot.answer_callback_query(call.id, "Session expired \u2014 upload again.",
                                      show_alert=True)
            show_upload_home(chat_id, msg_id)
            return
        state["step"] = "up_app"
        _up_store(chat_id, user_id, state)
        show_upload_apps(chat_id, msg_id, state)
        return

    if data == "up_cc_manual":
        if not _up_pending(state).get("groups"):
            bot.answer_callback_query(call.id, "Session expired \u2014 upload again.",
                                      show_alert=True)
            show_upload_home(chat_id, msg_id)
            return
        state["step"] = "up_country_code"
        _up_store(chat_id, user_id, state)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="up_cancel", style="danger", icon="cross"))
        text = ("\U0001F30D <b>SET COUNTRY</b>\n\n"
                "Send the country code for every number in this file "
                "(e.g. <code>234</code> for Nigeria, <code>1</code> for USA).")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("up_app|"):
        app = data.split("|", 1)[1]
        if not _up_pending(state).get("groups"):
            bot.answer_callback_query(call.id, "Session expired \u2014 upload again.",
                                      show_alert=True)
            show_upload_home(chat_id, msg_id)
            return
        _up_pending(state)["app"] = app
        state["step"] = "up_price"
        _up_store(chat_id, user_id, state)
        show_upload_price(chat_id, msg_id, state)
        return

    if data == "up_app_custom":
        state["step"] = "up_custom_app"
        _up_store(chat_id, user_id, state)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="up_cancel", style="danger", icon="cross"))
        text = (f"{pe('fire', chr(0x1F525))} <b>CUSTOM APP</b>\n\n"
                "Type the app / service name (e.g. <code>MegaPari</code>).")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data == "up_price_keep":
        pending = _up_pending(state)
        if not pending.get("groups"):
            bot.answer_callback_query(call.id, "Session expired \u2014 upload again.",
                                      show_alert=True)
            show_upload_home(chat_id, msg_id)
            return
        price = folder_price(pending.get("folder"))
        if price is None:
            bot.answer_callback_query(call.id, "This folder has no price yet "
                                               "\u2014 send one.", show_alert=True)
            return
        pending["price"] = price
        state["step"] = "up_prefix"
        _up_store(chat_id, user_id, state)
        show_upload_prefix(chat_id, msg_id, state)
        return

    if data == "up_fprice":
        folder = nav.get("folder")
        if not folder:
            show_upload_home(chat_id, msg_id)
            return
        state["up_price_target"] = ("folder", folder)
        state["step"] = "up_folder_price"
        _up_store(chat_id, user_id, state)
        cur = folder_price(folder)
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(ibtn("Cancel", callback_data="up_folder_open",
                        style="danger", icon="cross"))
        text = (f"{pe('dollar', chr(0x1F4B5))} <b>PRICE PER OTP</b>\n\n"
                f"{pe('archive', chr(0x1F4C2))} <b>Folder:</b> "
                f"{html_mod.escape(str(folder))}\n"
                f"{pe('dollar', chr(0x1F4B5))} <b>Current:</b> "
                + (f"<code>${cur:.4f}</code>" if cur is not None else "<i>not set</i>")
                + "\n\nSend the price per OTP for <b>every number in this folder</b> "
                  "(e.g. <code>0.01</code>):")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("up_fpricef|"):
        resolved = _up_resolve_file(call, data.split("|", 1)[1])
        if not resolved:
            return
        folder, fname = resolved
        state["up_price_target"] = ("file", folder, fname)
        state["step"] = "up_file_price"
        _up_store(chat_id, user_id, state)
        cur = file_price(folder, fname)
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(ibtn("Cancel", callback_data="up_folder_open",
                        style="danger", icon="cross"))
        text = (f"{pe('dollar', chr(0x1F4B5))} <b>PRICE PER OTP</b>\n\n"
                f"{pe('file', chr(0x1F4C4))} <b>File:</b> {_file_label(fname)}\n"
                f"{pe('dollar', chr(0x1F4B5))} <b>Current:</b> "
                + (f"<code>${cur:.4f}</code>" if cur is not None else "<i>not set</i>")
                + "\n\nSend the price per OTP for <b>this file only</b> "
                  "(e.g. <code>0.01</code>):")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data == "up_prefix_keep":
        if not _up_pending(state).get("groups"):
            bot.answer_callback_query(call.id, "Session expired \u2014 upload again.",
                                      show_alert=True)
            show_upload_home(chat_id, msg_id)
            return
        _up_finish(chat_id, msg_id, state, user_id)
        return

    if data == "up_cancel":
        state.pop("step", None)
        state.pop("up_pending", None)
        state.pop("up_folder", None)
        _up_store(chat_id, user_id, state)
        bot.answer_callback_query(call.id, "Cancelled.")
        if nav.get("folder"):
            show_folder_files(chat_id, msg_id, nav["folder"], page=nav.get("page", 0))
        else:
            show_upload_home(chat_id, msg_id)
        return

    if data.startswith("up_v|"):
        target = _up_resolve_file(call, data.split("|", 1)[1])
        if target:
            show_file_detail(chat_id, msg_id, target[0], target[1])
        return

    if data.startswith("up_r|"):
        target = _up_resolve_file(call, data.split("|", 1)[1])
        if not target:
            return
        state["step"] = "up_rename"
        state["up_target"] = target
        _up_store(chat_id, user_id, state)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="up_folder_open", style="danger", icon="cross"))
        text = (f"{pe('settings', chr(0x2699))} <b>RENAME FILE</b>\n\n"
                f"Current: {_file_label(target[1])}\n\n"
                "Send the new display name (1\u201340 characters).")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("up_d|"):
        target = _up_resolve_file(call, data.split("|", 1)[1])
        if not target:
            return
        state["up_delete_file"] = target
        _up_store(chat_id, user_id, state)
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(ibtn("Yes, delete it", callback_data="up_d_yes", style="danger", icon="trash"))
        markup.add(ibtn("Cancel", callback_data="up_folder_open", style="primary", icon="back"))
        text = (f"{pe('trash', chr(0x1F5D1))} <b>DELETE FILE?</b>\n\n"
                f"{_file_label(target[1])} will be removed from "
                f"<b>{html_mod.escape(target[0])}</b>.\n"
                "Any number from it already assigned to a user is released first.")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data == "up_d_yes":
        target = state.get("up_delete_file")
        state.pop("up_delete_file", None)
        _up_store(chat_id, user_id, state)
        if not target:
            bot.answer_callback_query(call.id, "Nothing to delete.", show_alert=True)
            show_upload_home(chat_id, msg_id)
            return
        released = delete_file(target[0], target[1])
        bot.answer_callback_query(call.id, f"File deleted ({released} numbers released).")
        show_folder_files(chat_id, msg_id, target[0])
        return

    if data == "up_folder_del":
        folder = nav.get("folder")
        if not folder:
            show_upload_home(chat_id, msg_id)
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(ibtn("Yes, delete the folder", callback_data="up_folder_del_yes",
                        style="danger", icon="trash"))
        markup.add(ibtn("Cancel", callback_data="up_folder_open", style="primary", icon="back"))
        text = (f"{pe('trash', chr(0x1F5D1))} <b>DELETE FOLDER?</b>\n\n"
                f"<b>{html_mod.escape(folder)}</b> and every file inside it will be "
                "removed, and their numbers released.")
        try:
            bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id,
                                  parse_mode="HTML", reply_markup=markup)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        return

    if data == "up_folder_del_yes":
        folder = nav.get("folder")
        if not folder:
            show_upload_home(chat_id, msg_id)
            return
        removed = delete_folder(folder)
        nav["folder"] = None
        nav["files"] = []
        bot.answer_callback_query(call.id, f"Folder deleted ({removed} numbers).")
        show_upload_home(chat_id, msg_id,
                         notice=f"\n{pe('checkmark', chr(0x2705))} Deleted "
                                f"<b>{html_mod.escape(folder)}</b>.")
        return

    # Unknown upload callback: fall back to the hub rather than dead-ending.
    show_upload_home(chat_id, msg_id)


def get_all_combos():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT country_code, combo_index, app_name FROM combos ORDER BY country_code, combo_index")
    rows = c.fetchall()
    conn.close()
    return rows

def delete_combo(country_code, combo_index=None):
    # The connection was opened and the lock released before the DELETE ran,
    # so the statement executed against a cursor nobody was guarding and the
    # handle was leaked when anything failed. Keep it all inside one lock.
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            if combo_index:
                c.execute("DELETE FROM combos WHERE country_code=? AND combo_index=?", (country_code, combo_index))
            else:
                c.execute("DELETE FROM combos WHERE country_code=?", (country_code,))
            conn.commit()
        finally:
            conn.close()
    try:
        invalidate_app_lookup()
    except Exception:
        pass

def get_available_numbers(country_code, combo_index=1, user_id=None):
    all_numbers = get_combo(country_code, combo_index, user_id)
    if not all_numbers:
        return []
    used_numbers = set()
    conn = sqlite3.connect(DB_PATH)
    try:
        c = conn.cursor()
        c.execute("SELECT assigned_number FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
        for (cell,) in c.fetchall():
            used_numbers.update(k for k in (_num_key(p) for p in _split_assigned(cell)) if k)
        # Exclude numbers ever assigned to another user (user_id=None excludes all history)
        c.execute("SELECT DISTINCT number, user_id FROM number_history")
        for hnum, huid in c.fetchall():
            if hnum and (user_id is None or huid != user_id):
                used_numbers.add(_num_key(hnum))
    finally:
        conn.close()
    return [num for num in all_numbers if _num_key(num) not in used_numbers]

def credit_unmatched_otp():
    """Count an OTP that matched no user against the admin on the leaderboard.

    Unowned traffic still proves the panels work, so it is credited to the
    primary admin id and shown in the admin panel's OTP breakdown.
    """
    try:
        admin_id = get_all_admins()[0] if get_all_admins() else ADMIN_ID
    except Exception:
        admin_id = ADMIN_ID
    try:
        with _db_lock:
            conn = _get_conn()
            c = conn.cursor()
            c.execute("INSERT INTO otp_counts (user_id, count) VALUES (?, 1) "
                      "ON CONFLICT(user_id) DO UPDATE SET count = count + 1",
                      (admin_id,))
            conn.commit()
            conn.close()
    except Exception as e:
        logger.warning(f"credit_unmatched_otp failed: {e}")

def log_otp(number, otp, full_message, assigned_to=None, panel=None, app_name=None):
    """Store one received OTP and its traffic hit.

    `app_name` is the app the caller already resolved (panel originator, stock
    app, complaint-free fallbacks). It used to be thrown away and recomputed
    with detect_service(full_message), which returns nothing for the many SMS
    bodies that never spell out the brand — so otp_logs and the Traffic screen
    filled up with literal "unknown" routes.
    """
    service = normalize_app_label(app_name, full_message, number)
    # One canonical value for "this SMS had no code", so every screen and
    # export shows the same thing instead of a mix of "" / N/A / none.
    otp = str(otp or '').strip()
    if not has_otp_code(otp):
        otp = 'N/A'
    country_name, iso, _ = get_country_info(number)
    if not country_name or country_name == "Unknown":
        country_name = iso if iso and iso != "UN" else "Unknown"
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("INSERT INTO otp_logs (number, otp, full_message, timestamp, assigned_to, service, country, panel) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                  (number, otp, full_message, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), assigned_to, service, country_name, panel))
        conn.commit()
        conn.close()
    # Traffic + unmatched accounting happen outside the insert lock.
    log_traffic(service, country_name)
    if not assigned_to:
        credit_unmatched_otp()

def get_otp_logs_for_number(number, limit=5):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    if number:
        c.execute("SELECT otp, full_message, timestamp FROM otp_logs WHERE number=? ORDER BY id DESC LIMIT ?", (number, limit))
    else:
        c.execute("SELECT otp, full_message, timestamp FROM otp_logs ORDER BY id DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return rows

def get_total_otp_count():
    conn = sqlite3.connect(DB_PATH)
    try:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM otp_logs")
        return c.fetchone()[0] or 0
    finally:
        conn.close()

# Rolling window for the Traffic screen: only OTPs received inside the
# window are shown; anything older ages out on the next insert.
TRAFFIC_WINDOW_SECONDS = 3600

def _traffic_window_seconds():
    """Window length for the Traffic screen (admin-adjustable, in minutes)."""
    try:
        mins = float(get_setting('traffic_window_minutes') or 60)
    except (TypeError, ValueError):
        mins = 60.0
    if mins <= 0:
        mins = 60.0
    return int(mins * 60)

def _prune_traffic_events(c, window=None):
    """Drop traffic events that fell out of the rolling window."""
    try:
        cutoff = int(time.time()) - int(window or _traffic_window_seconds())
        c.execute("DELETE FROM traffic_events WHERE ts < ?", (cutoff,))
    except Exception as e:
        logger.debug(f"traffic prune skipped: {e}")

def log_traffic(app_name, country):
    """Record one received OTP for the rolling Traffic screen.

    Two writes on purpose: `traffic_log` is the lifetime counter keyed by
    (app_name, country), and `traffic_events` keeps the individual hits so
    the Traffic view can show only the last hour. Rows older than the window
    are deleted on every insert, so the table stays small no matter how much
    traffic comes through.

    The label is normalised here too (never "Unknown"/"unknown"/blank): this
    table is what the Traffic screen renders, and that is where the app name
    used to come out as "unknown".
    """
    app = normalize_app_label(app_name, None, None, use_stock=False)
    ctry = re.sub(r'\s+', ' ', str(country or '')).strip() or 'Unknown'
    if ctry.lower() in ('unknown', 'none', 'null', 'n/a', 'na', '-'):
        ctry = 'Unknown'
    try:
        with _db_lock:
            conn = _get_conn()
            c = conn.cursor()
            c.execute("INSERT INTO traffic_log (app_name, country, count) VALUES (?, ?, 1) "
                      "ON CONFLICT(app_name, country) DO UPDATE SET count = count + 1",
                      (app, ctry))
            c.execute("INSERT INTO traffic_events (app_name, country, ts) VALUES (?, ?, ?)",
                      (app, ctry, int(time.time())))
            _prune_traffic_events(c)
            conn.commit()
            conn.close()
    except Exception as e:
        logger.warning(f"log_traffic failed: {e}")

def _prune_stale_traffic(lock):
    """No-op kept for backwards compatibility (see log_traffic)."""
    return


def get_traffic_rows(limit=25):
    """Traffic rows inside the rolling window, with each entry's share.

    Rows     are merged case-insensitively ("WhatsApp" + "whatsapp" + "Whatsapp"
    are one route). Numeric sender IDs are valid service names and must not be
    collapsed into the generic "SMS" label.
    """
    window = _traffic_window_seconds()
    cutoff = int(time.time()) - window
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("SELECT app_name, country, COUNT(*) AS hits FROM traffic_events "
                  "WHERE ts >= ? GROUP BY LOWER(TRIM(app_name)), LOWER(TRIM(country)) "
                  "ORDER BY hits DESC, app_name ASC", (cutoff,))
        raw_rows = c.fetchall()
        # Share % is of all traffic in the window, not of the top-N slice
        # being rendered, or the percentages get inflated.
        c.execute("SELECT COUNT(*) FROM traffic_events WHERE ts >= ?", (cutoff,))
        total = c.fetchone()[0] or 0
    except Exception as e:
        logger.debug(f"get_traffic_rows error: {e}")
        raw_rows = []
        total = 0
    conn.close()

    merged = {}
    order = []
    for app, ctry, cnt in raw_rows:
        raw_app = str(app or '').strip()
        numeric_sender = _numeric_sender_label(raw_app)
        label = numeric_sender or (
            'SMS' if is_junk_app_label(raw_app) else _pretty_label(raw_app))
        label = label or 'SMS'
        ctry_l = re.sub(r'\s+', ' ', str(ctry or '')).strip()
        key = (label.lower(), ctry_l.lower())
        if key not in merged:
            merged[key] = [label, ctry_l or 'Unknown', 0]
            order.append(key)
        merged[key][2] += (cnt or 0)
        # Prefer the properly capitalised spelling for the route's label.
        if label[:1].isupper() and merged[key][0][:1].islower():
            merged[key][0] = label

    merged_rows = sorted(((merged[k][0], merged[k][1], merged[k][2]) for k in order),
                         key=lambda r: (-r[2], r[0].lower()))
    out = []
    for app, ctry, cnt in merged_rows[:limit]:
        pct = (cnt / total * 100.0) if total else 0.0
        out.append((app, ctry, cnt, pct))
    return out, total


def _epoch_from_ts(ts):
    """Epoch seconds from the timestamp formats otp_logs stores, else None."""
    raw = str(ts or '').strip().replace('T', ' ').split('.')[0][:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(raw, fmt).timestamp())
        except Exception:
            continue
    return None


def backfill_app_labels(limit=200000):
    """Repair rows saved before the label fix.

    Older builds wrote literal "unknown" (and blank / "Unknown") into
    otp_logs.service, traffic_events.app_name and traffic_log.app_name — that
    is the "traffic says unknown" the owner still sees after upgrading. This
    rewrites those rows using the same resolver the live path uses, merges the
    duplicates and returns a small report.
    """
    stats = {'otp_logs': 0, 'events': 0, 'log_rows': 0, 'remaining': 0}
    junk_sql = ("(service IS NULL OR TRIM(service)='' OR LOWER(TRIM(service)) IN "
                "('unknown','none','null','nil','na','n/a','sms','info',"
                "'notify','notification','sender','-'))")
    try:
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                # 1) otp_logs: the historical source of truth for one OTP.
                c.execute(f"SELECT id, number, service, full_message FROM otp_logs "
                          f"WHERE {junk_sql} ORDER BY id DESC LIMIT ?", (limit,))
                fixes = c.fetchall()
                for row_id, number, _old, body in fixes:
                    label = normalize_app_label('', body, number)
                    if is_junk_app_label(label):
                        label = 'SMS'
                    c.execute("UPDATE otp_logs SET service=? WHERE id=?", (label, row_id))
                    stats['otp_logs'] += 1

                # 2) traffic_events: rebuild the rolling window from otp_logs.
                window = _traffic_window_seconds()
                cutoff = int(time.time()) - window
                c.execute("DELETE FROM traffic_events")
                _bf_cutoff = (datetime.now() - timedelta(minutes=int(window // 60) + 10)
                              ).strftime("%Y-%m-%d %H:%M:%S")
                c.execute("SELECT number, service, country, timestamp FROM otp_logs "
                          "WHERE timestamp >= ?", (_bf_cutoff,))
                for number, service, country, ts in c.fetchall():
                    epoch = _epoch_from_ts(ts)
                    if epoch is None or epoch < cutoff:
                        continue
                    label = normalize_app_label(service, '', number)
                    ctry = re.sub(r'\s+', ' ', str(country or '')).strip() or 'Unknown'
                    if ctry.lower() in ('unknown', 'none', 'null', 'n/a', 'na', '-'):
                        ctry = 'Unknown'
                    c.execute("INSERT INTO traffic_events (app_name, country, ts) "
                              "VALUES (?, ?, ?)", (label, ctry, epoch))
                    stats['events'] += 1

                # 3) traffic_log: re-key junk routes onto the real app for that
                #    country (most common non-junk label), else "SMS".
                c.execute("SELECT app_name, country, count FROM traffic_log "
                          "WHERE app_name IS NULL OR TRIM(app_name)='' OR "
                          "LOWER(TRIM(app_name)) IN ('unknown','none','null','nil',"
                          "'na','n/a','sms','info','notify','notification','sender','-')")
                junk_rows = c.fetchall()
                for app, country, count in junk_rows:
                    c.execute("SELECT app_name, SUM(count) AS hits FROM traffic_log "
                              "WHERE LOWER(TRIM(country)) = LOWER(TRIM(?)) AND "
                              "app_name IS NOT NULL AND TRIM(app_name) <> '' AND "
                              "LOWER(TRIM(app_name)) NOT IN ('unknown','none','null',"
                              "'nil','na','n/a','sms','info','notify','notification',"
                              "'sender','-') "
                              "GROUP BY LOWER(TRIM(app_name)) ORDER BY hits DESC LIMIT 1",
                              (str(country or ''),))
                    best = c.fetchone()
                    target = _pretty_label(best[0]) if best and best[0] else 'SMS'
                    target = target or 'SMS'
                    c.execute("DELETE FROM traffic_log WHERE app_name IS ? AND country IS ?",
                              (app, country))
                    c.execute("INSERT INTO traffic_log (app_name, country, count) VALUES (?, ?, ?) "
                              "ON CONFLICT(app_name, country) DO UPDATE SET count = count + excluded.count",
                              (target, country, count or 0))
                    stats['log_rows'] += 1

                c.execute("SELECT COUNT(*) FROM traffic_events WHERE app_name IS NULL OR "
                          "TRIM(app_name)='' OR LOWER(TRIM(app_name))='unknown'")
                stats['remaining'] = c.fetchone()[0] or 0
                c.execute("SELECT COUNT(*) FROM otp_logs WHERE " + junk_sql)
                stats['remaining'] += c.fetchone()[0] or 0
                conn.commit()
            finally:
                conn.close()
        logger.info(f"[LABELS] backfill done: {stats}")
    except Exception as e:
        logger.warning(f"backfill_app_labels failed: {e}")
    return stats


def traffic_grade(pct):
    """Map a traffic share percentage to High / Medium / Low / Poor."""
    try:
        p = float(pct)
    except (TypeError, ValueError):
        return "Poor"
    if p >= 35:
        return "High"
    if p >= 15:
        return "Medium"
    if p >= 5:
        return "Low"
    return "Poor"

def grade_emoji(grade):
    """Coloured marker for a traffic grade so it reads at a glance."""
    return {
        "High": "\U0001F7E2",    # green
        "Medium": "\U0001F7E1",  # yellow
        "Low": "\U0001F7E0",     # orange
        "Poor": "\U0001F534",    # red
    }.get(grade, "\u25CF")

def get_unmatched_otp_count():
    """OTPs that matched no user (credited to the admin on the leaderboard)."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("SELECT COUNT(*) FROM otp_logs WHERE assigned_to IS NULL")
        n = c.fetchone()[0] or 0
    except Exception:
        n = 0
    conn.close()
    return n

def log_user_activity(user_id, action, details=""):
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("INSERT INTO user_activity (user_id, action, details, timestamp) VALUES (?, ?, ?, ?)",
                  (user_id, action, details,
                   datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning(f"Activity log failed: {e}")

def get_force_sub_channels(enabled_only=True):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    if enabled_only:
        c.execute("SELECT id, channel_url, description FROM force_sub_channels WHERE enabled=1")
    else:
        c.execute("SELECT id, channel_url, description FROM force_sub_channels")
    rows = c.fetchall()
    conn.close()
    return rows

def add_force_sub_channel(channel_url, description=""):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("INSERT INTO force_sub_channels (channel_url, description, enabled) VALUES (?, ?, 1)",
                  (channel_url.strip(), description.strip()))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def delete_force_sub_channel(channel_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM force_sub_channels WHERE id=?", (channel_id,))
    changed = c.rowcount > 0
    conn.commit()
    conn.close()
    return changed

def toggle_force_sub_channel(channel_id):
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("UPDATE force_sub_channels SET enabled = 1 - enabled WHERE id=?", (channel_id,))
            conn.commit()
        finally:
            conn.close()

def get_methods_by_country(country_code=None):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    if country_code:
        c.execute("SELECT id, country_code, method_name, solution, added_by, added_at FROM methods WHERE country_code=? ORDER BY method_name", (country_code,))
    else:
        c.execute("SELECT id, country_code, method_name, solution, added_by, added_at FROM methods ORDER BY country_code, method_name")
    rows = c.fetchall()
    conn.close()
    return rows

def add_method(country_code, method_name, solution, admin_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("INSERT INTO methods (country_code, method_name, solution, added_by) VALUES (?, ?, ?, ?)",
                  (country_code, method_name.strip(), solution.strip(), admin_id))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def delete_method(method_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM methods WHERE id=?", (method_id,))
    deleted = c.rowcount > 0
    conn.commit()
    conn.close()
    return deleted

def get_all_methods_grouped():
    methods = get_methods_by_country()
    grouped = defaultdict(list)
    for m_id, cc, name, solution, added_by, added_at in methods:
        grouped[cc].append((name, solution))
    return grouped

def get_referral_count(user_id):
    conn = sqlite3.connect(DB_PATH)
    try:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=?", (user_id,))
        return c.fetchone()[0] or 0
    finally:
        conn.close()

def get_top_referrers(limit=10):
    conn = sqlite3.connect(DB_PATH)
    try:
        c = conn.cursor()
        c.execute("SELECT referrer_id, COUNT(*) as cnt, SUM(?) as total_reward FROM referrals WHERE reward_claimed=1 GROUP BY referrer_id ORDER BY cnt DESC LIMIT ?",
                  (get_referral_reward(), limit))
        return c.fetchall()
    finally:
        conn.close()

def process_referral(referrer_id, referred_id):
    if referrer_id == referred_id:
        return False
    referrer = get_user(referrer_id)
    if not referrer or is_banned(referrer_id):
        return False
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT 1 FROM referrals WHERE referred_id=?", (referred_id,))
    if c.fetchone():
        conn.close()
        return False
    try:
        c.execute("INSERT INTO referrals (referrer_id, referred_id) VALUES (?, ?)", (referrer_id, referred_id))
        conn.commit()
        log_user_activity(referrer_id, "referral", f"Referred user {referred_id} (reward after {get_referral_threshold()} OTPs)")
        return True
    except Exception:
        conn.rollback()
        return False
    finally:
        conn.close()

def credit_referral_otp(user_id):
    """Count an OTP received by a user (leaderboard) and pay the referrer at the threshold."""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        # Always count the OTP for the leaderboard, referred or not
        c.execute("INSERT INTO otp_counts (user_id, count) VALUES (?, 1) ON CONFLICT(user_id) DO UPDATE SET count = count + 1", (user_id,))
        c.execute("SELECT referrer_id FROM referrals WHERE referred_id=?", (user_id,))
        row = c.fetchone()
        if not row:
            conn.commit()
            conn.close()
            return
        referrer_id = row[0]
        c.execute("SELECT count FROM otp_counts WHERE user_id=?", (user_id,))
        otp_n = c.fetchone()[0]
        c.execute("SELECT reward_claimed FROM referrals WHERE referred_id=?", (user_id,))
        claimed = c.fetchone()[0]
        if otp_n >= get_referral_threshold() and not claimed:
            c.execute("UPDATE referrals SET reward_claimed=1 WHERE referred_id=?", (user_id,))
            referrer = get_user(referrer_id)
            if referrer and not is_banned(referrer_id):
                # Atomic add, same transaction - no lost update if the referrer
                # is earning from two invites at once.
                c.execute("UPDATE users SET balance = COALESCE(balance, 0) + ? WHERE user_id = ?",
                          (get_referral_reward(), referrer_id))
                log_user_activity(referrer_id, "referral_reward", f"Earned ${get_referral_reward():.2f} — user {user_id} hit {get_referral_threshold()} OTPs")
                conn.commit()
                conn.close()
                try:
                    bot.send_message(referrer_id, f"{pe('fire', '🎉')} <b>Referral reward!</b>\nYour invite received {get_referral_threshold()} OTPs — you earned <b>${get_referral_reward():.2f}</b>.", parse_mode="HTML")
                except Exception:
                    pass
                return
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"credit_referral_otp error: {e}")


def get_ngn_amount(usd):
    try:
        return usd * get_ngn_rate()
    except Exception:
        return 0.0

# Reject wizard state is keyed by USER, not chat: any other callback that
# cleared the chat-keyed user_states mid-wizard used to strand the reject.
_PENDING_REJECT = {}  # user_id -> req_id


def _wd_first(details, keys):
    """First non-empty value among *keys* (withdrawal details are stored under
    several alias names depending on the method that collected them)."""
    for k in keys:
        v = details.get(k)
        if v not in (None, ""):
            return str(v)
    return ""

def format_withdrawal_notification(user_id, amount, method, details, req_id):
    """Build the full withdrawal notification with user info + payment details."""
    u = get_user(user_id)
    uname = (u[1] if u and len(u) > 1 else "") or ""
    tname = (u[2] if u and len(u) > 2 else "") or ""
    tg_line = f"{html_mod.escape(tname)}" if tname else "N/A"
    if uname:
        tg_line += f" (@{html_mod.escape(uname)})"
    details = details or {}
    # Account numbers arrive under different keys per method (Opay phone,
    # UPI id, bank account number, wallet address). Resolve every alias so
    # the admin always SEES the account number instead of a blank/N/A.
    phone = html_mod.escape(_wd_first(details, (
        "phone", "account_number", "others_account", "withdraw_phone",
        "number", "account", "acct", "acct_no", "account_no")))
    upi = html_mod.escape(_wd_first(details, ("upi_id", "withdraw_upi", "upi")))
    address = html_mod.escape(_wd_first(details, (
        "address", "withdraw_address", "wallet", "crypto_address",
        "usdt_address", "bep20")))
    full_name = html_mod.escape(_wd_first(details, (
        "full_name", "account_holder", "holder", "withdraw_name",
        "others_holder", "name", "beneficiary")))
    bank = html_mod.escape(_wd_first(details, (
        "bank_name", "others_bank", "bank", "ifsc_bank")))
    currency = html_mod.escape(_wd_first(details, ("currency", "others_currency")))
    # A key is only "already shown" when its VALUE made it onto the screen.
    # Key-name exclusion dropped the loser of an alias match - {usdt_address:
    # TXyz, bep20: 0xdead} surfaced only TXyz and swallowed 0xdead whole.
    _surfaced = {phone, upi, address, full_name, bank}
    _structural = {"extras", "currency", "others_currency"}
    extras = details.get("extras", {}) if isinstance(details.get("extras", {}), dict) else {}
    # Any detail field we did not surface explicitly still gets shown, so no
    # account field is silently dropped from the admin's view.
    leftover = {k: v for k, v in details.items()
                if k not in _structural and v not in (None, "")
                and not isinstance(v, dict)
                and html_mod.escape(str(v)) not in _surfaced}
    if leftover:
        extras = {**leftover, **extras}
    extras_str = ""
    if extras:
        extras_str = "\n".join(f"{html_mod.escape(str(k).replace('_', ' ').title())}: {html_mod.escape(str(v))}" for k, v in extras.items() if v)
    rate = get_ngn_rate()
    ngn = get_ngn_amount(amount)
    msg = (
        f"\U0001F4B3 <b>NEW WITHDRAWAL REQUEST</b>\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"\U0001F464 <b>Telegram:</b> {tg_line}\n"
        f"\U0001F194 <b>User ID:</b> <code>{user_id}</code>\n"
        f"\U0001F4D3 <b>Account Name:</b> {full_name or 'N/A'}\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"\U0001F4B0 <b>Amount (USD):</b> ${amount:.2f}\n"
        f"\U0001F4B1 <b>Rate:</b> 1 USD = \u20A6{rate:,.2f}\n"
        f"\U0001F1F3\U0001F1EC <b>Amount (NGN):</b> \u20A6{ngn:,.2f}\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"\U0001F3E6 <b>Method:</b> {html_mod.escape(method.upper())}\n"
    )
    if currency:
        msg += f"\U0001F4B2 <b>Currency:</b> {currency}\n"
    if phone:
        msg += f"\U0001F4F1 <b>Account No:</b> <code>{phone}</code>\n"
    if upi:
        msg += f"\U0001F4F1 <b>UPI ID:</b> <code>{upi}</code>\n"
    if bank:
        msg += f"\U0001F3E6 <b>Bank:</b> {bank}\n"
    if address:
        msg += f"\U0001F4DD <b>Address:</b> <code>{address}</code>\n"
    if extras_str:
        msg += extras_str + "\n"
    # Last resort: nothing recognised, so dump whatever keys we do have. An
    # admin must never receive a withdrawal with no account number on it.
    if not (phone or upi or address or full_name or bank):
        for k, v in (details or {}).items():
            if v not in (None, "", {}) and not isinstance(v, dict):
                msg += (f"\n<b>{html_mod.escape(str(k).replace('_', ' ').title())}:</b> "
                        f"<code>{html_mod.escape(str(v))}</code>")
    msg += f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n\U0001F194 <b>Request:</b> <code>{req_id}</code>"
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        ibtn("\u2705 APPROVE", callback_data=f"wd_approve|{req_id}", style="success", icon="checkmark"),
        ibtn("\u274C REJECT", callback_data=f"wd_reject|{req_id}", style="danger", icon="cross"),
    )
    return msg, kb

def notify_admin_withdrawal(user_id, amount, method, details, req_id):
    """Send the withdrawal notification with Approve/Reject buttons to all admins."""
    try:
        msg, kb = format_withdrawal_notification(user_id, amount, method, details, req_id)
    except Exception as e:
        logger.error(f"Withdrawal notify format error: {e}")
        msg = f"\U0001F4B3 New withdrawal: ${amount:.2f} via {method} from <code>{user_id}</code> (req {req_id})"
        kb = None
    for admin in get_all_admins():
        try:
            bot.send_message(admin, msg, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            logger.error(f"Withdrawal notify failed for admin {admin}: {e}")

def create_withdrawal_request(user_id, amount, method, details):
    details = details or {}
    req_id = str(uuid.uuid4())[:8]
    status = "pending"
    timestamp = datetime.now().isoformat()
    phone = details.get("phone") or details.get("upi_id") or ""
    full_name = details.get("full_name") or details.get("account_holder") or ""
    address = details.get("address") or ""
    extras = {k: v for k, v in details.items()
              if k not in ("phone", "full_name", "address") and v not in (None, "")}
    if extras:
        if address:
            extras["address"] = address
        address = json.dumps(extras, ensure_ascii=False)
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("""INSERT INTO withdrawal_requests
                (id, user_id, amount, status, payment_method, phone, full_name, address, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (req_id, user_id, amount, status, method, phone, full_name, address, timestamp))
            conn.commit()
        finally:
            conn.close()
    log_user_activity(user_id, "withdrawal_requested", f"{method} ${amount:.2f}")
    return req_id

def get_pending_withdrawals():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, user_id, amount, payment_method, timestamp FROM withdrawal_requests WHERE status='pending'")
    rows = c.fetchall()
    conn.close()
    return rows

def approve_withdrawal(req_id, admin_id, reason=""):
    # The whole read-modify-write runs inside the lock: taking the lock only
    # around connect() left the balance check and both UPDATEs unprotected.
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT user_id, amount FROM withdrawal_requests WHERE id=? AND status='pending'", (req_id,))
            row = c.fetchone()
            if not row:
                return False, "Not found"
            user_id, amount = row
            # Check and subtract in one statement. Reading the balance, comparing
            # it, then writing back let two approvals of the same request (double
            # tap on the admin button) both pass the check and both debit, so the
            # balance went negative and the money left twice.
            c.execute("UPDATE users SET balance = COALESCE(balance, 0) - ? "
                      "WHERE user_id = ? AND COALESCE(balance, 0) >= ?",
                      (amount, user_id, amount))
            if c.rowcount == 0:
                conn.rollback()
                return False, "Insufficient balance"
            c.execute("UPDATE withdrawal_requests SET status='approved', admin_id=?, admin_reason=?, processed_at=CURRENT_TIMESTAMP WHERE id=?",
                      (admin_id, reason, req_id))
            conn.commit()
            row2 = c.execute("SELECT COALESCE(balance, 0) FROM users WHERE user_id=?", (user_id,)).fetchone()
            new_balance = float(row2[0]) if row2 else 0.0
            try:
                c.execute("INSERT INTO balance_ledger "
                          "(user_id, amount, balance_after, reason, number, service, otp, timestamp) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                          (user_id, -float(amount), new_balance, "withdrawal", None, None, req_id,
                           datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
            except Exception as ledger_err:
                logger.warning(f"withdrawal ledger write failed: {ledger_err}")
        except Exception as e:
            logger.error(f"approve_withdrawal failed: {e}")
            try:
                conn.rollback()
            except Exception:
                pass
            return False, "Error"
        finally:
            conn.close()
    log_user_activity(user_id, "withdrawal_approved", f"Amount: ${amount:.2f}")
    return True, new_balance

def reject_withdrawal(req_id, admin_id, reason):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        try:
            c.execute("UPDATE withdrawal_requests SET status='rejected', admin_id=?, admin_reason=?, processed_at=CURRENT_TIMESTAMP WHERE id=? AND status='pending'",
                      (admin_id, reason, req_id))
            if c.rowcount == 0:
                conn.close()
                return False, "Not found"
            c.execute("SELECT user_id, amount FROM withdrawal_requests WHERE id=?", (req_id,))
            row = c.fetchone()
            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"reject_withdrawal failed: {e}")
            try:
                conn.close()
            except Exception:
                pass
            return False, "Error"
    if row:
        log_user_activity(row[0], "withdrawal_rejected", f"Reason: {reason}")
    return True, "Rejected"

def get_total_payouts():
    """Total money paid out: sum of every approved withdrawal."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("SELECT COALESCE(SUM(amount), 0) FROM withdrawal_requests WHERE status='approved'")
        total = c.fetchone()[0] or 0.0
    except Exception:
        total = 0.0
    conn.close()
    try:
        return float(total)
    except (TypeError, ValueError):
        return 0.0


def get_pending_withdrawals_count():
    """How many withdrawal requests are still waiting on an admin."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("SELECT COUNT(*) FROM withdrawal_requests WHERE status='pending'")
        n = c.fetchone()[0] or 0
    except Exception:
        n = 0
    conn.close()
    return int(n)


def get_panel_health(panel_name):
    """OTP health for one panel from otp_logs (no new tables).

    Returns {'total', 'today', 'last_ts'}; an unknown panel reads as zeroed
    rather than raising, so the panel screens never break on a fresh DB.
    """
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        c.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN timestamp LIKE ? THEN 1 ELSE 0 END),
                   MAX(timestamp)
            FROM otp_logs
            WHERE COALESCE(NULLIF(panel, ''), 'IVASMS Live') = ?
        """, (today + '%', panel_name))
        row = c.fetchone()
    except Exception:
        row = None
    conn.close()
    if not row:
        return {'total': 0, 'today': 0, 'last_ts': None}
    return {'total': row[0] or 0, 'today': row[1] or 0, 'last_ts': row[2]}


def _panel_test_card(chat_id, panel_name, login_type, username, cfg=None):
    """Detailed CONNECTED card shown after a successful panel test (Fix 6)."""
    ph = get_panel_health(panel_name)
    sess = ""
    try:
        sess = (cfg or {}).get("sesskey") or (cfg or {}).get("session_cookie") or ""
    except Exception:
        sess = ""
    if not sess:
        sess = str(username or "")
    sess_disp = (sess[:8] + "...") if len(sess) > 8 else (sess or "session cookie")
    text = (f"{pe('checkmark', '\u2705')} <b>{html_mod.escape(str(panel_name))}</b> \u2014 CONNECTED\n"
            + "\u2501" * 19 + "\n"
            f"\u2022 Type: <b>{html_mod.escape(str(login_type or 'api').upper())}</b>\n"
            f"\u2022 Login: <b>OK</b>\n"
            f"\u2022 Sesskey: <code>{html_mod.escape(sess_disp)}</code>\n"
            f"\u2022 Last OTP: <code>{html_mod.escape(str(ph.get('last_ts') or 'never'))}</code>\n"
            f"\u2022 Total OTPs from panel: <b>{ph.get('total', 0)}</b>\n"
            f"\u2022 Today: <b>{ph.get('today', 0)}</b>\n"
            + "\u2501" * 19)
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Back", callback_data="nav_back", style="primary", icon="back"))
    try:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        logger.warning(f"panel test card failed: {e}")


def get_dashboard_stats():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    _day_cutoff = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    c.execute("SELECT COUNT(DISTINCT user_id) FROM user_activity WHERE timestamp > ?",
              (_day_cutoff,))
    active_users_24h = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM users WHERE is_banned=0")
    total_users = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM otp_logs")
    total_otps = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM otp_logs WHERE timestamp LIKE ?", (datetime.now().strftime("%Y-%m-%d") + '%',))
    otps_today = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM users WHERE is_banned=1")
    banned = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM users WHERE assigned_number IS NOT NULL AND assigned_number != ''")
    active_assign = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM combos")
    combos = c.fetchone()[0] or 0
    # Panel / unmatched breakdown for the detailed dashboard
    try:
        c.execute("SELECT COUNT(*) FROM otp_logs WHERE assigned_to IS NULL")
        unmatched = c.fetchone()[0] or 0
    except Exception:
        unmatched = 0
    try:
        c.execute("SELECT COUNT(*) FROM otp_logs WHERE timestamp LIKE ?", (datetime.now().strftime("%Y-%m-%d") + '%',))
        otps_today = c.fetchone()[0] or otps_today
    except Exception:
        pass
    conn.close()
    panel_rows, _p_total = get_otp_panel_summary()
    return {
        'active_users_24h': active_users_24h,
        'total_users': total_users,
        'total_otps': total_otps,
        'otps_today': otps_today,
        'banned_users': banned,
        'active_assignments': active_assign,
        'total_combos': combos,
        'unmatched_otps': unmatched,
        'panel_count': len(panel_rows),
        'top_panel': (panel_rows[0][0] if panel_rows else None),
    }

def get_otp_panel_summary():
    """Group otp_logs by panel, newest activity first.

    Returns (rows, total) where each row is
    (panel, total, otps_today, first_ts, last_ts).
    """
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        c.execute("""
            SELECT COALESCE(NULLIF(panel, ''), 'IVASMS Live') AS p,
                   COUNT(*) AS total,
                   SUM(CASE WHEN timestamp LIKE ? THEN 1 ELSE 0 END) AS today,
                   MIN(timestamp) AS first_ts,
                   MAX(timestamp) AS last_ts
            FROM otp_logs
            GROUP BY p
            ORDER BY total DESC
        """, (today + '%',))
        rows = c.fetchall()
    except Exception:
        rows = []
    conn.close()
    return rows, sum(r[1] or 0 for r in rows)

def get_panel_day_detail(panel, limit=40):
    """Per-day rollup for one panel: date, total, first and last OTP time."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("""
            SELECT substr(timestamp, 1, 10) AS day,
                   COUNT(*) AS total,
                   MIN(timestamp) AS first_ts,
                   MAX(timestamp) AS last_ts
            FROM otp_logs
            WHERE COALESCE(NULLIF(panel, ''), 'IVASMS Live') = ?
            GROUP BY day
            ORDER BY day DESC
            LIMIT 30
        """, (panel,))
        rows = c.fetchall()
    except Exception:
        rows = []
    conn.close()
    return rows

def get_panel_recent_otps(panel, limit=15):
    """Most recent OTP rows for one panel (time, number, service, country)."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("""
            SELECT timestamp, number, otp, service, country
            FROM otp_logs
            WHERE COALESCE(NULLIF(panel, ''), 'IVASMS Live') = ?
            ORDER BY id DESC
            LIMIT ?
        """, (panel, limit))
        rows = c.fetchall()
    except Exception:
        rows = []
    conn.close()
    return rows

def get_uptime():
    delta = datetime.now() - BOT_START_TIME
    days = delta.days
    hours = delta.seconds // 3600
    minutes = (delta.seconds % 3600) // 60
    seconds = delta.seconds % 60
    if days:
        return f"{days}d {hours}h {minutes}m {seconds}s"
    return f"{hours}h {minutes}m {seconds}s"

# =========================== COUNTRY MAP ===========================
COUNTRY_CODES = {
    "1": ("USA/Canada", "US"), "7": ("Russia", "RU"), "20": ("Egypt", "EG"),
    "27": ("South Africa", "ZA"), "30": ("Greece", "GR"), "31": ("Netherlands", "NL"),
    "32": ("Belgium", "BE"), "33": ("France", "FR"), "34": ("Spain", "ES"),
    "36": ("Hungary", "HU"), "39": ("Italy", "IT"), "40": ("Romania", "RO"),
    "41": ("Switzerland", "CH"), "43": ("Austria", "AT"), "44": ("United Kingdom", "GB"),
    "45": ("Denmark", "DK"), "46": ("Sweden", "SE"), "47": ("Norway", "NO"),
    "48": ("Poland", "PL"), "49": ("Germany", "DE"), "51": ("Peru", "PE"),
    "52": ("Mexico", "MX"), "53": ("Cuba", "CU"), "54": ("Argentina", "AR"),
    "55": ("Brazil", "BR"), "56": ("Chile", "CL"), "57": ("Colombia", "CO"),
    "58": ("Venezuela", "VE"), "60": ("Malaysia", "MY"), "61": ("Australia", "AU"),
    "62": ("Indonesia", "ID"), "63": ("Philippines", "PH"), "64": ("New Zealand", "NZ"),
    "65": ("Singapore", "SG"), "66": ("Thailand", "TH"), "81": ("Japan", "JP"),
    "82": ("South Korea", "KR"), "84": ("Vietnam", "VN"), "86": ("China", "CN"),
    "90": ("Turkey", "TR"), "91": ("India", "IN"), "92": ("Pakistan", "PK"),
    "93": ("Afghanistan", "AF"), "94": ("Sri Lanka", "LK"), "95": ("Myanmar", "MM"),
    "98": ("Iran", "IR"), "211": ("South Sudan", "SS"), "212": ("Morocco", "MA"),
    "213": ("Algeria", "DZ"), "216": ("Tunisia", "TN"), "218": ("Libya", "LY"),
    "220": ("Gambia", "GM"), "221": ("Senegal", "SN"), "222": ("Mauritania", "MR"),
    "223": ("Mali", "ML"), "224": ("Guinea", "GN"), "225": ("Ivory Coast", "CI"),
    "226": ("Burkina Faso", "BF"), "227": ("Niger", "NE"), "228": ("Togo", "TG"),
    "229": ("Benin", "BJ"), "230": ("Mauritius", "MU"), "231": ("Liberia", "LR"),
    "232": ("Sierra Leone", "SL"), "233": ("Ghana", "GH"), "234": ("Nigeria", "NG"),
    "235": ("Chad", "TD"), "236": ("Central African Rep", "CF"), "237": ("Cameroon", "CM"),
    "238": ("Cape Verde", "CV"), "239": ("Sao Tome", "ST"), "240": ("Equatorial Guinea", "GQ"),
    "241": ("Gabon", "GA"), "242": ("Congo", "CG"), "243": ("DR Congo", "CD"),
    "244": ("Angola", "AO"), "245": ("Guinea-Bissau", "GW"), "248": ("Seychelles", "SC"),
    "249": ("Sudan", "SD"), "250": ("Rwanda", "RW"), "251": ("Ethiopia", "ET"),
    "252": ("Somalia", "SO"), "253": ("Djibouti", "DJ"), "254": ("Kenya", "KE"),
    "255": ("Tanzania", "TZ"), "256": ("Uganda", "UG"), "257": ("Burundi", "BI"),
    "258": ("Mozambique", "MZ"), "260": ("Zambia", "ZM"), "261": ("Madagascar", "MG"),
    "262": ("Reunion", "RE"), "263": ("Zimbabwe", "ZW"), "264": ("Namibia", "NA"),
    "265": ("Malawi", "MW"), "266": ("Lesotho", "LS"), "267": ("Botswana", "BW"),
    "268": ("Eswatini", "SZ"), "269": ("Comoros", "KM"), "350": ("Gibraltar", "GI"),
    "351": ("Portugal", "PT"), "352": ("Luxembourg", "LU"), "353": ("Ireland", "IE"),
    "354": ("Iceland", "IS"), "355": ("Albania", "AL"), "356": ("Malta", "MT"),
    "357": ("Cyprus", "CY"), "358": ("Finland", "FI"), "359": ("Bulgaria", "BG"),
    "370": ("Lithuania", "LT"), "371": ("Latvia", "LV"), "372": ("Estonia", "EE"),
    "373": ("Moldova", "MD"), "374": ("Armenia", "AM"), "375": ("Belarus", "BY"),
    "376": ("Andorra", "AD"), "377": ("Monaco", "MC"), "378": ("San Marino", "SM"),
    "380": ("Ukraine", "UA"), "381": ("Serbia", "RS"), "382": ("Montenegro", "ME"),
    "383": ("Kosovo", "XK"), "385": ("Croatia", "HR"), "386": ("Slovenia", "SI"),
    "387": ("Bosnia", "BA"), "389": ("North Macedonia", "MK"), "420": ("Czech Republic", "CZ"),
    "421": ("Slovakia", "SK"), "423": ("Liechtenstein", "LI"), "500": ("Falkland Islands", "FK"),
    "501": ("Belize", "BZ"), "502": ("Guatemala", "GT"), "503": ("El Salvador", "SV"),
    "504": ("Honduras", "HN"), "505": ("Nicaragua", "NI"), "506": ("Costa Rica", "CR"),
    "507": ("Panama", "PA"), "509": ("Haiti", "HT"), "591": ("Bolivia", "BO"),
    "592": ("Guyana", "GY"), "593": ("Ecuador", "EC"), "595": ("Paraguay", "PY"),
    "597": ("Suriname", "SR"), "598": ("Uruguay", "UY"), "670": ("Timor-Leste", "TL"),
    "673": ("Brunei", "BN"), "674": ("Nauru", "NR"), "675": ("Papua New Guinea", "PG"),
    "676": ("Tonga", "TO"), "677": ("Solomon Islands", "SB"), "678": ("Vanuatu", "VU"),
    "679": ("Fiji", "FJ"), "680": ("Palau", "PW"), "685": ("Samoa", "WS"),
    "686": ("Kiribati", "KI"), "687": ("New Caledonia", "NC"), "688": ("Tuvalu", "TV"),
    "689": ("French Polynesia", "PF"), "691": ("Micronesia", "FM"), "692": ("Marshall Islands", "MH"),
    "850": ("North Korea", "KP"), "852": ("Hong Kong", "HK"), "853": ("Macau", "MO"),
    "855": ("Cambodia", "KH"), "856": ("Laos", "LA"), "960": ("Maldives", "MV"),
    "961": ("Lebanon", "LB"), "962": ("Jordan", "JO"), "963": ("Syria", "SY"),
    "964": ("Iraq", "IQ"), "965": ("Kuwait", "KW"), "966": ("Saudi Arabia", "SA"),
    "967": ("Yemen", "YE"), "968": ("Oman", "OM"), "970": ("Palestine", "PS"),
    "971": ("UAE", "AE"), "972": ("Israel", "IL"), "973": ("Bahrain", "BH"),
    "974": ("Qatar", "QA"), "975": ("Bhutan", "BT"), "976": ("Mongolia", "MN"),
    "977": ("Nepal", "NP"), "992": ("Tajikistan", "TJ"), "993": ("Turkmenistan", "TM"),
    "994": ("Azerbaijan", "AZ"), "995": ("Georgia", "GE"), "996": ("Kyrgyzstan", "KG"),
    "998": ("Uzbekistan", "UZ"),
}

# Country flag emoji mapping (ISO code -> flag emoji)
COUNTRY_FLAGS = {
    'LAOS': '🇱🇦', 'LEBANON': '🇱🇧', 'NIGERIA': '🇳🇬', 'GHANA': '🇬🇭',
    'KENYA': '🇰🇪', 'SOUTH AFRICA': '🇿🇦', 'EGYPT': '🇪🇬', 'MOROCCO': '🇲🇦',
    'TUNISIA': '🇹🇳', 'ALGERIA': '🇩🇿', 'LIBYA': '🇱🇾', 'UAE': '🇦🇪',
    'SAUDI ARABIA': '🇸🇦', 'KUWAIT': '🇰🇼', 'QATAR': '🇶🇦', 'OMAN': '🇴🇲',
    'BAHRAIN': '🇧🇭', 'JORDAN': '🇯🇴', 'ISRAEL': '🇮🇱', 'TURKEY': '🇹🇷',
    'INDIA': '🇮🇳', 'PAKISTAN': '🇵🇰', 'BANGLADESH': '🇧🇩', 'SRI LANKA': '🇱🇰',
    'NEPAL': '🇳🇵', 'BHUTAN': '🇧🇹', 'MALDIVES': '🇲🇻', 'AFGHANISTAN': '🇦🇫',
    'PHILIPPINES': '🇵🇭', 'INDONESIA': '🇮🇩', 'MALAYSIA': '🇲🇾', 'SINGAPORE': '🇸🇬',
    'THAILAND': '🇹🇭', 'VIETNAM': '🇻🇳', 'CAMBODIA': '🇰🇭', 'MYANMAR': '🇲🇲',
    'USA': '🇺🇸', 'UK': '🇬🇧', 'CANADA': '🇨🇦', 'AUSTRALIA': '🇦🇺',
    'GERMANY': '🇩🇪', 'FRANCE': '🇫🇷', 'SPAIN': '🇪🇸', 'ITALY': '🇮🇹',
    'BRAZIL': '🇧🇷', 'MEXICO': '🇲🇽', 'ARGENTINA': '🇦🇷', 'COLOMBIA': '🇨🇴',
    'TANZANIA': '🇹🇿', 'UGANDA': '🇺🇬', 'RWANDA': '🇷🇼', 'DRC': '🇨🇩',
    'CONGO': '🇨🇬', 'ANGOLA': '🇦🇴', 'MOZAMBIQUE': '🇲🇿', 'ZIMBABWE': '🇿🇼',
    'ZAMBIA': '🇿🇲', 'MALAWI': '🇲🇼', 'MADAGASCAR': '🇲🇬',
}


# Name -> ISO2 aliases for countries/labels that appear in panel data but are
# not exact COUNTRY_CODES names. Resolved by country_flag() after COUNTRY_CODES.
_NAME_TO_ISO = {
    "RUSSIA": "RU", "USA/CANADA": "US", "UNITED STATES": "US", "AMERICA": "US",
    "UNITED KINGDOM": "GB", "GREAT BRITAIN": "GB", "ENGLAND": "GB",
    "UAE": "AE", "DUBAI": "AE", "DR CONGO": "CD", "DRC": "CD", "CONGO": "CG",
    "UK": "GB", "USA": "US", "U.S.": "US", "U.S.A.": "US", "CANADA": "CA",
    "IVORY COAST": "CI", "COTE D'IVOIRE": "CI", "CAPE VERDE": "CV",
    "SAO TOME": "ST", "EQUATORIAL GUINEA": "GQ", "GUINEA-BISSAU": "GW",
    "CENTRAL AFRICAN REP": "CF", "SOUTH SUDAN": "SS", "SWAZILAND": "SZ",
    "CZECH REPUBLIC": "CZ", "CZECHIA": "CZ", "NORTH MACEDONIA": "MK", "MACEDONIA": "MK",
    "BOSNIA": "BA", "KOSOVO": "XK", "REUNION": "RE", "PALESTINE": "PS",
    "TIMOR-LESTE": "TL", "EAST TIMOR": "TL", "IRAN": "IR", "SYRIA": "SY",
    "MOLDOVA": "MD", "BURMA": "MM", "TOGO": "TG",
    "BENIN": "BJ", "NIGER": "NE", "GAMBIA": "GM", "SENEGAL": "SN",
    "CHAD": "TD", "CAMEROON": "CM", "GABON": "GA",
    "ETHIOPIA": "ET", "SOMALIA": "SO", "DJIBOUTI": "DJ", "ERITREA": "ER",
    "SUDAN": "SD", "SOUTH KOREA": "KR", "KOREA": "KR", "NORTH KOREA": "KP",
    "HONG KONG": "HK", "MACAU": "MO", "TAIWAN": "TW", "VENEZUELA": "VE",
    "BOLIVIA": "BO", "PARAGUAY": "PY", "URUGUAY": "UY", "CHILE": "CL",
    "ECUADOR": "EC", "PERU": "PE", "GUATEMALA": "GT", "HONDURAS": "HN",
    "EL SALVADOR": "SV", "NICARAGUA": "NI", "COSTA RICA": "CR", "PANAMA": "PA",
    "CUBA": "CU", "DOMINICAN REPUBLIC": "DO", "PUERTO RICO": "PR", "JAMAICA": "JM",
    "HAITI": "HT", "TRINIDAD": "TT", "TRINIDAD AND TOBAGO": "TT", "BARBADOS": "BB",
    "BAHAMAS": "BS", "BELIZE": "BZ", "GUYANA": "GY", "SURINAME": "SR",
    "NEW ZEALAND": "NZ", "FIJI": "FJ", "PAPUA NEW GUINEA": "PG",
    "POLAND": "PL", "NETHERLANDS": "NL", "HOLLAND": "NL", "BELGIUM": "BE",
    "GREECE": "GR", "ROMANIA": "RO", "HUNGARY": "HU", "PORTUGAL": "PT",
    "SWEDEN": "SE", "NORWAY": "NO", "DENMARK": "DK", "FINLAND": "FI",
    "IRELAND": "IE", "ICELAND": "IS", "SWITZERLAND": "CH", "AUSTRIA": "AT",
    "UKRAINE": "UA", "BELARUS": "BY", "LITHUANIA": "LT", "LATVIA": "LV",
    "ESTONIA": "EE", "GEORGIA": "GE", "ARMENIA": "AM", "AZERBAIJAN": "AZ",
    "KAZAKHSTAN": "KZ", "UZBEKISTAN": "UZ", "TURKMENISTAN": "TM",
    "TAJIKISTAN": "TJ", "KYRGYZSTAN": "KG", "MONGOLIA": "MN", "CHINA": "CN",
    "JAPAN": "JP", "TANZANIA": "TZ",
    "EUROPE": "EU", "UNKNOWN": "UN",
}


def resolve_country_iso(value):
    """Resolve a country name, alias, ISO-2 code, dial code, or panel string
    (e.g. "NIGERIA - Melbet sep17") to its ISO-2 code; None if unresolved."""
    if not value:
        return None
    v = str(value).strip()
    if not v:
        return None
    up = v.upper().strip()
    # 1) Name aliases first (covers UK, UAE, DRC, CONGO, USA/Canada, ...)
    iso = _NAME_TO_ISO.get(up)
    if iso and iso != "UN":
        return iso
    # 2) ISO-2 code
    if len(v) == 2 and v.isalpha():
        return v.upper()
    # 3) Exact COUNTRY_CODES country name
    for _cc, (_name, _iso2) in COUNTRY_CODES.items():
        if _name.upper() == up:
            return _iso2
    # 4) Dialing code / phone number -- only when the input itself is numeric
    #    ("234", "+234", "2348099449578"), never digits scraped from text.
    stripped = v.lstrip('+')
    if stripped.isdigit():
        _cname, _iso2, _x = get_country_info(stripped)
        if _cname != "Unknown":
            return _iso2
    # 5) Panel strings like "NIGERIA - Melbet sep17": first alpha word
    m = re.match(r'([A-Za-z]{3,})', up)
    if m:
        word = m.group(1)
        iso = _NAME_TO_ISO.get(word)
        if iso and iso != "UN":
            return iso
        for _cc, (_name, _iso2) in COUNTRY_CODES.items():
            if _name.upper() == word:
                return _iso2
    return None


def country_flag(value):
    """Universal flag resolver: returns a premium flag emoji for a country
    name, ISO-2 code, or dialing code. Always returns something usable
    (\U0001f30d as last resort)."""
    if not value:
        return "\U0001f30d"
    up = str(value).strip().upper()
    # UK nations resolve to their own subdivision flag (premium emoji)
    if up in ("ENGLAND", "SCOTLAND", "WALES"):
        return pe(up.lower())
    iso = resolve_country_iso(value)
    if iso:
        return flag_emoji_html(iso)
    return "\U0001f30d"


def get_country_info(number):
    number = re.sub(r'\D', '', str(number))
    best = None
    for code in COUNTRY_CODES:
        if number.startswith(code) and (best is None or len(code) > len(best)):
            best = code
    if best:
        name, iso = COUNTRY_CODES[best]
        return name, iso, None
    return "Unknown", "UN", None

def detect_country_from_number(number):
    digits = re.sub(r'\D', '', str(number))
    if not digits:
        return None
    best = None
    for code in COUNTRY_CODES:
        if digits.startswith(code) and (best is None or len(code) > len(best)):
            best = code
    return best

def clean_number(number):
    return re.sub(r'\D', '', str(number))

def mask_number(number):
    """Full-number formatter. Kept under its old name because other modules
    call it, but nothing is masked any more: every card, DM and group post
    shows the whole number (dial code + all digits)."""
    return _mask_card_number(number)



_OTP_MONEY_RE = re.compile(
    r'(?:[$\u20ac\u00a3\u00a5\u20a6\u20b9]|USD|EUR|GBP|NGN|GHS|KES|ZAR|RMB|CAD|AUD)\s*\d[\d.,]*'
    r'|\d[\d.,]*\s*(?:USD|EUR|GBP|NGN|GHS|KES|ZAR|naira|dollars?|euros?|rupees?)',
    re.IGNORECASE)


def _strip_otp_noise(text):
    """Remove the numbers that are never a code: money, phones, big counts.

    "$1,200.00", "NGN 500", "+2348024126325" and "1,234,567" used to be read as
    the OTP on messages that carried no code at all.
    """
    out = str(text or '')
    out = _OTP_MONEY_RE.sub(' ', out)
    out = re.sub(r'\b\d{9,}\b', ' ', out)                 # phone / account numbers
    out = re.sub(r'\b\d{1,3}(?:,\d{3})+\b', ' ', out)   # 1,234,567
    return out


def extract_otp(message):
    """The verification code inside one SMS body, or "N/A" when there is none.

    Labelled codes win ("code is 1234", "G-123456", "<#> 482913"); only then
    does a bare 4-8 digit run count, and money / phone numbers are stripped
    first so an amount never masquerades as a code.
    """
    text = _strip_otp_noise(message)
    if not text.strip():
        return "N/A"
    labelled = (
        r'(?:code|c\u00f3digo|codigo|otp|pin|passcode|password|token|verification|verify|confirm)'
        r'\s*(?:is|:|=|-)?\s*([0-9]{3,4}[\s-]?[0-9]{3,4}|[0-9]{3,8})',
        r'(?:\u0631\u0645\u0632|\u0643\u0648\u062f|\u062a\u062d\u0642\u0642)\s*[:\uff1a]?\s*([0-9]{3,8})',
        r'\bG-([0-9]{4,8})\b',
        r'<#>\s*([0-9]{4,8})',
        r'#\s?([0-9]{4,8})\b',
    )
    for pat in labelled:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            code = re.sub(r'\D', '', m.group(1))
            if 3 <= len(code) <= 9:
                return code
    # Dashed / spaced codes ("451-025", "123 456"): do not reject a
    # trailing space or punctuation after the code.
    m = re.search(r'(?<!\d)(\d{3})[\s-](\d{3,4})(?!\d)', text)
    if m:
        return m.group(1) + m.group(2)
    m = re.search(r'(?<!\d)(\d{4,8})(?!\d)', text)
    if m:
        return m.group(1)
    return "N/A"

# ======================== TEMP EMAIL (mail.tm + temp-mail.io) ========================

def _te_requests_json(method, url, headers=None, body=None, timeout=15):
    """Requests wrapper returning (ok, parsed_json_or_error_text)."""
    try:
        r = requests.request(method, url, headers=headers, json=body, timeout=timeout)
        if r.status_code >= 400:
            return False, f"HTTP {r.status_code}"
        if not r.text:
            return True, {}
        try:
            return True, r.json()
        except ValueError:
            return True, {"raw": r.text}
    except Exception as e:
        logger.warning(f"TempEmail request {method} {url} failed: {e}")
        return False, str(e)

# ---------- mail.tm (primary: full bodies, accounts+tokens) ----------

def _mt_headers(token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h

def mt_get_domains():
    ok, data = _te_requests_json("GET", f"{MAILTM_BASE}/domains")
    if not ok:
        return []
    try:
        members = data.get("hydra:member") or data.get("member") or []
        return [d["domain"] for d in members if d.get("isActive", True)]
    except Exception:
        return []

def mt_create_account(username, domain, password):
    """Create a mail.tm account. Returns (token, account_id, None) or (None, None, error)."""
    address = f"{username}@{domain}"
    ok, data = _te_requests_json("POST", f"{MAILTM_BASE}/accounts",
                                 headers=_mt_headers(), body={"address": address, "password": password})
    if not ok:
        return None, None, data
    acct_id = data.get("id")
    ok2, tok = _te_requests_json("POST", f"{MAILTM_BASE}/token",
                                 headers=_mt_headers(), body={"address": address, "password": password})
    if not ok2:
        return None, None, tok
    return tok.get("token"), acct_id, None

def mt_list_messages(token, limit=10):
    ok, data = _te_requests_json("GET", f"{MAILTM_BASE}/messages?page=1",
                                 headers=_mt_headers(token))
    if not ok:
        return None
    members = data.get("hydra:member") or data.get("member") or []
    return members[:limit]

def mt_get_message(token, message_id):
    ok, data = _te_requests_json("GET", f"{MAILTM_BASE}/messages/{message_id}",
                                 headers=_mt_headers(token))
    return data if ok else None

def mt_delete_account(token, account_id):
    if account_id and token:
        try:
            requests.delete(f"{MAILTM_BASE}/accounts/{account_id}",
                             headers=_mt_headers(token), timeout=15)
        except Exception as e:
            logger.warning(f"mail.tm delete account failed: {e}")

# ---------- temp-mail.io (fallback: no auth, custom username) ----------

def tio_get_domains():
    ok, data = _te_requests_json("GET", f"{TEMPMAILIO_BASE}/domains")
    if not ok:
        return []
    try:
        return [d["name"] for d in data.get("domains", []) if d.get("type") == "public"]
    except Exception:
        return []

def tio_create_email(username, domain):
    """Create a temp-mail.io mailbox with a custom username. Returns (email, None) or (None, err)."""
    ok, data = _te_requests_json("POST", f"{TEMPMAILIO_BASE}/email/new",
                                 body={"name": username, "domain": domain})
    if not ok:
        return None, data
    email = data.get("email")
    return email, (None if email else "no email in response")

def tio_list_messages(email):
    ok, data = _te_requests_json("GET", f"{TEMPMAILIO_BASE}/email/{email}/messages")
    if not ok:
        return None
    msgs = data if isinstance(data, list) else data.get("messages", [])
    return msgs

# ---------- Unified service interface ----------

def te_get_service(email):
    """Return (service, token, account_id) for a stored address."""
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("SELECT token, account_id, service FROM temp_email_creds WHERE email=?", (email,))
        row = c.fetchone()
        conn.close()
    if row:
        return row[2] or "tio", row[0], row[1]
    return "tio", None, None

def te_store_creds(email, service, token=None, account_id=None, password=None):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("INSERT OR REPLACE INTO temp_email_creds (email, service, token, account_id, password) VALUES (?, ?, ?, ?, ?)",
                  (email, service, token, account_id, password))
        conn.commit()
        conn.close()

def te_delete_creds(email):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("DELETE FROM temp_email_creds WHERE email=?", (email,))
        conn.commit()
        conn.close()

def te_create_email(username, domain=None):
    """Create a temp email, preferring the requested domain if given.
    Tries mail.tm first, then temp-mail.io.
    Returns (email, service, token, account_id, password, error)."""
    errors = []
    # --- mail.tm ---
    domains = mt_get_domains()
    if domain:
        # User explicitly chose this domain; find which service hosts it
        if domain in domains:
            password = "Te!" + username + str(random.randint(10000, 99999))
            token, acct_id, err = mt_create_account(username, domain, password)
            if token:
                return f"{username}@{domain}", "mailtm", token, acct_id, password, None
            errors.append(f"mail.tm/{domain}: {err}")
            return None, None, None, None, None, ("; ".join(errors)[:200] or "domain unavailable")
        # not a mail.tm domain - try temp-mail.io with it
        email, err = tio_create_email(username, domain)
        if email and email.endswith("@" + domain):
            return email, "tio", None, None, None, None
        errors.append(f"temp-mail.io/{domain}: {err or 'provider assigned a different domain'}")
        return None, None, None, None, None, ("; ".join(errors)[:200] or "domain unavailable")
    password = "Te!" + username + str(random.randint(10000, 99999))
    for dom in domains[:3]:
        token, acct_id, err = mt_create_account(username, dom, password)
        if token:
            return f"{username}@{dom}", "mailtm", token, acct_id, password, None
        errors.append(f"mail.tm/{dom}: {err}")
    # --- temp-mail.io fallback ---
    tio_domains = tio_get_domains()
    for dom in tio_domains[:3]:
        email, err = tio_create_email(username, dom)
        if email:
            return email, "tio", None, None, None, None
        errors.append(f"temp-mail.io/{dom}: {err}")
    return None, None, None, None, None, ("; ".join(errors)[:200] or "all providers failed")

def te_domain_keyboard(username):
    """Build an inline keyboard of all available domains (mail.tm + temp-mail.io)."""
    markup = types.InlineKeyboardMarkup()
    seen = set()
    for dom in mt_get_domains():
        if dom not in seen:
            seen.add(dom)
            markup.add(ibtn(f"📧 {dom}", callback_data=f"temail_domain|{username}|{dom}",
                            style="primary", icon="mail"))
    for dom in tio_get_domains()[:6]:
        if dom not in seen:
            seen.add(dom)
            markup.add(ibtn(f"📧 {dom}", callback_data=f"temail_domain|{username}|{dom}",
                            style="primary", icon="mail"))
    markup.add(ibtn("✈ 🏰 Any (fastest)", callback_data=f"temail_domain|{username}|_any",
                    style="success", icon="plus"))
    markup.add(ibtn("Cancel", callback_data="temail_cancel", style="danger", icon="cross"))
    return markup

def te_list_messages(email):
    """List messages for a stored email. Returns list of normalized dicts or None on failure."""
    service, token, acct_id = te_get_service(email)
    if service == "mailtm" and token:
        msgs = mt_list_messages(token, limit=10)
        if msgs is None:
            return None
        out = []
        for m in msgs:
            out.append({
                "id": m.get("id") or m.get("message_id"),
                "from": (m.get("from") or {}).get("address", "unknown"),
                "from_name": (m.get("from") or {}).get("name", ""),
                "subject": m.get("subject") or "(no subject)",
                "preview": m.get("intro") or "",
                "created_at": m.get("createdAt") or "",
                "raw": m,
            })
        return out
    elif service == "tio":
        msgs = tio_list_messages(email)
        if msgs is None:
            return None
        out = []
        for m in msgs:
            out.append({
                "id": m.get("id"),
                "from": m.get("from") or "unknown",
                "from_name": "",
                "subject": m.get("subject") or "(no subject)",
                "preview": (m.get("body_text") or "")[:200],
                "created_at": m.get("created_at") or "",
                "raw": m,
            })
        return out
    return None

def te_get_full(email, msg_id):
    """Fetch the full message. Returns dict with keys: text, html, or None."""
    service, token, acct_id = te_get_service(email)
    if service == "mailtm" and token:
        full = mt_get_message(token, msg_id)
        if not full:
            return None
        html = full.get("html")
        if isinstance(html, list):
            html = "\n".join(html)
        return {"text": full.get("text") or "", "html": html or ""}
    elif service == "tio":
        # temp-mail.io list already includes full body_text / body_html
        msgs = tio_list_messages(email) or []
        for m in msgs:
            if str(m.get("id")) == str(msg_id):
                return {"text": m.get("body_text") or "", "html": m.get("body_html") or ""}
    return None

def extract_otp_from_email(subject, body):
    """Extract a verification code from an email's subject/body."""
    text = f"{subject or ''}\n{body or ''}"
    # Contextual patterns first
    m = re.search(r'(?:code|otp|pin|token|verification|verify)[^0-9]{0,30}(\d{4,8})', text, re.IGNORECASE)
    if m:
        return m.group(1)
    # Standalone short number with word boundaries
    m = re.search(r'\b(\d{4,8})\b', text)
    if m:
        return m.group(1)
    return None

def get_user_temp_emails(user_id):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("SELECT email, created_at, last_seen_message_id FROM temp_emails WHERE user_id=? ORDER BY created_at DESC LIMIT 5", (user_id,))
        rows = c.fetchall()
        conn.close()
        return rows

def save_user_temp_email(user_id, email):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO temp_emails (user_id, email) VALUES (?, ?)", (user_id, email))
        conn.commit()
        conn.close()

def set_temp_email_last_seen(email, message_id):
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("UPDATE temp_emails SET last_seen_message_id=? WHERE email=?", (message_id, email))
        conn.commit()
        conn.close()

def delete_user_temp_email(user_id, email):
    # Remove remote mailbox (mail.tm) then local rows
    service, token, acct_id = te_get_service(email)
    if service == "mailtm" and token:
        mt_delete_account(token, acct_id)
    with _db_lock:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("DELETE FROM temp_emails WHERE user_id=? AND email=?", (user_id, email))
        conn.commit()
        conn.close()
    te_delete_creds(email)

def _email_body_text(full):
    """Return the FULL email body as readable text.
    Prefers the plain-text part; falls back to HTML converted to text.
    Never truncates."""
    if not full:
        return ""
    text = (full.get("text") or "").strip()
    if text:
        return text
    html = full.get("html") or ""
    if not html:
        return ""
    # Turn <br> and block-tag closings into newlines, strip the rest, unescape entities
    html = re.sub(r'<br\s*/?>', '\n', html, flags=re.IGNORECASE)
    html = re.sub(r'</(?:p|div|tr|h[1-6]|li|table)>', '\n', html, flags=re.IGNORECASE)
    body = html_mod.unescape(strip_html_tags(html))
    lines = [re.sub(r'[ \t]+', ' ', ln).rstrip() for ln in body.splitlines()]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()


def _send_email_full(chat_id, text, reply_markup=None):
    """Send the FULL email, splitting across Telegram's 4096-char message limit."""
    limit = 4000  # headroom below Telegram's 4096 for part labels
    if len(text) <= limit:
        send_html_safe(chat_id, text, reply_markup=reply_markup)
        return
    chunks = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    total = len(chunks)
    for i, chunk in enumerate(chunks, 1):
        part = f"<b>({i}/{total})</b>\n{chunk}" if total > 1 else chunk
        send_html_safe(chat_id, part,
                       reply_markup=(reply_markup if i == total else None))


def _email_format_message(m, full=None):
    """Format a normalized message dict into the bot's HTML style.
    Returns the FULL message text (no OTP extraction, no truncation)."""
    sender = m.get("from") or "unknown"
    name = m.get("from_name") or ""
    if name:
        sender = f"{name} <{sender}>"
    subject = m.get("subject") or "(no subject)"
    body = _email_body_text(full) or (m.get("preview") or "")
    body = re.sub(r'[ \t]+', ' ', body)
    body = re.sub(r'\n{3,}', '\n\n', body).strip()
    ts = (m.get("created_at") or "")[:19].replace("T", " ")
    pe_m = pe('mail', '\U0001F4E7')
    lines = [
        pe_m + " <b>NEW EMAIL</b>",
        "\u2501" * 19,
        f"\U0001F4E8 <b>From:</b> {html_mod.escape(str(sender))}",
        f"\U0001F4CC <b>Subject:</b> {html_mod.escape(str(subject))}",
        "\u2501" * 19,
    ]
    if body:
        lines.append(html_mod.escape(body))
    else:
        lines.append("<i>(empty body)</i>")
    lines.append("\u2501" * 19)
    lines.append(f"\u23F0 {ts}")
    return "\n".join(lines)


def show_temp_email(chat_id, user_id):
    """Render the TEMP EMAIL screen for a user."""
    pe_m = pe('mail', '\U0001F4E7')
    emails = get_user_temp_emails(user_id)
    text = (
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"\u300A {pe_m} <b>TEMP EMAIL</b> \u300B\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"{pe_m} <b>GET A FREE DISPOSABLE EMAIL</b>\n"
        f"\U0001F4E5 Receive emails & verification codes in real time\n"
        f"\U0001F504 New mail is delivered here automatically (2s polling)\n"
    )
    markup = types.InlineKeyboardMarkup()
    if emails:
        text += "\U0001F4CB <b>Your addresses:</b>\n"
        for em, created, _last in emails:
            text += f"\u2022 <code>{html_mod.escape(em)}</code>\n"
            markup.add(ibtn("\U0001F4E5 Check now", callback_data=f"temail_check|{em}", style="primary", icon="refresh"),
                       ibtn("\U0001F5D1 Delete", callback_data=f"temail_delete|{em}", style="danger", icon="cross"))
    else:
        text += "\U0001F4AD No address yet.\n"
    text += "\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501"
    markup.add(ibtn("\u2795 NEW EMAIL ADDRESS", callback_data="temail_new", style="success", icon="plus"))
    markup.add(ibtn("Back", callback_data="nav_back", style="primary", icon="back"))
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)

_temail_seen_ids = {}  # email -> set of recently sent message ids (restart-safe via last_seen too)

def temp_email_watcher_loop():
    """Background thread: poll every temp email every 2s and DM new mail to its owner.
    Services list messages NEWEST-FIRST. A message is delivered only if its id is
    neither the stored last_seen id nor already delivered this session."""
    logger.info("Temp email watcher started (fast polling)")
    while True:
        try:
            rows = []
            with _db_lock:
                conn = _get_conn()
                c = conn.cursor()
                c.execute("SELECT user_id, email, last_seen_message_id FROM temp_emails")
                rows = c.fetchall()
                conn.close()
            for user_id, email, last_seen in rows:
                msgs = te_list_messages(email)
                if msgs is None:
                    continue
                seen = _temail_seen_ids.setdefault(email, set())
                # Determine the position of last_seen in the newest-first list.
                # Everything ABOVE that position is new and must be delivered
                # (oldest of the new first). When the id is not on this page
                # (many new mails, or the provider paged us), the whole page is
                # treated as new so messages are never silently dropped.
                start = len(msgs)
                if last_seen:
                    for idx, m in enumerate(msgs):
                        if str(m.get("id")) == str(last_seen):
                            start = idx
                            break
                new_msgs = [m for m in msgs[:start] if str(m.get("id")) not in seen]
                if not last_seen:
                    # Fresh address: don't spam history, just remember what's already there
                    for m in msgs:
                        seen.add(str(m.get("id")))
                    newest = str(msgs[0].get("id")) if msgs else None
                    if newest:
                        set_temp_email_last_seen(email, newest)
                    continue
                # Deliver new messages oldest-first
                for m in reversed(new_msgs):
                    mid = str(m.get("id"))
                    if mid in seen:
                        continue
                    full = te_get_full(email, mid)
                    text = _email_format_message(m, full)
                    try:
                        _send_email_full(user_id, text)
                    except Exception as e:
                        logger.warning(f"Temp email DM to {user_id} failed: {e}")
                    seen.add(mid)
                    set_temp_email_last_seen(email, mid)
                    log_user_activity(user_id, "temp_email_received", f"{email} :: {(m.get('subject') or '')[:40]}")
                # Bound the in-memory set
                if len(seen) > 200:
                    _temail_seen_ids[email] = set(list(seen)[-100:])
        except Exception as e:
            logger.error(f"Temp email watcher error: {e}")
        time.sleep(TEMP_EMAIL_POLL_SECONDS)

# Canonical brand key -> search tokens. detect_service() returns the key,
# _pretty_label() turns it into the spelling the card shows. Tokens are matched
# longest-first, so "whatsapp business" wins over "whatsapp".
_SERVICE_KEYWORDS = {
    'whatsappbusiness': ("whatsapp business", "wa business", "waba"),
    'whatsapp': ("whatsapp", "whats app", "واتساب", "واتس"),
    'facebook': ("facebook", "face book", "meta platforms", "فيسبوك", "فيس بوك"),
    'messenger': ("facebook messenger", "fb messenger", "messenger"),
    'instagram': ("instagram", "insta gram", "انستقرام", "انستا"),
    'telegram': ("telegram", "تيليجرام", "تليجرام"),
    'twitter': ("twitter", "تويتر", "x.com"),
    'tiktok': ("tiktok", "tik tok", "تيك توك"),
    'google': ("google", "gmail", "جوجل"),
    'youtube': ("youtube", "يوتيوب"),
    'microsoft': ("microsoft", "مايكروسوفت", "outlook", "office 365"),
    'apple': ("apple", "icloud", "ابل", "أبل"),
    'amazon': ("amazon", "امازون"),
    'netflix': ("netflix", "نتفلكس"),
    'spotify': ("spotify", "سبوتيفاي"),
    'discord': ("discord", "ديسكورد"),
    'linkedin': ("linkedin", "لينكد"),
    'snapchat': ("snapchat", "سناب"),
    'pinterest': ("pinterest", "بنتريست"),
    'github': ("github", "جيت هاب"),
    'paypal': ("paypal", "باي بال"),
    'stripe': ("stripe",),
    'wise': ("wise", "transferwise"),
    'revolut': ("revolut",),
    'monzo': ("monzo",),
    'chime': ("chime",),
    'cashapp': ("cash app", "cashapp"),
    'venmo': ("venmo",),
    'zelle': ("zelle",),
    'payoneer': ("payoneer",),
    'skrill': ("skrill",),
    'neteller': ("neteller",),
    'binance': ("binance", "بينانس"),
    'bybit': ("bybit",),
    'okx': ("okx",),
    'kucoin': ("kucoin",),
    'coinbase': ("coinbase",),
    'trustwallet': ("trust wallet", "trustwallet"),
    'metamask': ("metamask", "meta mask"),
    'luno': ("luno",),
    'yellowcard': ("yellow card", "yellowcard"),
    'paystack': ("paystack",),
    'flutterwave': ("flutterwave", "flutter wave"),
    'opay': ("opay", "o pay"),
    'palmpay': ("palm pay", "palmpay"),
    'moniepoint': ("moniepoint", "monie point"),
    'kuda': ("kuda", "kuda bank"),
    'piggyvest': ("piggyvest", "piggy vest"),
    'gtbank': ("gtbank", "gt bank", "guaranty trust"),
    'accessbank': ("access bank",),
    'zenithbank': ("zenith bank",),
    'firstbank': ("first bank", "firstbank"),
    'uba': ("united bank for africa",),
    'wema': ("wema bank", "alat"),
    'sterlingbank': ("sterling bank",),
    'fidelitybank': ("fidelity bank",),
    'unionbank': ("union bank",),
    'polarisbank': ("polaris bank",),
    'fcmb': ("fcmb",),
    'ecobank': ("ecobank",),
    'stanbic': ("stanbic",),
    'capitec': ("capitec",),
    'absa': ("absa",),
    'fnb': ("first national bank",),
    'nedbank': ("nedbank",),
    'mtn': ("mtn",),
    'airtel': ("airtel",),
    'globacom': ("globacom", "glo network", "glo nigeria"),
    '9mobile': ("9mobile", "etisalat"),
    'vodacom': ("vodacom",),
    'safaricom': ("safaricom", "m-pesa", "mpesa"),
    'tigo': ("tigo",),
    'bolt': ("bolt",),
    'uber': ("uber", "اوبر"),
    'glovo': ("glovo",),
    'jumia': ("jumia",),
    'boltfood': ("bolt food",),
    'rebtel': ("rebtel",),
    'talkatone': ("talkatone", "talk a tone"),
    'textnow': ("textnow", "text now"),
    'textplus': ("textplus", "text plus"),
    'hushed': ("hushed",),
    'google voice': ("google voice",),
    'tinder': ("tinder",),
    'badoo': ("badoo",),
    'bumble': ("bumble",),
    'grindr': ("grindr",),
    'truthsocial': ("truth social",),
    'signal': ("signal",),
    'viber': ("viber", "فايبر"),
    'line': ("line app", "line messenger", "لاين"),
    'wechat': ("wechat", "we chat"),
    'imo': ("imo",),
    'skype': ("skype", "سكايب"),
    'zoom': ("zoom",),
    'steam': ("steam",),
    'playstation': ("playstation", "psn code"),
    'xbox': ("xbox",),
    'roblox': ("roblox",),
    'twitch': ("twitch",),
    'reddit': ("reddit",),
    'booking': ("booking.com", "booking", "بوكينج"),
    'airbnb': ("airbnb", "ايربنب"),
    'aliexpress': ("aliexpress", "ali express"),
    'alibaba': ("alibaba",),
    'temu': ("temu",),
    'shein': ("shein",),
    'walmart': ("walmart",),
    'ebay': ("ebay",),
    'dhl': ("dhl",),
    'fedex': ("fedex",),
    'ups': ("ups courier", "ups delivery"),
    'bet9ja': ("bet9ja", "bet 9ja"),
    'sportybet': ("sportybet", "sporty bet"),
    '1xbet': ("1xbet", "1x bet"),
    'megapari': ("megapari",),
    'betwinner': ("betwinner", "bet winner"),
    'melbet': ("melbet",),
    'parimatch': ("parimatch", "pari match"),
    '22bet': ("22bet", "22 bet"),
    'betano': ("betano",),
    'betfair': ("betfair",),
    'pokerstars': ("pokerstars", "poker stars"),
    '1win': ("1win",),
    'mostbet': ("mostbet",),
    'tala': ("tala", "تالا"),
    'olx': ("olx", "اوليكس"),
    'stcpay': ("stcpay", "stc pay"),
}

# Words that open an SMS but are never a brand.
_BRAND_STOPWORDS = {
    'your', 'you', 'dear', 'hi', 'hello', 'hey', 'code', 'otp', 'pin', 'sms',
    'info', 'notice', 'alert', 'verification', 'verify', 'account', 'security',
    'service', 'support', 'message', 'sender', 'from', 'the', 'and', 'use',
    'this', 'password', 'login', 'bank', 'payment', 'transaction', 'do', 'not',
    'share', 'team', 'app', 'notification', 'update', 'confirm', 'confirmation',
    'please', 'here', 'is', 'thank', 'thanks', 'welcome', 'new', 'one', 'time',
}

def _brand_from_sms_prefix(text):
    """Brand written at the start of an SMS ("REBTEL: code 1234").

    Panels often put the real service in the body's first word even when their
    sender column is a shortcode. Returns the brand as written, or "".
    """
    raw = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not raw:
        return ''
    candidates = []
    patterns = (
        r'^([A-Za-z][A-Za-z0-9&.\'\-]{2,20})\s*[:\-\u2013]\s*',
        r'^(?:your|the)\s+([A-Za-z][A-Za-z0-9&.\'\-]{2,20})\s+'
        r'(?:code|otp|verification|confirmation|security|login|password|pin)\b',
        r'^([A-Za-z][A-Za-z0-9&.\'\-]{2,20})\s+(?:verification|confirmation|security|login)\s+code\b',
        r'^([A-Za-z][A-Za-z0-9&.\'\-]{2,20})\s+(?:code|otp)\b',
        r'(?:your|the)\s+([A-Za-z][A-Za-z0-9&.\'\-]{2,20})\s+'
        r'(?:code|otp|verification|confirmation|pin)\b',
    )
    for pattern in patterns:
        m = re.search(pattern, raw, re.IGNORECASE)
        if m:
            candidates.append(m.group(1))
    for cand in candidates:
        word = cand.strip(' .:-_')
        if len(word) < 3:
            continue
        if word.lower() in _BRAND_STOPWORDS:
            continue
        if word.isdigit():
            continue
        return word
    return ''

def detect_service(message):
    """Best-effort brand detection from an SMS body (canonical lowercase key).

    Returns "" when nothing matches; callers then try the panel's sender
    column, the stock app, and finally "UNKNOWN". It never returns "SMS" or
    "unknown" - those two used to leak straight into the OTP card.
    """
    text = str(message or '')
    if not text.strip():
        return ''
    lowered = re.sub(r'\s+', ' ', text.lower())
    ranked = []
    for service, keywords in _SERVICE_KEYWORDS.items():
        for kw in keywords:
            ranked.append((len(kw), service, kw))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    for _, service, kw in ranked:
        if ' ' in kw:
            if kw in lowered:
                return service
            continue
        if len(kw) <= 4:
            if re.search(r'(?<![a-z0-9])' + re.escape(kw) + r'(?![a-z0-9])', lowered):
                return service
        elif kw in lowered:
            return service
    return _brand_from_sms_prefix(text).lower()

def load_data():
    data = {}
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT key, value FROM bot_settings")
    for k, v in c.fetchall():
        data[k] = v
    conn.close()
    data["watermark"] = get_setting("watermark") or WATERMARK_DEFAULT
    return data

# =========================== BOT INIT ===========================
bot = telebot.TeleBot(BOT_TOKEN)

# ======================== LIVE SUPPORT (TICKETS) ========================
def _support_now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def get_open_support_ticket(user_id):
    try:
        conn = _get_conn()
        try:
            return conn.execute(
                "SELECT id, user_id, status, created_at, updated_at, closed_at, closed_by "
                "FROM support_tickets WHERE user_id=? AND status='open' ORDER BY id DESC LIMIT 1",
                (user_id,)).fetchone()
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"get_open_support_ticket failed: {e}")
        return None

def create_support_ticket(user_id):
    now = _support_now()
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("INSERT INTO support_tickets (user_id, status, created_at, updated_at) "
                      "VALUES (?, 'open', ?, ?)", (user_id, now, now))
            conn.commit()
            return int(c.lastrowid)
        finally:
            conn.close()

def get_support_ticket(ticket_id):
    try:
        conn = _get_conn()
        try:
            return conn.execute(
                "SELECT id, user_id, status, created_at, updated_at, closed_at, closed_by "
                "FROM support_tickets WHERE id=?", (ticket_id,)).fetchone()
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"get_support_ticket failed: {e}")
        return None

def close_support_ticket(ticket_id, admin_id):
    now = _support_now()
    with _db_lock:
        conn = _get_conn()
        try:
            c = conn.cursor()
            c.execute("UPDATE support_tickets SET status='closed', updated_at=?, closed_at=?, "
                      "closed_by=? WHERE id=? AND status='open'",
                      (now, now, admin_id, ticket_id))
            conn.commit()
            return c.rowcount > 0
        finally:
            conn.close()

def add_support_ticket_message(ticket_id, sender_id, role, message_text):
    now = _support_now()
    try:
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute("INSERT INTO support_ticket_messages "
                          "(ticket_id, sender_id, role, message, created_at) VALUES (?, ?, ?, ?, ?)",
                          (int(ticket_id), int(sender_id), str(role), str(message_text)[:4000], now))
                c.execute("UPDATE support_tickets SET updated_at=? WHERE id=?", (now, int(ticket_id)))
                conn.commit()
            finally:
                conn.close()
    except Exception as e:
        logger.warning(f"add_support_ticket_message failed: {e}")

def ensure_open_support_ticket(user_id):
    row = get_open_support_ticket(user_id)
    if row:
        return int(row[0])
    return create_support_ticket(user_id)

def _support_send_to_admins(ticket_id, user_id, text):
    """Forward a user support message to every admin with Reply + End Ticket."""
    admins = list(get_all_admins() or [])
    if DEFAULT_ADMIN_ID not in admins:
        admins.append(DEFAULT_ADMIN_ID)
    disp = html_mod.escape(get_user_display(user_id))
    admin_msg = (
        f"{pe('chat', '\U0001F4AC')} <b>SUPPORT TICKET #{ticket_id}</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"{pe('people', '\U0001F465')} <b>From:</b> {disp} (<code>{user_id}</code>)\n\n"
        f"{html_mod.escape(text)}"
    )
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(
        ibtn("Reply", callback_data=f"support_reply|{ticket_id}", style="success", icon="chat"),
        ibtn("End Ticket", callback_data=f"support_close|{ticket_id}", style="danger", icon="cross"),
    )
    sent = 0
    for aid in dict.fromkeys(admins):
        if aid == user_id:
            continue
        try:
            bot.send_message(aid, admin_msg, parse_mode="HTML", reply_markup=kb)
            sent += 1
        except Exception as e:
            logger.warning(f"Support ticket #{ticket_id}: admin {aid} notify failed: {e}")
    return sent

def _support_clear_user(ticket_user_id):
    try:
        user_states.pop(int(ticket_user_id), None)
    except Exception:
        pass

@bot.callback_query_handler(func=lambda call: call.data in ("live_support_start", "support_new"))
def live_support_start(call):
    """Open (or reuse) a support ticket and ask for the user's message."""
    if block_unapproved_callback(call):
        return
    user_id = call.from_user.id
    if is_banned(user_id):
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass
        return
    if get_setting('maintenance') == '1' and not is_admin(user_id):
        bot.answer_callback_query(call.id, "\u274c Bot is under maintenance.", show_alert=True)
        return
    ticket_id = ensure_open_support_ticket(user_id)
    state = {"support_ticket": ticket_id}
    set_state(call.from_user.id, state)
    if getattr(call, "message", None):
        set_state(call.message.chat.id, state)
    bot.answer_callback_query(call.id)
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Cancel", callback_data="support_cancel", style="danger", icon="cross"))
    prompt = (
        f"{pe('chat', '\U0001F4AC')} <b>SUPPORT TICKET #{ticket_id}</b>\n\n"
        "Send your message now. You can keep replying until an admin ends the ticket."
    )
    try:
        bot.edit_message_text(prompt, call.message.chat.id, call.message.message_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        try:
            bot.send_message(call.message.chat.id, prompt, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass

@bot.callback_query_handler(func=lambda call: call.data == "support_cancel")
def support_cancel(call):
    if block_unapproved_callback(call):
        return
    try:
        user_states.pop(call.from_user.id, None)
        if getattr(call, "message", None):
            user_states.pop(call.message.chat.id, None)
    except Exception:
        pass
    bot.answer_callback_query(call.id, "Cancelled.")
    try:
        kb = types.InlineKeyboardMarkup()
        kb.add(ibtn("Contact Support", callback_data="support_new", style="success", icon="support"))
        bot.edit_message_text(
            f"{pe('headphones', '\U0001F3A7')} Support chat closed for now.",
            call.message.chat.id, call.message.message_id,
            parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict)
                     and get_state(msg).get("support_ticket")
                     and msg.text and not msg.text.startswith("/"))
def support_ticket_user_send(message):
    """User message in an open support ticket: forward to admin(s)."""
    user_id = message.from_user.id
    chat_id = message.chat.id
    if is_banned(user_id):
        return
    if not is_admin(user_id) and not is_user_approved(user_id):
        clear_state(message)
        send_join_gate_message(chat_id, user_id)
        return
    state = get_state(message) or {}
    try:
        ticket_id = int(state.get("support_ticket"))
    except (TypeError, ValueError):
        clear_state(message)
        return
    text = (message.text or "").strip()
    if not text:
        return
    ticket = get_support_ticket(ticket_id)
    if not ticket or str(ticket[2]) != "open" or int(ticket[1]) != int(user_id):
        clear_state(message)
        kb = types.InlineKeyboardMarkup()
        kb.add(ibtn("Contact Support", callback_data="support_new", style="success", icon="support"))
        bot.send_message(chat_id,
            f"{pe('lock', '\U0001F512')} Ticket #{ticket_id} is closed. Start a new ticket if you need help.",
            parse_mode="HTML", reply_markup=kb)
        return
    add_support_ticket_message(ticket_id, user_id, "user", text)
    sent = _support_send_to_admins(ticket_id, user_id, text)
    if sent:
        bot.send_message(chat_id,
            f"{pe('checkmark', '\u2705')} Message sent to admin. Ticket <b>#{ticket_id}</b> is open.",
            parse_mode="HTML")
    else:
        bot.send_message(chat_id,
            f"{pe('warning', '\u26A0\uFE0F')} No admin could be reached right now. Please try again.",
            parse_mode="HTML")

@bot.callback_query_handler(func=lambda call: call.data.startswith("admin_msg_user|") and is_admin(call.from_user.id))
def admin_msg_user_start(call):
    """Admin wants to send a direct message to any user."""
    try:
        target_user = int(call.data.split("|")[1])
        set_state(call.message.chat.id, {"admin_msg_to": target_user})
        bot.answer_callback_query(call.id)
        disp = get_user_display(target_user)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("\u274c Cancel", callback_data="close_menu", style="danger", icon="cross"))
        bot.edit_message_text(
            "\U0001F4E8 <b>MESSAGE USER</b>\n\n"
            "To: " + disp + "\n"
            "ID: <code>" + str(target_user) + "</code>\n\n"
            "<b>Type your message (any text):</b>",
            call.message.chat.id, call.message.message_id,
            parse_mode="HTML", reply_markup=markup
        )
    except Exception as e:
        bot.answer_callback_query(call.id, "Error: " + str(e)[:60], show_alert=True)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("admin_msg_to") and is_admin(msg.from_user.id))
def admin_msg_user_send(message):
    """Admin sends direct message to a user (text or any media)."""
    state = get_state(message)
    target_user = state.get("admin_msg_to")
    clear_state(message)
    caption = ""
    if message.text:
        caption = message.text.strip()
    elif message.caption:
        caption = message.caption
    if not caption and not any([message.photo, message.video, message.voice, message.audio, message.document, message.sticker, message.animation]):
        bot.reply_to(message, "\u274c Empty message.", parse_mode="HTML")
        return
    header = "\U0001F4E8 <b>MESSAGE FROM ADMIN</b>\n\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
    footer = "\n\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501"
    # Reply button so the user can respond directly to the admin
    reply_kb = types.InlineKeyboardMarkup()
    reply_kb.add(ibtn("\U0001F4AC Reply to Admin", callback_data="user_reply_admin", style="primary", icon="chat"))

    def _dm_media(send_fn, *args, **kwargs):
        """Only pass caption/parse_mode when a caption exists."""
        cap_full = (header + caption + footer) if caption else None
        if cap_full:
            send_fn(target_user, *args, caption=cap_full, parse_mode="HTML", reply_markup=reply_kb)
        else:
            send_fn(target_user, *args, reply_markup=reply_kb)

    try:
        sent_ok = False
        if message.text:
            bot.send_message(target_user, header + caption + footer, parse_mode="HTML", reply_markup=reply_kb)
            sent_ok = True
        elif message.photo:
            _dm_media(bot.send_photo, message.photo[-1].file_id)
            sent_ok = True
        elif message.video:
            _dm_media(bot.send_video, message.video.file_id)
            sent_ok = True
        elif message.voice:
            _dm_media(bot.send_voice, message.voice.file_id)
            sent_ok = True
        elif message.audio:
            _dm_media(bot.send_audio, message.audio.file_id)
            sent_ok = True
        elif message.document:
            _dm_media(bot.send_document, message.document.file_id)
            sent_ok = True
        elif message.sticker:
            _dm_media(bot.send_sticker, message.sticker.file_id)
            sent_ok = True
        elif message.animation:
            _dm_media(bot.send_animation, message.animation.file_id)
            sent_ok = True
        if sent_ok:
            disp = get_user_display(target_user)
            bot.reply_to(message, "\u2705 Message sent to " + disp + " (<code>" + str(target_user) + "</code>).", parse_mode="HTML")
        else:
            bot.reply_to(message, "\u274c Unsupported content.", parse_mode="HTML")
    except Exception as e:
        bot.reply_to(message, "\u274c Failed: " + str(e)[:100], parse_mode="HTML")

@bot.callback_query_handler(func=lambda call: call.data == "user_reply_admin")
def user_reply_admin_start(call):
    if block_unapproved_callback(call):
        return
    """User wants to reply to an admin message."""
    set_state(call.message.chat.id, "user_reply_admin_msg")
    bot.answer_callback_query(call.id)
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("\u274c Cancel", callback_data="close_menu", style="danger", icon="cross"))
    bot.edit_message_text(
        "\U0001F4AC <b>REPLY TO ADMIN</b>\n\n"
        "<b>Type your reply now:</b>",
        call.message.chat.id, call.message.message_id,
        parse_mode="HTML", reply_markup=markup
    )

@bot.message_handler(func=lambda msg: get_state(msg) == "user_reply_admin_msg" and msg.text and not msg.text.startswith("/"))
def user_reply_admin_send(message):
    """Send the user's reply to all admins."""
    text = message.text.strip()
    clear_state(message)
    if not text:
        bot.reply_to(message, "\u274c Message cannot be empty.", parse_mode="HTML")
        return
    disp = get_user_display(message.from_user.id)
    admins = get_all_admins()
    sent = False
    for admin_id in admins:
        try:
            kb = types.InlineKeyboardMarkup()
            kb.add(ibtn("\U0001F4E8 Reply to " + disp, callback_data=f"admin_msg_user|{message.from_user.id}", style="success", icon="chat"))
            admin_msg = ("\U0001F4E8 <b>USER REPLY</b>\n\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
                "\U0001F464 <b>From:</b> " + disp + " (<code>" + str(message.from_user.id) + "</code>)\n"
                "\U0001F4AC <b>Message:</b>\n" + text[:1000] +
                "\n\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501")
            bot.send_message(admin_id, admin_msg, parse_mode="HTML", reply_markup=kb)
            sent = True
        except Exception as e:
            logger.error(f"User reply to admin {admin_id} failed: {e}")
    if sent:
        bot.reply_to(message, "\u2705 Reply sent to admin.", parse_mode="HTML")
    else:
        bot.reply_to(message, "\u274c Could not deliver your reply. Try again later.", parse_mode="HTML")

@bot.callback_query_handler(func=lambda call: call.data.startswith("support_reply|") and is_admin(call.from_user.id))
def admin_support_reply_start(call):
    """Admin taps Reply on a ticket message."""
    try:
        ticket_id = int(call.data.split("|", 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Invalid ticket.", show_alert=True)
        return
    ticket = get_support_ticket(ticket_id)
    if not ticket or str(ticket[2]) != "open":
        bot.answer_callback_query(call.id, "This ticket is already closed.", show_alert=True)
        return
    state = {"support_reply_ticket": ticket_id, "support_reply_user": int(ticket[1])}
    set_state(call.from_user.id, state)
    if getattr(call, "message", None):
        set_state(call.message.chat.id, state)
    bot.answer_callback_query(call.id)
    markup = types.InlineKeyboardMarkup()
    markup.row(
        ibtn("Cancel", callback_data="support_cancel", style="danger", icon="cross"),
        ibtn("End Ticket", callback_data=f"support_close|{ticket_id}", style="danger", icon="cross"),
    )
    prompt = (
        f"{pe('chat', '\U0001F4AC')} <b>REPLY TO TICKET #{ticket_id}</b>\n\n"
        f"User ID: <code>{ticket[1]}</code>\n\n"
        "Send your reply now, or end the ticket."
    )
    try:
        bot.edit_message_text(prompt, call.message.chat.id, call.message.message_id,
                              parse_mode="HTML", reply_markup=markup)
    except Exception:
        try:
            bot.send_message(call.message.chat.id, prompt, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict)
                     and get_state(msg).get("support_reply_ticket")
                     and is_admin(msg.from_user.id)
                     and msg.text and not msg.text.startswith("/"))
def admin_support_reply_send(message):
    """Admin reply to a ticket: forward to the user with a Reply button."""
    try:
        state = get_state(message) or {}
        ticket_id = int(state.get("support_reply_ticket"))
        text = (message.text or "").strip()
        clear_state(message)
        if not text:
            bot.reply_to(message, "\u274c Message cannot be empty.", parse_mode="HTML")
            return
        ticket = get_support_ticket(ticket_id)
        if not ticket or str(ticket[2]) != "open":
            bot.reply_to(message, f"\u274c Ticket #{ticket_id} is already closed.", parse_mode="HTML")
            return
        target_user = int(ticket[1])
        add_support_ticket_message(ticket_id, message.from_user.id, "admin", text)
        reply_kb = types.InlineKeyboardMarkup()
        reply_kb.row(
            ibtn("Reply to Admin", callback_data=f"support_user_reply|{ticket_id}", style="success", icon="chat"),
        )
        reply_msg = (
            f"{pe('support', '\U0001F3A7')} <b>SUPPORT REPLY</b>\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"{html_mod.escape(text)}\n"
            f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
            f"<i>Ticket #{ticket_id} \u2022 Reply below to continue</i>"
        )
        bot.send_message(target_user, reply_msg, parse_mode="HTML", reply_markup=reply_kb)
        close_kb = types.InlineKeyboardMarkup()
        close_kb.add(ibtn("End Ticket", callback_data=f"support_close|{ticket_id}", style="danger", icon="cross"))
        bot.reply_to(message,
                     f"{pe('checkmark', '\u2705')} Reply sent to user <code>{target_user}</code>.\n"
                     f"Ticket <b>#{ticket_id}</b> is still open until you end it.",
                     parse_mode="HTML", reply_markup=close_kb)
    except Exception as e:
        logger.error(f"Admin support reply failed: {e}")
        try:
            bot.reply_to(message, f"{pe('cross', '\u274C')} Failed to send: {html_mod.escape(str(e)[:100])}",
                         parse_mode="HTML")
        except Exception:
            pass

@bot.callback_query_handler(func=lambda call: call.data.startswith("support_user_reply|"))
def support_user_reply_start(call):
    """User taps Reply on an admin support message."""
    if block_unapproved_callback(call):
        return
    user_id = call.from_user.id
    if is_banned(user_id):
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass
        return
    try:
        ticket_id = int(call.data.split("|", 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Invalid ticket.", show_alert=True)
        return
    ticket = get_support_ticket(ticket_id)
    if not ticket or str(ticket[2]) != "open" or int(ticket[1]) != int(user_id):
        bot.answer_callback_query(call.id, "This ticket is closed.", show_alert=True)
        return
    state = {"support_ticket": ticket_id}
    set_state(user_id, state)
    if getattr(call, "message", None):
        set_state(call.message.chat.id, state)
    bot.answer_callback_query(call.id)
    kb = types.InlineKeyboardMarkup()
    kb.add(ibtn("Cancel", callback_data="support_cancel", style="danger", icon="cross"))
    bot.send_message(call.message.chat.id,
                     f"{pe('chat', '\U0001F4AC')} <b>REPLY TO SUPPORT (Ticket #{ticket_id})</b>\n\n"
                     "Type your message now.",
                     parse_mode="HTML", reply_markup=kb)

@bot.callback_query_handler(func=lambda call: call.data.startswith("support_close|") and is_admin(call.from_user.id))
def support_close_ticket_cb(call):
    """Admin ends a support ticket."""
    try:
        ticket_id = int(call.data.split("|", 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Invalid ticket.", show_alert=True)
        return
    ticket = get_support_ticket(ticket_id)
    if not ticket:
        bot.answer_callback_query(call.id, "Ticket not found.", show_alert=True)
        return
    if str(ticket[2]) != "open" or not close_support_ticket(ticket_id, call.from_user.id):
        bot.answer_callback_query(call.id, "Ticket is already closed.", show_alert=True)
        return
    target_user = int(ticket[1])
    _support_clear_user(target_user)
    add_support_ticket_message(ticket_id, call.from_user.id, "system", "Ticket closed by admin")
    try:
        kb = types.InlineKeyboardMarkup()
        kb.add(ibtn("Contact Support", callback_data="support_new", style="success", icon="support"))
        bot.send_message(target_user,
                         f"{pe('lock', '\U0001F512')} <b>Ticket #{ticket_id} closed</b>\n\n"
                         "An admin has ended this support ticket. Contact support again if you need more help.",
                         parse_mode="HTML", reply_markup=kb)
    except Exception as e:
        logger.warning(f"Support close notify user {target_user} failed: {e}")
    bot.answer_callback_query(call.id, f"Ticket #{ticket_id} ended.", show_alert=True)
    try:
        old_text = (call.message.text or "") if getattr(call, "message", None) else ""
        bot.edit_message_text(old_text + f"\n\n{pe('lock', '\U0001F512')} <b>Ticket ended.</b>",
                              call.message.chat.id, call.message.message_id,
                              parse_mode="HTML")
    except Exception:
        pass

BOT_START_TIME = datetime.now()

# ---- Premium emoji safe-send wrappers ----
_TG_EMOJI_RE = re.compile(r'<tg-emoji emoji-id="\d+">([^<]*)</tg-emoji>')

def _strip_premium_text(text):
    return _TG_EMOJI_RE.sub(r'\1', text) if isinstance(text, str) else text

def _strip_markup_icons(markup):
    try:
        for row in getattr(markup, "keyboard", []):
            for btn in row:
                if getattr(btn, "icon_custom_emoji_id", None):
                    btn.icon_custom_emoji_id = None
    except Exception:
        pass
    return markup

def _premium_rejected(err):
    msg = str(err).lower()
    return ("custom emoji" in msg or "custom_emoji" in msg
            or "parse" in msg or "entity" in msg
            or "tg-emoji" in msg)

_orig_send_message = bot.send_message
def _safe_send_message(chat_id, text, *args, **kwargs):
    try:
        return _orig_send_message(chat_id, _premiumize_arg(text, kwargs), *args, **kwargs)
    except Exception as e:
        if not _premium_rejected(e):
            raise
        logger.warning(f"Telegram rejected premium emoji on send_message: {e}")
        cleaned = copy.copy(kwargs)
        if cleaned.get("reply_markup") is not None:
            cleaned["reply_markup"] = _strip_markup_icons(cleaned["reply_markup"])
        return _orig_send_message(chat_id, _strip_premium_text(text), *args, **cleaned)
bot.send_message = _safe_send_message

_orig_edit_message_text = bot.edit_message_text
def _safe_edit_message_text(text, chat_id=None, message_id=None, *args, **kwargs):
    try:
        return _orig_edit_message_text(_premiumize_arg(text, kwargs), chat_id=chat_id, message_id=message_id, *args, **kwargs)
    except Exception as e:
        if not _premium_rejected(e):
            raise
        logger.warning(f"Telegram rejected premium emoji on edit_message_text: {e}")
        cleaned = copy.copy(kwargs)
        if cleaned.get("reply_markup") is not None:
            cleaned["reply_markup"] = _strip_markup_icons(cleaned["reply_markup"])
        return _orig_edit_message_text(_strip_premium_text(text), chat_id=chat_id, message_id=message_id, *args, **cleaned)
bot.edit_message_text = _safe_edit_message_text

# reply_to is used all over the bot but was previously unguarded, so plain
# emoji in those replies never became premium. telebot's reply_to forwards to
# send_message, so wrapping it keeps behaviour explicit and safe either way.
_orig_reply_to = bot.reply_to
def _safe_reply_to(message, text=None, *args, **kwargs):
    try:
        return _orig_reply_to(message, _premiumize_arg(text, kwargs), *args, **kwargs)
    except Exception as e:
        if not _premium_rejected(e):
            raise
        logger.warning(f"Telegram rejected premium emoji on reply_to: {e}")
        return _orig_reply_to(message, _strip_premium_text(text), *args, **kwargs)
bot.reply_to = _safe_reply_to

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict)
                     and str(get_state(msg).get("step", "")).startswith("up_")
                     and get_state(msg).get("step") != "up_wait_file"
                     and is_admin(msg.from_user.id))
def up_text_steps(message):
    """Text answers for the upload wizard: names, country code, app, price, prefix."""
    state = get_state(message)
    step = str(state.get("step") or "")
    user_id = message.from_user.id
    chat_id = message.chat.id
    raw = (message.text or "").strip()

    if raw == "/cancel":
        for key in ("step", "up_pending", "up_folder", "up_target", "up_delete_file",
                    "up_price_target"):
            state.pop(key, None)
        _up_store(chat_id, user_id, state)
        bot.reply_to(message, f"{pe('cross', chr(0x274C))} Cancelled.", parse_mode="HTML")
        show_upload_home(chat_id)
        return

    if step == "up_folder_name":
        ok, result = create_folder(raw, user_id)
        if not ok:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} {result}\nSend another name:",
                         parse_mode="HTML")
            return
        state.pop("step", None)
        _up_store(chat_id, user_id, state)
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} Folder "
                              f"<b>{html_mod.escape(result)}</b> created.",
                     parse_mode="HTML")
        _UP_NAV.setdefault(user_id, {})["folder"] = result
        _UP_NAV[user_id]["files"] = []
        show_folder_files(chat_id, None, result,
                          notice="\n\U0001F4C4 Now add a .txt file with "
                                 "<b>\u2795 Add another .txt file</b>.")
        return

    if step == "up_file_name":
        folder = state.get("up_folder")
        if not folder:
            show_upload_home(chat_id)
            return
        name = raw.replace("|", "/")
        if not name:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} Name cannot be empty. Send again:",
                         parse_mode="HTML")
            return
        if len(name) > 40:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} 40 characters max. Send again:",
                         parse_mode="HTML")
            return
        if file_exists(folder, name):
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} This folder already has a file "
                                  f"named <b>{html_mod.escape(name)}</b>. Send another name:",
                         parse_mode="HTML")
            return
        state["up_file_name"] = name
        state["step"] = "up_wait_file"
        _up_store(chat_id, user_id, state)
        bot.reply_to(message,
                     f"{pe('upload', chr(0x1F4E4))} <b>UPLOAD .TXT</b>\n\n"
                     f"Folder: <b>{html_mod.escape(folder)}</b>\n"
                     f"File: <b>{html_mod.escape(name)}</b>\n\n"
                     "Send the <b>.txt</b> file now (one number per line, any country).\n"
                     "Only .txt is accepted.",
                     parse_mode="HTML")
        return

    if step == "up_country_code":
        digits = clean_number(raw)
        if not digits or len(digits) > 4:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} Send a country code like "
                                  "<code>234</code>:", parse_mode="HTML")
            return
        pending = _up_pending(state)
        grouped = [n for nums in (pending.get("groups") or {}).values() for n in nums]
        all_nums = list(dict.fromkeys(grouped or list(pending.get("all_numbers") or [])))
        if not all_nums:
            show_upload_home(chat_id)
            return
        pending["groups"] = {digits: all_nums}
        pending["override"] = digits
        state["step"] = "up_app"
        _up_store(chat_id, user_id, state)
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} All {len(all_nums)} numbers set to "
                              f"<b>{html_mod.escape(_country_name(digits))}</b>.",
                     parse_mode="HTML")
        show_upload_apps(chat_id, None, state)
        return

    if step == "up_custom_app":
        app = raw[:32]
        if not app:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} App name cannot be empty:",
                         parse_mode="HTML")
            return
        _up_pending(state)["app"] = app
        state["step"] = "up_price"
        _up_store(chat_id, user_id, state)
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} App set to "
                              f"<b>{html_mod.escape(app)}</b>.", parse_mode="HTML")
        show_upload_price(chat_id, None, state)
        return

    if step == "up_price":
        price = _parse_price(raw)
        if price is None:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} Invalid price. "
                                  "Send a number like <code>0.01</code>:", parse_mode="HTML")
            return
        _up_pending(state)["price"] = price
        state["step"] = "up_prefix"
        _up_store(chat_id, user_id, state)
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} Price set to "
                              f"<code>${price:.4f}</code>.", parse_mode="HTML")
        show_upload_prefix(chat_id, None, state)
        return

    if step == "up_folder_price":
        price = _parse_price(raw)
        if price is None:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} Invalid price. "
                                  "Send a number like <code>0.01</code>:", parse_mode="HTML")
            return
        target = state.get("up_price_target") or ()
        folder = target[1] if len(target) > 1 else state.get("up_folder")
        state.pop("step", None)
        state.pop("up_price_target", None)
        _up_store(chat_id, user_id, state)
        if not folder:
            show_upload_home(chat_id)
            return
        touched = set_folder_price(folder, price)
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} Price per OTP set to "
                              f"<code>${price:.4f}</code> on <b>{touched}</b> numbers in "
                              f"<b>{html_mod.escape(str(folder))}</b>.",
                     parse_mode="HTML")
        show_folder_files(chat_id, None, folder)
        return

    if step == "up_file_price":
        price = _parse_price(raw)
        if price is None:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} Invalid price. "
                                  "Send a number like <code>0.01</code>:", parse_mode="HTML")
            return
        target = state.get("up_price_target") or ()
        state.pop("step", None)
        state.pop("up_price_target", None)
        _up_store(chat_id, user_id, state)
        if len(target) < 3:
            show_upload_home(chat_id)
            return
        folder, fname = target[1], target[2]
        touched = set_file_price(folder, fname, price)
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} Price per OTP set to "
                              f"<code>${price:.4f}</code> on <b>{touched}</b> numbers of "
                              f"{_file_label(fname)}.", parse_mode="HTML")
        show_file_detail(chat_id, None, folder, fname)
        return

    if step == "up_prefix":
        prefix = clean_number(raw) or None
        _up_pending(state)["prefix"] = prefix
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} Prefix: "
                              f"<code>{html_mod.escape(str(prefix or '\u2014'))}</code>",
                     parse_mode="HTML")
        _up_finish(chat_id, None, state, user_id)
        return

    if step == "up_rename":
        target = state.get("up_target")
        if not target:
            show_upload_home(chat_id)
            return
        ok, result = rename_file(target[0], target[1], raw)
        if not ok:
            bot.reply_to(message, f"{pe('cross', chr(0x274C))} {result}\nSend another name:",
                         parse_mode="HTML")
            return
        state.pop("step", None)
        state.pop("up_target", None)
        _up_store(chat_id, user_id, state)
        bot.reply_to(message, f"{pe('checkmark', chr(0x2705))} Renamed to "
                              f"<b>{html_mod.escape(result)}</b>.", parse_mode="HTML")
        show_folder_files(chat_id, None, target[0])
        return


@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict)
                     and get_state(msg).get("step") == "up_wait_file"
                     and is_admin(msg.from_user.id),
                     content_types=['document', 'photo', 'video', 'audio', 'voice', 'text'])
def up_file_upload_handler(message):
    """Receive the .txt for the pending file; reject anything that is not .txt."""
    state = get_state(message)
    user_id = message.from_user.id
    chat_id = message.chat.id

    def _reject(text):
        bot.reply_to(message, text, parse_mode="HTML")

    if message.content_type != 'document':
        _reject(f"{pe('cross', chr(0x274C))} That is not a .txt file.\n"
                "Send a <b>.txt</b> attachment \u2014 .csv, .xlsx, images and audio "
                "are not accepted.")
        return

    doc = message.document
    fname = doc.file_name or ""
    if not fname.lower().endswith(".txt"):
        _reject(f"{pe('cross', chr(0x274C))} Only <b>.txt</b> files are accepted \u2014 "
                f"got <code>{html_mod.escape(fname or 'unnamed')}</code>.\n"
                ".csv, .xlsx, images and audio are not accepted.")
        return

    folder = state.get("up_folder")
    if not folder:
        clear_state(message)
        _reject(f"{pe('cross', chr(0x274C))} Session expired \u2014 start again from Upload.")
        show_upload_home(chat_id)
        return

    file_name = str(state.get("up_file_name") or "").strip()
    if not file_name:
        # Auto name from the upload itself, made unique inside the folder: two
        # files sharing one name would merge into a single entry in the list.
        base = os.path.splitext(os.path.basename(fname or ""))[0].strip()[:40] or "stock"
        file_name, n = base, 2
        while file_exists(folder, file_name):
            suffix = f" ({n})"
            file_name = base[:max(1, 40 - len(suffix))] + suffix
            n += 1

    try:
        file_info = bot.get_file(doc.file_id)
        payload = bot.download_file(file_info.file_path)
    except Exception as e:
        logger.warning(f"upload: download failed: {e}")
        _reject(f"{pe('cross', chr(0x274C))} Could not download that file. Try again.")
        return

    try:
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        staged = os.path.join(UPLOAD_DIR, f"{int(time.time())}_{os.path.basename(fname)}")
        with open(staged, "wb") as f:
            f.write(payload)
    except Exception as e:
        logger.warning(f"upload: staging failed: {e}")
        staged = None

    try:
        text = payload.decode("utf-8", errors="replace")
    except Exception:
        text = ""

    numbers = parse_txt_numbers(text)
    if not numbers:
        _reject(f"{pe('cross', chr(0x274C))} No usable numbers found in that file.")
        return

    groups, skipped = group_numbers_by_country(numbers)

    # Every parsed number is kept in the pending state: when no country matched,
    # the country step has to be able to regroup them, and it used to look only
    # at pending["groups"] (empty in that case), so the upload dead-ended.
    pending = {
        "folder": folder,
        "file_name": file_name,
        "path": staged,
        "groups": groups,
        "all_numbers": numbers,
        "skipped": skipped,
        "app": "WhatsApp",
        "price": None,
        "prefix": detect_prefix(numbers) if groups else None,
    }
    state["up_pending"] = pending
    state["step"] = "up_countries" if groups else "up_country_code"
    _up_store(chat_id, user_id, state)
    if groups:
        show_upload_countries(chat_id, None, state)
        return
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(ibtn("Cancel", callback_data="up_cancel", style="danger", icon="cross"))
    bot.send_message(chat_id,
                     f"{pe('earth', chr(0x1F30D))} <b>SET COUNTRY</b>\n\n"
                     f"{pe('stats', chr(0x1F4CA))} <b>Numbers read:</b> {len(numbers)}\n\n"
                     "No country could be detected. Send the country code for every number "
                     "in this file (e.g. <code>234</code> for Nigeria, <code>1</code> for USA).",
                     parse_mode="HTML", reply_markup=markup)

# Media senders: captions are passed as a keyword in this codebase, so upgrade
# that keyword and fall back the same way if Telegram refuses the premium tag.
def _wrap_caption_method(name):
    orig = getattr(bot, name, None)
    if orig is None:
        return
    def wrapper(*args, **kwargs):
        if isinstance(kwargs.get("caption"), str):
            kwargs["caption"] = _premiumize_arg(kwargs["caption"], kwargs)
        try:
            return orig(*args, **kwargs)
        except Exception as e:
            if not _premium_rejected(e):
                raise
            logger.warning(f"Telegram rejected premium emoji on {name}: {e}")
            if isinstance(kwargs.get("caption"), str):
                kwargs["caption"] = _strip_premium_text(kwargs["caption"])
            return orig(*args, **kwargs)
    setattr(bot, name, wrapper)

for _m in ("send_photo", "send_video", "send_document", "send_voice",
           "send_audio", "send_animation", "send_video_note",
           "send_paid_media", "copy_message"):
    _wrap_caption_method(_m)

logger.info(
    "Premium emoji: body-upgrade map=%s glyphs, named icons=%s, %s",
    len(PREMIUM_BODY_IDS), len(PREMIUM_NAMED),
    "enabled" if PREMIUM_EMOJI_OK else "disabled",
)

# =========================== BROADCAST STOCK UPDATE (placed after bot init) ===========================

def _broadcast_enabled():
    """Admin toggle for stock broadcasts (default: on)."""
    try:
        val = str(get_setting('stock_broadcast_on') or '1').strip().lower()
    except Exception:
        val = '1'
    return val not in ('0', 'off', 'false', 'no', 'n', 'disabled')


def broadcast_stock_update(country_code, app_name, number_count, numbers=None,
                           price=None, folder_name=None, groups=None):
    """Broadcast the 'New Stock Added' card to every user.

    The card never contains the numbers themselves — the Get Numbers button is
    the only entry point, so the list stays behind one tap.
    """
    try:
        if not _broadcast_enabled():
            logger.info("[STOCK BROADCAST] disabled by setting - skipped")
            return
        if groups:
            countries = list(groups.keys())
            total = int(number_count) if number_count else sum(len(v) for v in groups.values())
            flat = [n for v in groups.values() for n in v]
        else:
            countries = [country_code] if country_code else []
            total = int(number_count or 0)
            flat = list(numbers or [])
        label = (folder_name or (_country_name(country_code) if country_code else "Stock"))
        prefix = detect_prefix(flat)
        card = build_stock_broadcast_card(label, app_name, total, countries, price, prefix)

        if folder_name:
            key = _folder_callback_key(folder_name)
        else:
            key = f"c:{country_code}|{app_name or 'WhatsApp'}"
        callback = f"stock_get|{key}"
        if len(callback.encode()) > 64:
            logger.warning(f"stock callback too long, truncating: {callback!r}")
            callback = callback.encode()[:64].decode("utf-8", "ignore")

        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Get Numbers", callback_data=callback, style="success", icon="fire"))
        sent = failed = 0
        first_err = ""
        for uid in get_all_users():
            for attempt in range(3):
                try:
                    bot.send_message(uid, card, parse_mode="HTML", reply_markup=markup)
                    sent += 1
                    break
                except Exception as e:
                    msg = str(e)
                    wait = _retry_after(msg) if '429' in msg or 'retry after' in msg.lower() else 0
                    if wait and attempt < 2:
                        logger.warning(f"[STOCK BROADCAST] rate limited, waiting {wait}s")
                        time.sleep(wait)
                        continue
                    failed += 1
                    if not first_err:
                        first_err = msg[:200]
                    logger.warning(f"Failed to send stock update to {uid}: {msg[:200]}")
                    break
            # ~20 msg/s keeps us under Telegram's per-chat/global flood limit
            time.sleep(0.05)
        logger.info(f"[STOCK BROADCAST] {label} → sent={sent} failed={failed} "
                    f"total={total}" + (f" first_error={first_err}" if first_err else ""))
    except Exception as e:
        logger.error(f"broadcast_stock_update failed: {e}")

# =========================== FORCE SUB CHECK ===========================
def force_sub_check(user_id):
    if get_setting('force_sub_enabled') != '1':
        return True
    channels = get_force_sub_channels(enabled_only=True)
    if not channels:
        return True
    for _, url, _ in channels:
        try:
            if url.startswith("https://t.me/"):
                ch = "@" + url.split("/")[-1]
            elif url.startswith("@"):
                ch = url
            else:
                continue
            member = bot.get_chat_member(ch, user_id)
            status = getattr(member, 'status', None)
            if status in ["member", "administrator", "creator"]:
                continue
            else:
                return False
        except Exception as e:
            # FIXED: Don't return False on exception -- bot might not be
            # admin of the channel, or API rate-limit. Skip this channel
            # so joined users aren't wrongly blocked.
            logger.warning(f"Force sub check error for {url}: {e}")
            continue
    return True

def force_sub_markup():
    channels = get_force_sub_channels(enabled_only=True)
    if not channels:
        return None
    markup = types.InlineKeyboardMarkup()
    for _, url, desc in channels:
        text = desc if desc else "Subscribe"
        markup.add(ibtn(text, url=url, style="primary", icon="announcement"))
    markup.add(ibtn("Verified", callback_data="check_sub", style="success", icon="checkmark"))
    return markup

# =========================== SENDING FUNCTIONS ===========================
def send_otp_to_user_and_group(date_str, number, sms, app_name=None, service_hint=None):
    # One live event can reach us twice: the socket server emits both 'sms' and
    # 'message' on some deployments, and a reconnect replays what we missed.
    # Without this the same SMS was posted to the group twice and paid twice.
    # The key is bucketed by five minutes so a replay is dropped while a real
    # resend later on still goes through.
    try:
        _bucket = int(time.time() // 300)
        _digits = re.sub(r'\D', '', str(number or ''))
        _body = re.sub(r'\s+', ' ', str(sms or '')).strip()
        _event_key = hashlib.md5(f"{_digits}|{_body}".encode('utf-8', 'ignore')).hexdigest()
        _bucket_key = f"live:{_bucket}:{_event_key}"
        if is_otp_seen(_bucket_key):
            logger.info(f"[LIVE] duplicate event for {_digits} skipped")
            return
        mark_otp_seen(_bucket_key)
    except Exception as _dedupe_err:
        logger.warning(f"[LIVE] dedupe check failed (continuing): {_dedupe_err}")

    otp = extract_otp(sms)
    if not has_otp_code(otp):
        otp = ''          # one canonical "no code" value for the whole path
    # Same OTP on the same number is dropped every time (no group post,
    # no DM, no balance credit).
    if not claim_otp_once(number, otp, sms):
        logger.info(f"[REPEAT] dropped repeated OTP on {number}")
        return
    country_name, iso, _ = get_country_info(number)
    # One resolver for every path: panel CLI/originator -> brand in the SMS
    # body -> the app this number was sold under -> "UNKNOWN". Never "SMS",
    # never "unknown", never a shortcode, never the delivery number.
    service = normalize_app_label(app_name, sms, number,
                                  service_hint=service_hint,
                                  extra_hints=[get_setting('default_app')])

    # No service/brand filtering: every new OTP is delivered to the DM and
    # the OTP groups immediately (repeats are still handled by the guard).
    logger.info(f"[OTP] Processing: number={number}, service={service}, app_name={app_name}")

    user_id = get_user_by_number(number)
    logger.info(f"IVASMS: get_user_by_number('{number}') => {user_id}")
    try:
        log_otp(number, otp, sms, user_id, panel="IVASMS Live", app_name=service)
    except Exception as e:
        logger.error(f"log_otp failed: {e}")

    # Credit at this number's folder/file price and read the new balance back,
    # so the card below always shows the money that just landed. A message
    # without a code is paid too - it is still a delivered SMS - and the body
    # is passed in so the dedupe key can be built from it.
    if user_id:
        per_otp, new_balance = credit_otp_for_user(
            user_id, number, service=service, otp=otp,
            service_hint=service_hint, sms_text=sms, already_claimed=True)
    else:
        per_otp, new_balance = None, None

    if user_id:
        try:
            send_otp_card_dm(user_id, number, otp, service, iso, sms_text=sms,
                             price=per_otp, balance=new_balance, user_id=user_id)
            logger.info(f"OTP sent to user {user_id}")
        except Exception as e:
            logger.error(f"DM failed: {e}")

    try:
        number_link, channel_link = _otp_group_links()
        text, kb = build_group_otp_card(number, otp, service, iso, sms_text=sms,
                                        number_link=number_link,
                                        channel_link=channel_link,
                                        panel_name="IVASMS Live")
        send_to_telegram_group(text, otp, number, kb)
    except Exception as e:
        logger.error(f"send_to_telegram_group failed: {e}")

    # Forward OTP to admin in real-time
    try:
        send_otp_to_admin(date_str, number, otp, service, country_name, sms)
    except Exception as rt_err:
        logger.debug(f"Real-time OTP to admin failed: {rt_err}")

def _otp_group_links():
    """URLs for the OTP group's NUMBER / CHANNEL buttons."""
    bot_link = get_setting('bot_link') or 'https://t.me/Anon_MatrixxV3bot'
    number_link = get_setting('number_link') or bot_link
    channel_link = get_setting('channel_link') or 'https://t.me/Anonmatrixx_channel'
    return number_link, channel_link


def _otp_group_iso(number, hint=None):
    """ISO-2 for the group post: a clean panel hint wins, then the number's
    dialling prefix, then the hint resolved as a country name/dial code."""
    h = str(hint or "").strip()
    if len(h) == 2 and h.isalpha():
        return h.upper()
    _name, iso, _x = get_country_info(str(number or ""))
    if iso and iso != "UN":
        return iso
    if h:
        up = h.upper()
        iso = _NAME_TO_ISO.get(up)
        if iso and iso != "UN":
            return iso
        for _dial, (_n, _i) in COUNTRY_CODES.items():
            if _n.upper() == up:
                return _i
        _n2, iso2, _x2 = get_country_info(h)
        if iso2 and iso2 != "UN":
            return iso2
    return ""


def _tg_post(url, payload):
    """POST one raw Bot API call; returns (status_code, body_text)."""
    try:
        resp = requests.post(url, data=payload, timeout=30)
        return resp.status_code, resp.text or ""
    except Exception as e:
        return 0, str(e)


def _tg_msg_id(body):
    """message_id from a sendMessage response body, or 0."""
    try:
        return int(json.loads(body)["result"]["message_id"])
    except Exception:
        return 0


def _retry_after(body):
    """Seconds to wait from a 429 response (default 10).

    Handles both Telegram's JSON form (`"retry_after": 7`) and the plain
    `retry after 7` text used by tests/bridges.
    """
    m = re.search(r"retry(?:[ _]?after)?[\"\s:=]+(\d+)", str(body), re.IGNORECASE)
    return int(m.group(1)) + 1 if m else 10


# Telegram rejects any sendMessage body over 4096 characters, so long SMS
# bodies are split into chunks that are each independently valid HTML.
TELEGRAM_TEXT_LIMIT = 4096
CHUNK_MAX_ATTEMPTS = 3
CHUNK_RETRY_BACKOFF = 2.0
_VOID_HTML_TAGS = {"br", "hr", "img", "meta", "input", "wbr"}


def _html_tag_name(raw):
    m = re.match(r'</?\s*([a-zA-Z][a-zA-Z0-9_-]*)', raw or "")
    return m.group(1).lower() if m else ""


def _html_closing_tag(raw):
    """Closing tag for an opening tag (void/self-closing tags need none)."""
    name = _html_tag_name(raw)
    if not name or name in _VOID_HTML_TAGS:
        return ""
    return f"</{name}>"


def _html_track_tag(atom, stack):
    """Update the open-tag stack for one whole tag atom."""
    if not (atom.startswith("<") and atom.endswith(">")):
        return
    if atom.startswith("</"):
        name = _html_tag_name(atom)
        for i in range(len(stack) - 1, -1, -1):
            if _html_tag_name(stack[i]) == name:
                del stack[i]
                break
        return
    if atom.endswith("/>") or _html_tag_name(atom) in _VOID_HTML_TAGS:
        return
    stack.append(atom)


def _html_atoms(text):
    """Tokenize HTML text into atomic pieces: tags, entities, whitespace, words."""
    atoms = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "<":
            j = text.find(">", i + 1)
            j = n - 1 if j == -1 else j
            atoms.append(text[i:j + 1])
            i = j + 1
        elif ch == "&":
            j = text.find(";", i + 1)
            if j != -1 and j - i <= 12:
                atoms.append(text[i:j + 1])
                i = j + 1
            else:
                atoms.append(ch)
                i += 1
        elif ch.isspace():
            j = i
            while j < n and text[j].isspace():
                j += 1
            atoms.append(text[i:j])
            i = j
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "<&":
                j += 1
            atoms.append(text[i:j])
            i = j
    return atoms


def _safe_cut_atom(atom, room):
    """How much of an atom may be cut at a chunk boundary (tags/entities: none)."""
    if room <= 0:
        return ""
    if atom.startswith("<") or atom.startswith("&"):
        return "" if len(atom) > room else atom
    return atom if len(atom) <= room else atom[:room]


def split_html_message(text, limit=TELEGRAM_TEXT_LIMIT):
    """Split an HTML message into chunks that each fit Telegram's limit.

    - never splits inside an HTML tag (<...>) or an entity (&...;)
    - closes open tags at a chunk boundary and reopens them on the next
      chunk, so every chunk is valid HTML on its own (and those reopened /
      closing tags count against the limit)
    - prefers a newline, then breaks at a word boundary — a hard cut is only
      used for a single atom longer than the whole limit (e.g. a huge URL)
    """
    text = str(text or "")
    if len(text) <= limit:
        return [text]
    chunks = []
    stack = []     # open tags, raw source, in order
    prefix = ""    # reopened tags at the start of the current chunk
    content = ""   # content of the current chunk (prefix not included)
    cur_len = 0    # len(prefix) + len(content)

    def suffix():
        return "".join(reversed([_html_closing_tag(t) for t in stack]))

    def flush(spill=""):
        nonlocal prefix, content, cur_len
        body = content.strip()
        if body:
            chunks.append(prefix + body + suffix())
        prefix = "".join(stack)
        content = spill
        cur_len = len(prefix) + len(content)

    for atom in _html_atoms(text):
        if not atom:
            continue
        if atom.isspace() and not content:
            continue  # never start a chunk with whitespace
        while atom and cur_len + len(suffix()) + len(atom) > limit:
            # Prefer a newline boundary near the cut point when one exists
            span = len(content)
            nl = content.rfind("\n", max(0, span - max(40, span // 4)))
            if nl != -1 and span - nl > 1:
                spill = content[nl + 1:].lstrip()
                content = content[:nl]
                flush(spill=spill)
                continue
            if content:
                # Not enough room left: end the chunk on a word boundary
                flush()
                continue
            # A fresh chunk still cannot hold this atom
            room = limit - cur_len - len(suffix())
            if room > 0:
                cut = _safe_cut_atom(atom, room)
                if cut:
                    content += cut
                    cur_len += len(cut)
                    atom = atom[len(cut):]
                    continue
            # Pathological: a single atom longer than the whole limit
            content += atom
            cur_len += len(atom)
            atom = ""
            break
        if atom:
            _html_track_tag(atom, stack)
            content += atom
            cur_len += len(atom)
    flush()
    return chunks or [text]


def _group_autodelete_seconds():
    """Seconds before an OTP group post is deleted (0 keeps it forever).

    OTP group posts are never deleted now: only an explicit positive admin
    setting enables auto-delete.
    """
    try:
        return max(0, int(float(get_setting('otp_group_autodelete') or 0)))
    except (TypeError, ValueError):
        return 0


def _schedule_delete(chat_id, msg_id, delay=None):
    """Delete one Bot API message after `delay` seconds (errors ignored)."""
    if delay is None:
        delay = _group_autodelete_seconds()
    if delay <= 0 or not msg_id:
        return
    def _do():
        try:
            time.sleep(delay)
            requests.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/deleteMessage",
                data={"chat_id": chat_id, "message_id": msg_id}, timeout=10)
        except Exception:
            pass
    threading.Thread(target=_do, daemon=True).start()


# ===================== MATRIXX OTP CARD (group post) =====================
# Every knob below is editable from Admin Panel -> OTP Card. The value here is
# only the shipped default, used until the admin flips a switch.
_OTP_CARD_DEFAULTS = {
    'otp_card_on': '1',
    'otp_card_header': 'Matrixx',
    'otp_card_lang': 'EN',
    'otp_card_show_app': '1',
    'otp_card_show_number': '1',
    'otp_card_show_time': '1',
    'otp_card_mask': 'none',
    'otp_card_copy': '1',
    'otp_card_money': '1',
    'otp_card_full_sms': '1',
    'otp_card_box_premium': '0',
    'otp_card_botlink': '0',
    'traffic_window_minutes': '60',
}

# Masking is retired: cards always show the full number, so the only style
# the admin panel can select is "none". The tuple stays for the old handlers.
_OTP_CARD_MASK_STYLES = ("none",)

# Values extract_otp() returns when the SMS carried no usable code.
_NO_CODE_VALUES = ('', 'N/A', 'NA', 'NOOTP', 'NO_OTP', 'NONE', 'NULL', '-', '?')

def _card_setting(key):
    """Read a card setting, falling back to the shipped default."""
    val = get_setting(key)
    if val is None or (isinstance(val, str) and not val.strip()):
        return _OTP_CARD_DEFAULTS.get(key, '')
    return val

def _card_flag(key):
    """True when a boolean card setting is switched on."""
    return str(_card_setting(key)).strip().lower() in ('1', 'on', 'true', 'yes', 'y')

def otp_mask_number(number, style='default'):
    """Full number, formatted for display: +2348024126325.

    Masking is retired. The admin asked for the complete number on every card
    and in every group post, so `style` is accepted (old callers pass it) and
    ignored - the number is always shown in full.
    """
    raw = str(number or '').strip()
    digits = re.sub(r'\D', '', raw)
    if not digits:
        return html_mod.escape(raw) if raw else 'N/A'
    return '+' + digits


def _mask_card_number(number):
    """Full number for a message body (HTML-safe). Nothing is masked."""
    raw = str(number or '').strip()
    digits = re.sub(r'\D', '', raw)
    if digits:
        return '+' + digits
    return html_mod.escape(raw) if raw else 'N/A'


def _card_excerpt(text, limit=900):
    """Plain-text SMS body, trimmed for the card."""
    clean = re.sub(r'\s+', ' ', strip_html_tags(str(text or ''))).strip()
    if len(clean) > limit:
        clean = clean[:limit].rstrip() + '...'
    return clean

UNKNOWN_APP_LABEL = 'UNKNOWN'

_JUNK_SERVICE_LABELS = {'unknown', 'none', 'null', 'nil', 'na', 'n/a', 'sms',
                        'info', 'notify', 'notification', 'sender', '-'}

_PRETTY_SERVICE_LABELS = {
    'whatsapp': 'WhatsApp', 'facebook': 'Facebook', 'instagram': 'Instagram',
    'telegram': 'Telegram', 'whatsappbusiness': 'WhatsApp', 'twitter': 'X',
    'x': 'X', 'google': 'Google', 'gmail': 'Google', 'discord': 'Discord',
    'line': 'LINE', 'viber': 'Viber', 'skype': 'Skype', 'snapchat': 'Snapchat',
    'tiktok': 'TikTok', 'amazon': 'Amazon', 'apple': 'Apple', 'imessage': 'iMessage',
    'microsoft': 'Microsoft', 'linkedin': 'LinkedIn', 'uber': 'Uber',
    'airbnb': 'Airbnb', 'netflix': 'Netflix', 'spotify': 'Spotify',
    'youtube': 'YouTube', 'github': 'GitHub', 'pinterest': 'Pinterest',
    'paypal': 'PayPal', 'booking': 'Booking.com', 'binance': 'Binance',
    'bybit': 'Bybit', 'okx': 'OKX', 'kucoin': 'KuCoin', 'trustwallet': 'Trust Wallet',
    'imo': 'imo', 'wechat': 'WeChat', 'signal': 'Signal', 'truecaller': 'Truecaller',
    'rebtel': 'Rebtel', 'talkatone': 'Talkatone', 'textnow': 'TextNow',
    'textplus': 'TextPlus', 'hushed': 'Hushed', 'mtn': 'MTN', 'airtel': 'Airtel',
    'globacom': 'Glo', '9mobile': '9mobile', 'vodacom': 'Vodacom',
    'safaricom': 'Safaricom', 'tigo': 'Tigo', 'gtbank': 'GTBank', 'uba': 'UBA',
    'fcmb': 'FCMB', 'opay': 'OPay', 'palmpay': 'PalmPay',
    'moniepoint': 'Moniepoint', 'kuda': 'Kuda', 'piggyvest': 'PiggyVest',
    'paystack': 'Paystack', 'flutterwave': 'Flutterwave', 'bolt': 'Bolt',
    'glovo': 'Glovo', 'jumia': 'Jumia', 'dhl': 'DHL', 'fedex': 'FedEx',
    'ups': 'UPS', 'ebay': 'eBay', 'temu': 'Temu', 'shein': 'SHEIN',
    'walmart': 'Walmart', 'aliexpress': 'AliExpress', 'alibaba': 'Alibaba',
    'bet9ja': 'Bet9ja', 'sportybet': 'SportyBet', '1xbet': '1xBet',
    'megapari': 'Megapari', 'betwinner': 'Betwinner', 'melbet': 'Melbet',
    'parimatch': 'Parimatch', '22bet': '22Bet', 'betano': 'Betano',
    'betfair': 'Betfair', 'pokerstars': 'PokerStars', '1win': '1win',
    'mostbet': 'Mostbet', 'cashapp': 'Cash App', 'venmo': 'Venmo',
    'zelle': 'Zelle', 'wise': 'Wise', 'revolut': 'Revolut', 'monzo': 'Monzo',
    'chime': 'Chime', 'metamask': 'MetaMask', 'luno': 'Luno',
    'yellowcard': 'Yellow Card', 'stripe': 'Stripe', 'neteller': 'Neteller',
    'skrill': 'Skrill', 'payoneer': 'Payoneer', 'coinbase': 'Coinbase',
    'roblox': 'Roblox', 'twitch': 'Twitch', 'reddit': 'Reddit', 'steam': 'Steam',
    'playstation': 'PlayStation', 'xbox': 'Xbox', 'zoom': 'Zoom', 'messenger': 'Messenger',
    'truthsocial': 'Truth Social', 'tinder': 'Tinder', 'badoo': 'Badoo',
    'bumble': 'Bumble', 'grindr': 'Grindr', 'absa': 'Absa', 'fnb': 'FNB',
    'nedbank': 'Nedbank', 'capitec': 'Capitec', 'stanbic': 'Stanbic',
    'ecobank': 'Ecobank', 'accessbank': 'Access Bank', 'zenithbank': 'Zenith Bank',
    'firstbank': 'First Bank', 'wema': 'Wema Bank', 'sterlingbank': 'Sterling Bank',
    'fidelitybank': 'Fidelity Bank', 'unionbank': 'Union Bank',
    'polarisbank': 'Polaris Bank', 'googlevoice': 'Google Voice',
    'boltfood': 'Bolt Food', 'stcpay': 'STC Pay', 'olx': 'OLX', 'tala': 'Tala',
}


def is_junk_app_label(label):
    """True for empty / placeholder / digit-only labels ("unknown", "12018...")."""
    key = re.sub(r'\s+', ' ', str(label or '')).strip().lower()
    if not key or key in _JUNK_SERVICE_LABELS:
        return True
    if not re.search(r'[A-Za-z\u0600-\u06FF]', key):
        return True          # digits / punctuation only
    if len(key) < 2:
        return True
    return False


def _clean_raw_label(raw, number=None):
    """Strip shortcodes / the delivery number out of a panel's sender column."""
    label = re.sub(r'\s+', ' ', str(raw or '')).strip()
    number_digits = re.sub(r'\D', '', str(number or ''))
    if label:
        digits_in_label = re.sub(r'\D', '', label)
        if digits_in_label and len(digits_in_label) >= 5:
            stripped = re.sub(r'\d{5,}', ' ', label).strip(' -_|·:.,#')
            label = stripped if stripped else ''
    if number_digits and label and re.sub(r'\D', '', label) == number_digits:
        label = ''
    return '' if is_junk_app_label(label) else label


def _numeric_sender_label(raw, number=None):
    """Keep a numeric panel sender/CLI, but never mistake the recipient for it."""
    value = str(raw or '').strip()
    digits = re.sub(r'\D', '', value)
    if not (5 <= len(digits) <= 15) or not re.fullmatch(r'\+?[\d\s().-]+', value):
        return ''
    if digits == re.sub(r'\D', '', str(number or '')):
        return ''
    return ('+' if value.startswith('+') else '') + digits


def _pretty_label(label):
    """'whatsapp' / 'WHATSAPP' -> 'WhatsApp'; unknown brands keep their casing."""
    label = re.sub(r'\s+', ' ', str(label or '')).strip(' -_|·:.,#')
    if not label:
        return ''
    key = label.lower().replace(' ', '').replace('.', '')
    if key in _PRETTY_SERVICE_LABELS:
        return _PRETTY_SERVICE_LABELS[key]
    if label.islower() or label.isupper():
        label = label[:1].upper() + label[1:].lower() if label.isupper() else label[:1].upper() + label[1:]
    return label if len(label) <= 24 else label[:23].rstrip() + '…'


def normalize_app_label(raw=None, sms_text=None, number=None, extra_hints=None,
                        use_stock=True, service_hint=None,
                        panel_service_override=None):
    """The single source of truth for an app/service name.

    Chain (first real hit wins):
      1. the admin's override for this panel (if any)
      2. the panel's own CLI / sender / originator column
      3. `service_hint` — the same field, passed in by the poller
      4. the brand named inside the SMS body
      5. the app the number was sold under (combos / stock)
      6. extra caller hints (admin default app, folder app, ...)
      7. "UNKNOWN" — never "SMS", never a phone number, never empty

    Getting this right matters twice: the card shows the name, and the OTP
    price is matched on it, so a wrong label used to under-credit users.
    """
    override = _clean_raw_label(panel_service_override, number)
    if override:
        return _pretty_label(override)

    for candidate in (raw, service_hint):
        numeric_sender = _numeric_sender_label(candidate, number)
        if numeric_sender:
            return numeric_sender
        label = _clean_raw_label(candidate, number)
        if label:
            if use_stock and number:
                try:
                    stock_app = get_app_for_folder_number(number, label)
                except Exception:
                    stock_app = ''
                stock_app = _clean_raw_label(stock_app, number)
                if stock_app:
                    return _pretty_label(stock_app)
                if is_stock_folder_name(label):
                    continue
            return _pretty_label(label)

    detected = ''
    try:
        detected = detect_service(sms_text or '')
    except Exception:
        detected = ''
    if detected:
        return _pretty_label(detected)

    if use_stock and number:
        try:
            stock_app = get_app_for_number(number)
        except Exception:
            stock_app = ''
        stock_app = _clean_raw_label(stock_app, number)
        if stock_app:
            return _pretty_label(stock_app)

    for hint in (extra_hints or []):
        hint_clean = _clean_raw_label(hint, number)
        if hint_clean:
            return _pretty_label(hint_clean)

    return UNKNOWN_APP_LABEL


def resolve_otp_service(sms, number=None):
    """App name for one parsed panel row.

    Panels put the real service in their CLI/sender/originator column far more
    often than inside the SMS body, so that column is tried first and the body
    is only a fallback. Never returns a blank or a digit blob.
    """
    if not isinstance(sms, dict):
        return UNKNOWN_APP_LABEL
    num = number or sms.get('phone') or sms.get('number') or ''
    hint = (sms.get('service_hint') or sms.get('sender') or sms.get('cli')
            or sms.get('originator') or sms.get('client') or '')
    return normalize_app_label(
        sms.get('service'), sms.get('full_text') or sms.get('message'), num,
        service_hint=hint,
        panel_service_override=sms.get('service_override'),
        extra_hints=[get_setting('default_app')])


def sanitize_service_label(raw, sms_text=None, number=None):
    """Backwards-compatible wrapper (no stock lookup — panel parsers call this
    once per row, so it stays a pure string operation)."""
    return normalize_app_label(raw, sms_text, number, use_stock=False)


def _card_money(number, app_hint=None, user_id=None):
    """(price, balance) for the user who owns this OTP.

    `user_id` is the user we just credited — preferred over re-resolving the
    owner from assigned_number, which comes back empty as soon as an admin
    clears an assignment (that is how a paid OTP could show no money at all).
    """
    try:
        digits = re.sub(r'\D', '', str(number or ''))
        uid = user_id
        if not uid:
            if not digits:
                return None, None
            uid = get_user_by_number(digits)
        if not uid:
            return None, None
        return resolve_credit_price(digits, app_hint=app_hint), get_balance(uid)
    except Exception as e:
        logger.debug(f"otp card money lookup failed: {e}")
        return None, None

_SMALL_CAPS = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘqʀsᴛᴜᴠᴡxʏᴢ")


def tiny_text(value):
    """Unicode small-caps text, used as the very small panel label."""
    return str(value or "").lower().translate(_SMALL_CAPS)


def _otp_card_parts(number, otp, service=None, iso=None, *, sms_text=None,
                    price=None, balance=None, app_hint=None, user_id=None,
                    for_group=False, number_link=None, channel_link=None,
                    header=None, lang=None, panel_name=None):
    """Build the card sent to a user's DM or posted into the OTP groups.

    Number: always the FULL number (dial code + every digit). Nothing is
    masked anywhere - not in the DM card, not in the group post.

    Code: when the SMS carries a code the card leads with it; when it does
    not, the card is still built and the whole SMS body is quoted, so a
    message is never dropped just because no OTP could be extracted.

    GROUP:
        #NG FIRE +2348024126325 | HelaBet
        <blockquote> full SMS body </blockquote>
        [green] HelaBet | 177044
        [blue] NUMBER | [blue] CHANNEL

    DM:
        #NG FIRE +2348024126325 | HelaBet . 20:25
        <blockquote> full SMS body </blockquote>
        [green] NG | Matrixx
        [blue] Added +0.007 | [red] Bal 1.2340
    """
    otp_plain = str(otp or '').strip()
    has_code = has_otp_code(otp_plain)
    iso_v = str(iso or '').strip().upper() or 'UN'
    svc = normalize_app_label(service, sms_text, number,
                              extra_hints=[get_setting('default_app')])
    header = str(header or _card_setting('otp_card_header') or 'Matrixx').strip() or 'Matrixx'
    body = str(sms_text or '').strip()
    # Group posts hide the code as ****; DMs keep the real code. The copy
    # button still copies the real OTP in both places.
    otp_show = '****' if (for_group and has_code) else otp_plain
    body_show = body
    if for_group and has_code and otp_plain:
        body_show = body.replace(otp_plain, '****')

    # Full number, always: digits are shown as they are, the mask is gone.
    digits = re.sub(r'\D', '', str(number or ''))
    full_number = ('+' + digits) if digits else str(number or '').strip()
    display_number = html_mod.escape(full_number)

    try:
        flag = country_flag(number)
    except Exception:
        flag = ''

    fire = pe('fire', '\U0001F525')
    show_number = bool(display_number) and (for_group or
                                            _card_flag('otp_card_show_number'))
    # "UNKNOWN" tells the reader nothing, so it is left off the line instead of
    # being printed as if it were a brand.
    show_app = (bool(svc) and str(svc).strip().upper() != UNKNOWN_APP_LABEL
                and (for_group or _card_flag('otp_card_show_app')))

    # Plain text number (NO <code>) so it is not tappable/copyable
    line_parts = []
    if flag:
        line_parts.append(flag)
    line_parts.append(html_mod.escape('#' + iso_v))
    line_parts.append(fire)
    if show_number:
        line_parts.append(display_number)
    if show_app:
        line_parts.append('|')
        line_parts.append(html_mod.escape(str(svc)))
    if (not for_group) and _card_flag('otp_card_show_time'):
        line_parts.append('\u00b7 ' + datetime.now().strftime('%H:%M'))
    line_text = ' '.join(p for p in line_parts if p)

    # "Card Format" OFF: one plain, readable block, no buttons at all.
    if not _card_flag('otp_card_on'):
        plain = [strip_html_tags(line_text)]
        if has_code:
            plain.append("CODE: " + otp_show)
        if body:
            plain.append("SMS: " + body_show)
        plain_text = "\n".join(p for p in plain if p)
        return plain_text, None, plain_text

    money_on = (not for_group) and _card_flag('otp_card_money')
    if money_on and (price is None or balance is None):
        live_price, live_balance = _card_money(number, app_hint=app_hint or svc,
                                               user_id=user_id)
        if price is None:
            price = live_price
        if balance is None and live_balance is not None:
            balance = live_balance

    # Always quote the full SMS body in both the DM and the group, even when a
    # code was extracted. Nothing is dropped or trimmed from the message text.
    quote_body = bool(body)
    text = line_text
    if quote_body:
        expandable = " expandable" if _card_flag('otp_card_box_premium') else ""
        text += f"\n\n<blockquote{expandable}>" + html_mod.escape(body_show) + "</blockquote>"
    # Group post: panel name as very small text below the card.
    if for_group and panel_name:
        text += ("\n<i><code>"
                 + html_mod.escape(tiny_text("panel · " + str(panel_name)))
                 + "</code></i>")

    # Plain twin: everything the card shows, in text order, for clients that
    # reject HTML or the keyboard.
    fb_parts = [strip_html_tags(line_text)]
    if has_code:
        fb_parts.append("CODE: " + otp_show)
    if body:
        fb_parts.append("SMS: " + body_show)
    if money_on and price is not None:
        try:
            if float(price) > 0:
                fb_parts.append("ADDED: +" + format(float(price), '.3f'))
        except (TypeError, ValueError):
            pass
    if money_on and balance is not None:
        try:
            fb_parts.append("BAL: " + format(float(balance), '.4f'))
        except (TypeError, ValueError):
            pass
    fallback = "\n".join(p for p in fb_parts if p)

    markup = types.InlineKeyboardMarkup()

    def card_button(label, *, style, icon, copy_text_str=None,
                    callback_data=None, url=None):
        text_lbl, icon_id = _btn_text_and_icon(str(label), icon, None)
        kwargs = {"text": text_lbl}
        if copy_text_str:
            kwargs["callback_data"] = callback_data or "fake_copy_btn"
        else:
            if callback_data:
                kwargs["callback_data"] = callback_data
            if url:
                kwargs["url"] = url
        try:
            copy_btn = (types.CopyTextButton(text=str(copy_text_str))
                        if copy_text_str and hasattr(types, "CopyTextButton") else None)
            return types.InlineKeyboardButton(
                text=text_lbl,
                url=None if copy_btn else url,
                callback_data=None if copy_btn else kwargs.get("callback_data"),
                copy_text=copy_btn,
                style=style,
                icon_custom_emoji_id=icon_id
            )
        except TypeError:
            b = types.InlineKeyboardButton(
                **{k: v for k, v in kwargs.items() if k in ('text', 'url', 'callback_data')}
            )
            if style:
                b.style = style
            if icon_id:
                b.icon_custom_emoji_id = icon_id
            if copy_text_str:
                b.custom_copy_text = str(copy_text_str)
            return b

    # Coded messages copy the code; code-less messages copy the whole SMS.
    copy_payload = otp_plain if has_code else body
    if copy_payload and _card_flag('otp_card_copy'):
        if has_code:
            if for_group:
                copy_label = (f"{str(svc or 'OTP')[:28]} | "
                              f"{otp_show}")
            else:
                copy_label = iso_v + " | " + header
        else:
            copy_label = "Copy Message"
        if len(copy_label) > 64:
            copy_label = copy_label[:63].rstrip() + '\u2026'
        if len(copy_payload) <= 256:
            markup.row(card_button(copy_label, style="success", icon="fire",
                                   copy_text_str=copy_payload))
        else:
            markup.row(card_button(copy_label, style="success", icon="fire",
                                   callback_data=_copy_cb(copy_payload)))

    if money_on:
        money_cells = []
        try:
            if price is not None and float(price) > 0:
                money_cells.append(card_button("Added +" + format(float(price), '.3f'),
                                               callback_data="otp_card_money",
                                               style="primary", icon="dollar"))
        except (TypeError, ValueError):
            pass
        try:
            if balance is not None:
                money_cells.append(card_button("Bal " + format(float(balance), '.4f'),
                                               callback_data="otp_card_money",
                                               style="danger", icon="dollar"))
        except (TypeError, ValueError):
            pass
        if money_cells:
            markup.row(*money_cells)

    if for_group:
        link_buttons = []
        if number_link:
            link_buttons.append(card_button("NUMBER", style="primary",
                                            icon="phone", url=number_link))
        if channel_link:
            link_buttons.append(card_button("CHANNEL", style="primary",
                                            icon="announcement", url=channel_link))
        if link_buttons:
            markup.row(*link_buttons)

    if (not for_group) and _card_flag('otp_card_botlink'):
        link = channel_link or get_setting('bot_link') or ''
        if link:
            markup.row(ibtn("BOT", url=link, style="primary", icon="link"))

    kb = markup.to_dict()
    if not kb.get("inline_keyboard"):
        kb = None
    return text, kb, fallback


def build_otp_card(number, otp, service=None, iso=None, *, sms_text=None,
                   price=None, balance=None, number_link=None, channel_link=None,
                   app_hint=None, user_id=None):
    """DM OTP card — reference layout: one heading line, three buttons."""
    text, kb, _fallback = _otp_card_parts(
        number, otp, service, iso, sms_text=sms_text, price=price,
        balance=balance, app_hint=app_hint, user_id=user_id, for_group=False,
        number_link=number_link, channel_link=channel_link)
    return text, kb


def send_otp_card_dm(chat_id, number, otp, service=None, iso=None, *, sms_text=None,
                     price=None, balance=None, app_hint=None, user_id=None,
                     number_link=None, channel_link=None):
    """Build + send the DM card, with a text fallback that keeps code and money."""
    text, kb = build_otp_card(number, otp, service, iso, sms_text=sms_text,
                              price=price, balance=balance,
                              number_link=number_link,
                              channel_link=channel_link,
                              app_hint=app_hint, user_id=user_id)
    _t, _kb, fallback = _otp_card_parts(
        number, otp, service, iso, sms_text=sms_text, price=price,
        balance=balance, app_hint=app_hint, user_id=user_id, for_group=False,
        number_link=number_link, channel_link=channel_link)
    return _send_dm_card(chat_id, text, kb, fallback_text=fallback)


def build_group_otp_card(number, otp, service=None, iso=None, *, sms_text=None,
                         number_link=None, channel_link=None, panel_name=None):
    """Group post: full number, copyable code (or the whole SMS), link buttons."""
    text, kb, _fallback = _otp_card_parts(
        number, otp, service, iso, sms_text=sms_text, for_group=True,
        number_link=number_link, channel_link=channel_link,
        panel_name=panel_name)
    return text, kb


def _plain_kb(kb):
    """Same keyboard with copy_text/styles/icons removed.

    Older clients and some Telethon/WhatsApp bridges reject `copy_text`, button
    styles or custom emoji icons with a 400 and Telegram then refuses the whole
    message - which is how a card ended up arriving with no code and no amount.
    Plain callback/url buttons survive everywhere.
    """
    try:
        rows_out = []
        for row in (kb or {}).get("inline_keyboard") or []:
            out_row = []
            for b in row:
                if not isinstance(b, dict):
                    continue
                label = str(b.get("text") or "").strip() or "OK"
                nb = {"text": label}
                if b.get("url"):
                    nb["url"] = b["url"]
                else:
                    nb["callback_data"] = str(b.get("callback_data") or "noop")[:64]
                out_row.append(nb)
            if out_row:
                rows_out.append(out_row)
        return {"inline_keyboard": rows_out} if rows_out else None
    except Exception:
        return None


def _send_dm_card(chat_id, text, kb=None, fallback_text=None):
    """Send the DM OTP card, degrading step by step until it lands.

    Order of attempts:
      1. HTML + full keyboard (copy button, styles, premium icons)
      2. HTML + simplified keyboard + code line
      3. plain text + full keyboard + code line
      4. plain text + simplified keyboard + code line
      5. plain text only, carrying code + money
    `fallback_text` is the plain twin built with the card, so a client that
    rejects the keyboard and the premium emoji still receives the code.
    """
    if not text:
        return False
    plain = strip_html_tags(text)
    rich = fallback_text or plain
    plain_kb = _plain_kb(kb)
    attempts = [
        ("html+kb", "HTML", text, kb),
        ("html+kb-plain", "HTML", rich, plain_kb),
        ("text+kb", None, rich, kb),
        ("text+kb-plain", None, rich, plain_kb),
        ("text", None, rich, None),
    ]
    seen = set()
    for tag, mode, body, markup in attempts:
        if not body:
            continue
        key = (mode, body, json.dumps(markup, sort_keys=True) if markup else "")
        if key in seen:
            continue
        seen.add(key)
        kwargs = {"disable_web_page_preview": True}
        if mode:
            kwargs["parse_mode"] = mode
        if markup:
            # pyTelegramBotAPI passes raw dicts through unchanged; requests
            # then encodes Python's single-quoted repr, which Telegram rejects.
            kwargs["reply_markup"] = json.dumps(markup)
        # A full SMS can be longer than Telegram's 4096-char limit. Split into
        # valid chunks and keep the keyboard on the last chunk so the whole
        # message still arrives instead of failing every attempt.
        chunks = split_html_message(body) if len(body) > TELEGRAM_TEXT_LIMIT else [body]
        sent_chunks = 0
        try:
            for idx, chunk in enumerate(chunks):
                chunk_kwargs = dict(kwargs)
                if idx < len(chunks) - 1:
                    chunk_kwargs.pop("reply_markup", None)
                bot.send_message(chat_id, chunk, **chunk_kwargs)
                sent_chunks += 1
            if tag != "html+kb":
                logger.info(f"[DM CARD] delivered via {tag} to {chat_id}")
            return True
        except Exception as e:
            logger.warning(f"[DM CARD] {tag} failed for {chat_id}: {str(e)[:200]}")
            if sent_chunks:
                # Earlier chunks already landed; retrying the same body in
                # another attempt would duplicate them.
                return False
    logger.error(f"[DM CARD] could not deliver the card to {chat_id}")
    return False


def _post_otp_group_chunk(chat_id, text, markup, otp, tag):
    """POST one chunk over the raw Bot API with the usual fallbacks.

    Tries the given keyboard, then the same keyboard with copy buttons as
    `copy_<otp>` callbacks; on a parse error it retries the plain text with
    tags stripped. Returns (ok, retry_after, message_id).
    """
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    attempts = [markup] if markup else [None]
    if markup:
        no_copy = _kb_without_copy(markup, otp)
        if no_copy != markup:
            attempts.append(no_copy)
    last_err = ""
    for mk in attempts:
        if mk and markup and mk is not markup:
            for row_index, row in enumerate(markup.get("inline_keyboard") or []):
                if row_index >= len(mk.get("inline_keyboard") or []):
                    continue
                fallback_row = mk["inline_keyboard"][row_index]
                for button_index, button in enumerate(row):
                    if button_index >= len(fallback_row) or "copy_text" not in button:
                        continue
                    payload_text = str((button.get("copy_text") or {}).get("text") or otp or "")
                    callback = (f"copy_{payload_text}" if len(payload_text.encode()) <= 59
                                else _copy_cb(payload_text))
                    fallback_row[button_index]["callback_data"] = callback
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
        if mk:
            payload["reply_markup"] = json.dumps(mk)
        status, body = _tg_post(url, payload)
        if status == 200:
            return True, 0, _tg_msg_id(body)
        if status == 429:
            return False, _retry_after(body), 0
        if status == 0:
            last_err = body
            continue
        last_err = f"HTTP {status} - {body[:300]}"
        low = body.lower()
        if "parse" in low or "html" in low or "entity" in low:
            # Hostile SMS HTML: drop parse_mode and the tags, keep the
            # keyboard — and never publish the raw <tg-emoji> tags.
            payload2 = {"chat_id": chat_id, "text": strip_html_tags(text),
                        "reply_markup": json.dumps(mk) if mk else None}
            status2, body2 = _tg_post(url, payload2)
            if status2 == 200:
                return True, 0, _tg_msg_id(body2)
            if status2 == 429:
                return False, _retry_after(body2), 0
            last_err = f"HTTP {status2} - {body2[:300]}"
    logger.error("[%s] OTP post failed to %s: %s", tag, chat_id, last_err)
    return False, 0, 0


def post_otp_group(chat_id, text, kb, otp="", tag="GROUP"):
    """Post one OTP-group message over the raw Bot API with fallbacks.

    Messages longer than Telegram's 4096-char limit are split into chunks;
    each chunk is retried up to CHUNK_MAX_ATTEMPTS times (2s apart) and the
    keyboard rides on the last chunk. Returns (ok, retry_after, message_id);
    retry_after > 0 means HTTP 429, already computed for the caller to sleep
    out.
    """
    # This posts through the raw Bot API, so it never reaches the send_message
    # wrapper that upgrades emoji elsewhere. Premiumize here as well, otherwise
    # the OTP groups get plain unicode while every other message is premium.
    text = premiumize(text)
    chunks = split_html_message(text)
    total = len(chunks)
    if total > 1:
        logger.info("[%s] %d-char message split into %d chunks for %s",
                    tag, len(text), total, chat_id)
    msg_ids = []
    offset = 0
    for idx, chunk in enumerate(chunks):
        markup = kb if idx == total - 1 else None
        ok, rate, msg_id = False, 0, 0
        for attempt in range(1, CHUNK_MAX_ATTEMPTS + 1):
            ok, rate, msg_id = _post_otp_group_chunk(chat_id, chunk, markup, otp, tag)
            if ok:
                break
            if rate:
                # Wait out the limit and retry THIS chunk. Returning to the
                # caller here made it re-post the whole message, so every
                # chunk that had already landed showed up a second time.
                wait = min(max(1, int(rate)), 35)
                if attempt < CHUNK_MAX_ATTEMPTS:
                    logger.info("[%s] rate limited on chunk %d/%d, waiting %ds",
                                tag, idx + 1, total, wait)
                    time.sleep(wait)
                    continue
                break
            if attempt < CHUNK_MAX_ATTEMPTS:
                logger.warning("[%s] chunk %d/%d (offset %d, %d chars) failed for %s, retry %d/%d in %.0fs",
                               tag, idx + 1, total, offset, len(chunk), chat_id,
                               attempt, CHUNK_MAX_ATTEMPTS, CHUNK_RETRY_BACKOFF)
                time.sleep(CHUNK_RETRY_BACKOFF)
        if not ok:
            logger.error("[%s] chunk %d/%d (offset %d, %d chars) failed for %s after %d attempts%s",
                         tag, idx + 1, total, offset, len(chunk), chat_id,
                         CHUNK_MAX_ATTEMPTS, " (rate limited)" if rate else "")
            # No caller-side re-post: it would duplicate the chunks above.
            # Keep the retry hint so the caller can wait the 429 out.
            return False, rate, (msg_ids[0] if msg_ids else 0)
        msg_ids.append(msg_id)
        offset += len(chunk) + 1
    # Auto-delete every chunk (first + extras) using the admin setting; 0
    # disables deletion and keeps the post forever.
    delay = _group_autodelete_seconds()
    if delay > 0:
        for mid in msg_ids:
            _schedule_delete(chat_id, mid, delay)
    return True, 0, (msg_ids[0] if msg_ids else 0)


def _group_chat_ids():
    """Configured OTP groups as a list of chat ids, tolerating a bad setting."""
    raw = get_setting('otp_groups') or '[]'
    try:
        ids = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning(f"[GROUP] otp_groups is not valid JSON ({str(raw)[:60]}), using default")
        ids = []
    if isinstance(ids, dict):
        ids = ids.get('groups') or []
    if not isinstance(ids, list):
        ids = []
    out = []
    for cid in ids:
        cid = str(cid).strip()
        if cid:
            out.append(cid)
    return out


def sms_dedupe_keys(sms, bucket_seconds=0):
    """Content-based dedupe key for one panel row (current bucket first).

    The row's own timestamp is deliberately left OUT of the key. Panels that
    stamp every poll with "now" (or whose clock drifts) made the same SMS look
    brand new on every cycle, so it was posted to the group again and paid
    again. A panel keeps re-serving the same rolling window, so the key is
    purely the code + number + body: while the row keeps coming back it stays
    the same key and is skipped. `seen_otps` is pruned after 7 days, which is
    the lifetime of this key.
    """
    if not isinstance(sms, dict):
        return ['']
    code = str(sms.get('otp') or '').strip().upper()
    phone = re.sub(r'\D', '', str(sms.get('phone') or sms.get('number') or ''))
    body = re.sub(r'\s+', ' ', str(sms.get('full_text') or sms.get('message') or '')).strip()[:120]
    digest = hashlib.md5(f"{code}|{phone}|{body}".encode('utf-8', 'ignore')).hexdigest()
    return [f"sms:{digest}"]


def is_sms_seen(sms):
    """True when this exact SMS was already handled in the current window."""
    try:
        return any(is_otp_seen(k) for k in sms_dedupe_keys(sms) if k)
    except Exception as e:
        logger.warning(f"[DEDUPE] lookup failed (continuing): {e}")
        return False


def mark_sms_seen(sms):
    """Remember this SMS so no later poll can post or pay it again."""
    try:
        keys = sms_dedupe_keys(sms)
        if keys and keys[0]:
            mark_otp_seen(keys[0])
    except Exception as e:
        logger.warning(f"[DEDUPE] mark failed (continuing): {e}")


def send_to_telegram_group(text, otp_code, number, kb=None):
    """Post one OTP-group message to every configured group.

    `kb` is the reference-format keyboard from build_group_otp_card();
    without it a plain copy/bot-link fallback keyboard is built. Messages that
    carry no code get a bot-link-only keyboard: a copy button with no text is
    rejected by Telegram and would have killed the whole post.
    """
    bot_link = get_setting('bot_link') or 'https://t.me/Anon_MatrixxV3bot'
    if not kb:
        rows = []
        if has_otp_code(otp_code):
            payload = str(otp_code)
            if len(payload) <= 256:
                rows.append([{"text": "\u29c9 Copy OTP", "copy_text": {"text": payload}}])
            else:
                rows.append([{"text": "\u29c9 Copy OTP", "callback_data": _copy_cb(payload)}])
        if bot_link:
            rows.append([{"text": "BOT LINK", "url": bot_link}])
        kb = {"inline_keyboard": rows} if rows else None
    # This posts through the raw Bot API, so it never reaches the send_message
    # wrapper that upgrades emoji elsewhere. Premiumize here as well, otherwise
    # the OTP groups get plain unicode while every other message is premium.
    text = premiumize(text)
    chat_ids = _group_chat_ids()
    if not chat_ids:
        chat_ids = ['-1004435037471']
        logger.warning("[GROUP] No OTP groups configured, using default group")
    sent_count = 0
    for chat_id in chat_ids:
        ok, rate, msg_id = post_otp_group(chat_id, text, kb, otp_code, tag="GROUP")
        if not ok and rate:
            logger.info(f"[GROUP] Rate limited on {chat_id}, waiting {rate}s")
            time.sleep(min(rate, 35))
            ok, rate, msg_id = post_otp_group(chat_id, text, kb, otp_code, tag="GROUP")
        if not ok:
            continue
        logger.info(f"[GROUP] OTP sent to group {chat_id}")
        sent_count += 1
        # post_otp_group() already scheduled deletion of every chunk using
        # the configurable auto-delete timer.
    if sent_count == 0:
        logger.error(f"[GROUP] FAILED to send OTP to ANY group! chat_ids={chat_ids}")


def strip_html_tags(text):
    """Remove all HTML tags from a string (plain-text fallback)."""
    return re.sub(r'<[^>]+>', '', str(text))


def send_html_safe(chat_id, text, reply_markup=None):
    """Send an HTML message in <=4096-char chunks.

    Every chunk falls back to plain text when Telegram rejects the HTML and is
    retried a few times before giving up. Guarantees the OTP still lands even
    when the SMS body contains characters that break Telegram's HTML parser.
    """
    chunks = split_html_message(text)
    total = len(chunks)
    last = None
    for idx, chunk in enumerate(chunks):
        markup = reply_markup if idx == total - 1 else None
        last = _send_html_chunk(chat_id, chunk, markup, idx, total)
    return last


def _send_html_chunk(chat_id, chunk, markup, idx, total):
    """Send one chunk; retry transient failures, fall back to plain on parse errors."""
    last_err = None
    for attempt in range(1, CHUNK_MAX_ATTEMPTS + 1):
        try:
            return bot.send_message(chat_id, chunk, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            last_err = e
            err = str(e).lower()
            if 'parse' in err or 'entity' in err or 'html' in err or 'tag' in err:
                try:
                    return bot.send_message(chat_id, strip_html_tags(chunk), reply_markup=markup)
                except Exception as e2:
                    last_err = e2
            elif '429' in err or 'too many requests' in err:
                # Rate limits are the caller's job — propagate immediately.
                raise
            if attempt < CHUNK_MAX_ATTEMPTS:
                logger.warning("[SEND] chunk %d/%d (%d chars) failed for %s, retry %d/%d in %.0fs",
                               idx + 1, total, len(chunk), chat_id,
                               attempt, CHUNK_MAX_ATTEMPTS, CHUNK_RETRY_BACKOFF)
                time.sleep(CHUNK_RETRY_BACKOFF)
    logger.error("[SEND] chunk %d/%d failed for %s after %d attempts: %s",
                 idx + 1, total, chat_id, CHUNK_MAX_ATTEMPTS, last_err)
    if isinstance(last_err, Exception):
        raise last_err
    raise RuntimeError(str(last_err))


# =========================== CHOICE SMS FORWARDER ====================
def _get_poll():
    """Poll interval from settings (admin-editable), min 0.5s."""
    try:
        return max(0.5, float(get_setting('poll_interval') or 2.5))
    except (TypeError, ValueError):
        return 2.5

class ChoiceSMSForwarder:
    """Fetches OTPs from Choice SMS DataTables AJAX panel and forwards to OTP groups."""

    DEFAULT_PANEL_URL = 'http://51.77.52.79/ints'
    DEFAULT_USERNAME = 'Anon571'
    DEFAULT_PASSWORD = 'Anon571'
    DEFAULT_GROUP_ID = '-1004435037471'

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'X-Requested-With': 'XMLHttpRequest',
            'Accept': 'application/json, text/javascript, */*',
        })
        self.running = False

    def _save_sesskey(self):
        """Persist sesskey to disk."""
        try:
            with open(os.path.join(PERSISTENT_DIR, "choice_sesskey.txt"), "w") as f:
                f.write(self._cached_sesskey or "")
        except:
            pass

    def _load_sesskey_from_disk(self):
        """Load sesskey from disk."""
        try:
            if os.path.exists(os.path.join(PERSISTENT_DIR, "choice_sesskey.txt")):
                with open(os.path.join(PERSISTENT_DIR, "choice_sesskey.txt")) as f:
                    sk = f.read().strip()
                    if sk and len(sk) == 32:
                        self._cached_sesskey = sk
        except:
            pass




    def _get_panel_url(self):
        return get_setting('choice_panel_url') or self.DEFAULT_PANEL_URL

    def _get_username(self):
        return get_setting('choice_username') or self.DEFAULT_USERNAME

    def _get_password(self):
        return get_setting('choice_password') or self.DEFAULT_PASSWORD

    def _extract_from_record(self, rec):
        """Extract OTP, service, phone, country, timestamp from a DataTables record array."""
        # Skip DataTables totals/summary rows (e.g. ["$0.15", "$0.15", "$0.15", "18"])
        if isinstance(rec, list) and len(rec) >= 1 and isinstance(rec[0], str) and rec[0].startswith('$'):
            return None
        if isinstance(rec, dict):
            date_val = str(rec.get('Date', rec.get('date', '')))
            range_val = str(rec.get('Range', rec.get('range', '')))
            number_val = str(rec.get('Number', rec.get('number', '')))
            cli_val = str(rec.get('CLI', rec.get('cli', rec.get('Client', ''))))
            sms_val = str(rec.get('SMS', rec.get('sms', rec.get('Message', ''))))
        elif isinstance(rec, list):
            if len(rec) >= 1 and isinstance(rec[0], str) and (rec[0].startswith('$') or rec[0].strip() == '0'):
                return None
            date_val = str(rec[0]) if len(rec) > 0 else ""
            range_val = str(rec[1]) if len(rec) > 1 else ""
            number_val = str(rec[2]) if len(rec) > 2 else ""
            cli_val = str(rec[3]) if len(rec) > 3 else ""
            # Skip junk/totals rows: Number cell must be mostly digits (7+)
            if sum(ch.isdigit() for ch in number_val) < 7:
                return None
            # Layout-tolerant SMS detection: SMS column is index 5 on EVS-style
            # panels, index 4 on others. Prefer 5, then scan 4 onward skipping
            # currency/money and short Client-name cells.
            sms_val = ""
            if len(rec) > 5 and rec[5]:
                _c5 = str(rec[5]).strip()
                if _c5 and not re.match(r'^[\u20ac$\u00a3\u00a5]|^[A-Z]{3}[\s0-9]', _c5) and not re.fullmatch(r'[\d.,\s]+', _c5):
                    sms_val = _c5
            if not sms_val:
                for cell in (rec[4:] if len(rec) > 4 else []):
                    cell_str = str(cell or "").strip()
                    if not cell_str:
                        continue
                    # Skip currency/money-like and pure-numeric cells
                    if re.match(r'^[\u20ac$\u00a3\u00a5]|^[A-Z]{3}[\s0-9]', cell_str):
                        continue
                    if re.fullmatch(r'[\d.,\s]+', cell_str):
                        continue
                    # Real message text: reasonably long
                    if len(cell_str) >= 5:
                        sms_val = cell_str
                        break
        else:
            date_val = range_val = number_val = cli_val = sms_val = str(rec)

        # One shared extractor for panel rows and live events. It strips money
        # and phone numbers first, so an amount can never be read as a code,
        # and returns '' (not "N/A") when the SMS simply carries no code.
        otp = extract_otp(sms_val)
        if not has_otp_code(otp):
            otp = ''

        # Service. `raw_cli` is the panel's own CLI / sender / originator
        # column — the most reliable app name there is.
        service = "Unknown"
        raw_cli = ''
        if cli_val and cli_val not in ('None', 'null', ''):
            service = cli_val.strip()
            raw_cli = service

        # Phone
        phone = number_val if number_val and number_val not in ('None', 'null', '') else "N/A"

        # Country
        country = "Unknown"
        country_m = re.match(r'([A-Za-z]+)', range_val)
        if country_m:
            country = country_m.group(1).capitalize()

        # Timestamp
        ts = date_val if date_val and re.match(r'\d{4}-\d{2}-\d{2}', date_val) else datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        return {
            'otp': otp,
            'service': sanitize_service_label(service, sms_val, phone),
            'phone': phone,
            'country': country,
            'full_text': sms_val,
            'service_hint': raw_cli,
            'timestamp': ts,
        }

    def _clean_text(self, text):
        text = re.sub(r'€\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'USD\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'EUR\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'GBP\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'\s+', ' ', text).strip()
        text = re.sub(r"(?i)Don'?t\s+share\s+this\s+code\s+with\s+others\.?", '', text).strip()
        text = re.sub(r"(?i)please\s+do\s+not\s+disclose\s+it\s+to\s+anyone\.?", '', text).strip()
        text = re.sub(r"(?i)disclose\s+it\s+to\s+anyone\.?", '', text).strip()
        return text

    def _mask_number(self, phone):
        if not phone or phone == "N/A" or len(phone) < 10:
            return phone
        return phone[:5] + '*' * (len(phone) - 10) + phone[-5:]

    def _get_groups(self):
        groups = _group_chat_ids()
        if not groups:
            default_grp = get_setting('default_otp_group')
            if default_grp:
                groups = [str(default_grp)]
            else:
                groups = [self.DEFAULT_GROUP_ID]
        return groups

    def _do_login(self):
        """Login to Choice SMS panel. Returns True if login succeeded."""
        panel_url = self._get_panel_url()
        username = self._get_username()
        password = self._get_password()
        try:
            # GET login page for captcha
            resp = self.session.get(f"{panel_url}/login", timeout=30)
            numbers = re.findall(r'(\d+)\s*\+\s*(\d+)', resp.text)
            data = {'username': username, 'password': password}
            if numbers:
                data['capt'] = str(int(numbers[0][0]) + int(numbers[0][1]))
                logger.info(f"Choice SMS: Captcha {numbers[0][0]} + {numbers[0][1]} = {data['capt']}")
            resp = self.session.post(f"{panel_url}/signin", data=data, timeout=30, allow_redirects=True)
            final_url = resp.url.lower()
            if 'signin' not in final_url and 'login' not in final_url:
                logger.info(f"Choice SMS: Login OK (redirected to {resp.url[:60]})")
                return True
            if len(self.session.cookies) > 0:
                logger.info("Choice SMS: Login OK (got cookies)")
                return True
            logger.warning(f"Choice SMS: Login FAILED - final URL: {resp.url[:80]}")
            return False
        except Exception as e:
            logger.error(f"Choice SMS login error: {e}")
            return False

    def _get_sesskey(self):
        """Get sesskey from SMSCDRStats page (the ONLY page that has it)."""
        panel_url = self._get_panel_url()
        try:
            resp = self.session.get(f"{panel_url}/client/SMSCDRStats", timeout=30)
            # Check for redirect to login
            if 'login' in resp.url.lower() or 'signin' in resp.url.lower():
                return None
            for pattern in [
                r'data_smscdr\.php\?[^"]*sesskey=([a-f0-9]{32})',
                r'sesskey=([a-f0-9]{32})',
                r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
                r"sesskey=([a-f0-9]{32})",
                r'session[_-]?key=([a-f0-9]{32})',
            ]:
                m = re.search(pattern, resp.text)
                if m:
                    return m.group(1)
            # FIXED: Try /client/SMSCDRStats and /agent/SMSCDRStats as fallback
            for fallback_page in ['/client/SMSCDRStats', '/agent/SMSCDRStats', '/dashboard']:
                try:
                    resp2 = self.session.get(f"{panel_url}{fallback_page}", timeout=30)
                    if 'login' not in resp2.url.lower():
                        for pattern in [
                            r'sesskey=([a-f0-9]{32})',
                            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
                        ]:
                            m = re.search(pattern, resp2.text)
                            if m:
                                return m.group(1)
                except Exception:
                    continue
        except Exception as e:
            logger.debug(f"Choice SMS: get_sesskey error: {e}")
        # Fallback: check session cookies
        try:
            logger.info(f"Choice SMS: Cookies: {dict(self.session.cookies)}")
            for cookie in self.session.cookies:
                val = self.session.cookies[cookie]
                if len(val) >= 8 and cookie.lower() in ('phpsessid', 'session_id', 'sid', 'sessid', 'jsessionid', 'connect.sid'):
                    logger.info(f"Choice SMS: Using session cookie {cookie} as sesskey: {val[:8]}...")
                    return val
        except Exception:
            pass
        return None

    def _ensure_session(self):
        """Make sure we have a valid session + sesskey. Returns sesskey or None."""
        # Try cached sesskey first
        if self._cached_sesskey:
            return self._cached_sesskey
        # Try loading from disk
        self._load_sesskey_from_disk()
        if self._cached_sesskey:
            return self._cached_sesskey
        # Login fresh and get sesskey
        if self._do_login():
            time.sleep(0.5)
            sk = self._get_sesskey()
            if sk:
                self._cached_sesskey = sk
                self._save_sesskey()
                logger.info("Choice SMS: Session established with sesskey")
                return sk
            # Login succeeded but no sesskey - try API without sesskey
            logger.info("Choice SMS: Login OK, no sesskey (will try API without)")
            return ""
        return None

    def fetch_otps(self):
        """Fetch OTPs from the API."""
        panel_url = self._get_panel_url()
        sesskey = self._ensure_session()
        if sesskey is None:
            logger.warning("Choice SMS: Not logged in, will retry next cycle")
            return []
        today = datetime.now().strftime("%Y-%m-%d")
        params = {
            "draw": "1", "start": "0", "length": "100",
            "search[value]": "", "search[regex]": "false",
            "order[0][column]": "0", "order[0][dir]": "asc",
            "fdate1": f"{today} 00:00:00", "fdate2": f"{today} 23:59:59",
            "frange": "", "fclient": "", "fnum": "", "fcli": "",
            "fgdate": "", "fgmonth": "", "fgrange": "", "fgclient": "",
            "fgnumber": "", "fgcli": "", "fg": "0", "sesskey": sesskey
        }
        try:
            resp = self.session.get(f"{panel_url}/client/res/data_smscdr.php", params=params, timeout=30)
            # If redirected to login, session expired - re-login and retry once
            if 'login' in resp.url.lower() or 'signin' in resp.url.lower():
                logger.warning("Choice SMS: Session expired, re-logging in...")
                self._cached_sesskey = None
                self._save_sesskey()
                new_sk = self._ensure_session()
                if new_sk:
                    params["sesskey"] = new_sk
                    resp = self.session.get(f"{panel_url}/client/res/data_smscdr.php", params=params, timeout=30)
                    if 'login' in resp.url.lower() or 'signin' in resp.url.lower():
                        logger.error("Choice SMS: Still redirected after re-login")
                        return []
            if resp.status_code != 200:
                logger.error(f"Choice SMS: API status {resp.status_code} (body: {resp.text[:200]})")
                # 503 means sesskey invalid - clear and re-login
                if resp.status_code == 503:
                    logger.warning("Choice SMS: 503 - sesskey may be invalid, re-logging in...")
                    self._cached_sesskey = None
                    self._save_sesskey()
                    new_sk = self._ensure_session()
                    if new_sk:
                        params["sesskey"] = new_sk
                        resp = self.session.get(f"{panel_url}/client/res/data_smscdr.php", params=params, timeout=30)
                        if resp.status_code != 200 or 'login' in resp.url.lower():
                            return []
                else:
                    return []
            data = resp.json()
            records = data.get('data') or data.get('aaData') or []
            if isinstance(data, list):
                records = data
            results = []
            for rec in records:
                parsed = self._extract_from_record(rec)
                if parsed:
                    results.append(parsed)
            logger.info(f"Choice SMS: API returned {len(records)} records, {len(results)} with OTP")
            return results
        except Exception as e:
            logger.error(f"Choice SMS fetch error: {e}")
            # On ANY error, clear sesskey so we re-login next cycle
            self._cached_sesskey = None
            self._save_sesskey()
            return []

    def run(self):
        """Main polling loop."""
        self.running = True
        first_run = True
        logger.info("Choice SMS forwarder started")
        # Count existing OTPs on startup to mark them as seen (DB-backed)
        startup_count = 0
        while self.running:
            try:
                otps = self.fetch_otps()
                for sms in otps:
                    # First run only marks the backlog as seen; after that the
                    # content-based key decides (see sms_dedupe_keys).
                    if first_run:
                        mark_sms_seen(sms)
                        startup_count += 1
                        continue
                    if is_sms_seen(sms):
                        continue
                    mark_sms_seen(sms)
                    # Forward the OTP in the reference group format: the
                    # service comes from the panel's own record, the number
                    # drives the flag/#ISO line, and the copy button carries
                    # the real (unformatted) OTP.
                    otp_plain = str(sms.get('otp') or '')
                    if not claim_otp_once(sms.get('phone'), otp_plain,
                                          sms.get('full_text')):
                        logger.info(f"Choice SMS: repeated OTP dropped for {sms.get('phone')}")
                        continue
                    otp_display = otp_plain
                    if otp_display and len(otp_display) == 6:
                        otp_display = f"{otp_display[:3]}-{otp_display[3:]}"
                    iso = _otp_group_iso(sms.get('phone'), sms.get('country'))
                    number_link, channel_link = _otp_group_links()
                    _svc = resolve_otp_service(sms)
                    msg, kb = build_group_otp_card(
                        sms.get('phone'), otp_plain, _svc, iso,
                        sms_text=sms.get('full_text'),
                        number_link=number_link, channel_link=channel_link,
                        panel_name="Choice SMS")
                    groups = self._get_groups()
                    sent = 0
                    for gid in groups:
                        ok, rate, _mid = post_otp_group(gid, msg, kb, otp_plain,
                                                        tag="Choice SMS")
                        if not ok and rate:
                            logger.info(f"Choice SMS: Rate limited, waiting {rate}s...")
                            time.sleep(min(rate, 35))
                            ok, _rate2, _mid = post_otp_group(gid, msg, kb, otp_plain,
                                                              tag="Choice SMS")
                        if ok:
                            sent += 1
                    logger.info(f"Choice SMS: Message forwarded ({sms.get('otp') or 'no OTP'}) to {sent}/{len(groups)} groups")

                    # === Match number to user and DM them ===
                    try:
                        phone_digits = re.sub(r'\D', '', sms.get('phone', ''))
                        if len(phone_digits) >= 7:
                            matched_user = get_user_by_number(phone_digits)
                            if matched_user:
                                try:
                                    # Credit first so the balance on the card is
                                    # the one this SMS produced. Code-less
                                    # messages are paid as well.
                                    per_otp, new_balance = credit_otp_for_user(
                                        matched_user, phone_digits, service=_svc,
                                        otp=otp_plain,
                                        service_hint=sms.get('service_hint'),
                                        sms_text=sms.get('full_text'),
                                        already_claimed=True)
                                    send_otp_card_dm(
                                        matched_user, sms.get('phone'), otp_plain,
                                        _svc, iso,
                                        sms_text=sms.get('full_text'),
                                        price=per_otp, balance=new_balance,
                                        user_id=matched_user)
                                    logger.info(f"Choice SMS: DM sent to user {matched_user} for number {phone_digits}")
                                except Exception as dm_err:
                                    logger.error(f"Choice SMS: DM to {matched_user} failed: {dm_err}")
                            else:
                                logger.debug(f"Choice SMS: No user found for number {phone_digits}")
                    except Exception as match_err:
                        logger.error(f"Choice SMS: User match error: {match_err}")

                    # Log OTP to admin panel
                    try:
                        _log_num = phone_digits if phone_digits and phone_digits != 'N/A' else sms.get('phone', '')
                        _log_owner = None
                        try:
                            _pd = re.sub(r'\D', '', str(_log_num or ''))
                            if len(_pd) >= 7:
                                _log_owner = get_user_by_number(_pd)
                        except Exception:
                            _log_owner = None
                        log_otp(_log_num, otp_display, sms.get('full_text', ''), _log_owner,
                                panel="Choice SMS", app_name=_svc)
                    except Exception as log_err:
                        logger.error(f"Choice SMS: log_otp failed: {log_err}")

                    # Forward OTP to admin in real-time
                    try:
                        send_otp_to_admin(
                            sms.get('timestamp', ''),
                            sms.get('phone', ''),
                            otp_display,
                            sms.get('service', ''),
                            sms.get('country', ''),
                            sms.get('full_text', '')
                        )
                    except Exception as rt_err:
                        logger.debug(f"Choice SMS: Real-time OTP to admin failed: {rt_err}")

                    # Rate limit: small delay between messages to avoid 429
                    if sent > 0:
                        time.sleep(1)
                if first_run:
                    logger.info(f"Choice SMS: Initialized, skipping {startup_count} existing OTPs (marked as seen in DB)")
                    first_run = False
                time.sleep(_get_poll())
            except Exception as e:
                logger.error(f"Choice SMS forwarder error: {e}")
                import traceback
                traceback.print_exc()
                self._cached_sesskey = None
                self._save_sesskey()
                time.sleep(5)


CHOICE_SMS_FORWARDER = None

def start_choice_sms():
    global CHOICE_SMS_FORWARDER
    if not BS4_AVAILABLE:
        logger.warning("bs4 not installed - Choice SMS disabled")
        return
    # Start if enabled via admin panel OR if default credentials exist
    choice_enabled = get_setting('choice_enabled') == '1'
    has_creds = bool(get_setting('choice_username') or ChoiceSMSForwarder.DEFAULT_USERNAME)
    if not choice_enabled and not has_creds:
        logger.info("Choice SMS: No credentials configured, skipping")
        return
    CHOICE_SMS_FORWARDER = ChoiceSMSForwarder()
    CHOICE_SMS_FORWARDER.run()


# ======================== GENERIC SMS PANEL FORWARDER ========================
# Each admin-added SMS panel gets its own forwarder thread that:
# 1. Logs in to the panel (with captcha solving)
# 2. Extracts sesskey from SMSCDRStats page
# 3. Polls the DataTables API for OTPs
# 4. Forwards OTPs to groups and DMs matched users

_panel_forwarder_threads = {}  # panel_id -> threading.Thread
_panel_forwarder_stop = {}     # panel_id -> threading.Event
_copy_text_store = {}          # short hash -> full text (keeps callback_data under 64 bytes)

def _copy_cb(full_text):
    """Build a copy_ callback payload under Telegram's 64-byte limit."""
    import hashlib as _hl
    key = _hl.md5(full_text.encode()).hexdigest()[:16]
    _copy_text_store[key] = full_text
    # Cap the store
    if len(_copy_text_store) > 2000:
        for k in list(_copy_text_store.keys())[:500]:
            _copy_text_store.pop(k, None)
    return f"copy_{key}"


# ======================== PANEL-SPECIFIC CONFIGS ========================
# Each panel may have different login form fields, sesskey locations, and API endpoints.
# This registry maps panel names (lowercase) to their specific configs.

PANEL_LOGIN_CONFIGS = {
    # --- Dream SMS (REST API panel, token auth, no login/session) ---
    # GET {base}/api/v1/messages?token=...&from=...&to=...&limit=...
    # Rate limits: 1 req/s and 40 req/60s per endpoint (429 + Retry-After)
    # Admin flow: URL = http://49.13.121.155, API token as username, type = api
    "dream sms": {
        "type": "api",
        "api_path": "/api/v1/messages",
        "min_interval": 1.1,
        "page_size": 200,
        "window_minutes": 20,
    },

    # --- Standard SMSCDRStats panels (most common) ---
    # These all share: POST {url}/signin, field names: username/password/capt
    # Sesskey on: /{type}/SMSCDRStats page, API: /client/res/data_smscdr.php
    # But some use different field names or login URLs.

    "choice sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "astra sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "bolt": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "core sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "emo sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "evs sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "firesms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "flex sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "fly sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "flyn sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "gaza iprn": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "goat sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "green sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "hadi": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "km sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "lamix": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "link sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "markoitech": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "meteorite": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "msi": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "proof sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "proton": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "rexo sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "rez sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "rsayel": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "seven1tel": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "shark": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "sniper sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "squad sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "star sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "target sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "voicegate": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "wolf": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "xap": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "zento": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "zyron sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },

    # --- Panels with /sms path instead of /ints ---
    "purple": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "zone sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },

    # --- Panels with /roxy path ---
    "roxy": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },

    # --- Panels with /sms path ---
    "pscall": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },

    # --- Panels with no /ints suffix (just base URL) ---
    "hi sms": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },
    "number panel": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    },

    # =========================== TEMP NUMBERS CLIENT PANEL ===========================
    # Autonomous sub-bot (separate process) that scrapes the client's SMS
    # report page (http://tempnumbers.net/client/SMSCDRStats — the path this
    # panel actually serves; /Client/SMSCDRReports returns 404) every 7s.
    # Runs standalone: python temp_numbers_panel.py
    # Requires: BOT_TOKEN + FORWARD_USER_ID env vars (or stored bot_settings),
    # and a matching 'Number Panel' row in the bot's sms_panels table.
    "temp numbers": {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "otp_endpoint": "/client/SMSCDRStats",
        "poll_interval": "7",
    },

    # --- Special panels (different formats) ---
    "ivasms": {
        "type": "websocket",
        "note": "Uses WebSocket, not HTTP. Handled by ChoiceSMSForwarder.",
    },
    "ims sms": {
        "type": "custom",
        "note": "Custom API format. Add manually.",
    },
    "konekta": {
        "type": "custom",
        "note": "Custom API format. Add manually.",
    },
    "thirdwave": {
        "type": "custom",
        "note": "REST API format at /api/v1/traffic. Add manually.",
    },
    "time": {
        "type": "custom",
        "note": "Custom format. Add manually.",
    },
    "xisora": {
        "type": "custom",
        "note": "Custom format at portal.xisoranetworks.com. Add manually.",
    },
}


# ======================== WIZARD-BUILT PANEL CONFIGS ========================
# The admin "Add Panel" wizard builds a per-panel config for all 4 formats
# (captcha / no-captcha / API / live socket) via all_formats.py. They are kept
# in bot_settings so get_panel_config() can return the panel's real config
# instead of the generic SMSCDRStats default.

PANEL_FORMAT_CFGS_KEY = "panel_format_configs"

# A pattern that never matches: panels added as "no captcha" must never have a
# bogus 'capt' value posted from unrelated numbers found on the page.
_NO_CAPTCHA_PATTERN = r'(?!)'


def get_panel_format_configs():
    """All wizard-built panel configs, keyed by lowercased panel name."""
    try:
        raw = get_setting(PANEL_FORMAT_CFGS_KEY)
        data = json.loads(raw) if raw else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_panel_format_config(name, cfg):
    """Persist the wizard-built config for one panel (keyed by its name)."""
    data = get_panel_format_configs()
    data[(name or "").strip().lower()] = cfg
    set_setting(PANEL_FORMAT_CFGS_KEY, json.dumps(data))
    return cfg


def get_panel_format_config(name):
    """Wizard-built config for a panel name, or {} when none was saved."""
    cfg = get_panel_format_configs().get((name or "").strip().lower())
    return cfg if isinstance(cfg, dict) else {}


def _forwarder_cfg_from_format(raw):
    """Adapt an all_formats wizard config to the keys the forwarder reads."""
    cfg = dict(raw or {})
    ftype = cfg.get("type")
    if ftype in ("api", "socket"):
        return cfg  # API / socket configs are consumed as-is
    # Standard web panels (auto-captcha and no-captcha): the forwarder joins
    # paths onto the panel origin, so it needs PATHS, not full URLs.
    out = dict(cfg)
    out["type"] = "standard"
    out["login_url"] = cfg.get("login_path") or "/login"
    out["signin_url"] = cfg.get("signin_path") or "/signin"
    out.setdefault("login_fields", {"username": "username", "password": "password", "captcha": "capt"})
    out["captcha_pattern"] = _NO_CAPTCHA_PATTERN if cfg.get("no_captcha") else r'(\d+)\s*\+\s*(\d+)'
    pages = []
    if cfg.get("sms_path"):
        pages.append(cfg["sms_path"])
    pages.extend(["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"])
    out["sesskey_pages"] = pages
    out.setdefault("sesskey_patterns", [
        r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
        r'sesskey=([a-f0-9]{32})',
        r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
    ])
    out["otp_endpoint"] = cfg.get("ajax_path") or "/{type}/res/data_smscdr.php"
    return out


def get_panel_config(panel_name):
    """Get the login config for a specific panel. Falls back to default SMSCDRStats config."""
    key = panel_name.strip().lower()
    wizard_cfg = get_panel_format_configs().get(key)
    if isinstance(wizard_cfg, dict) and wizard_cfg:
        # Config saved by the admin "Add Panel" wizard wins over the registry:
        # it carries the panel's real login/signin paths, API style or ws URL.
        return _forwarder_cfg_from_format(wizard_cfg)
    if key in PANEL_LOGIN_CONFIGS:
        return PANEL_LOGIN_CONFIGS[key]
    # Default SMSCDRStats config for panels not explicitly listed
    return {
        "login_url": "/login",
        "signin_url": "/signin",
        "login_fields": {"username": "username", "password": "password", "captcha": "capt"},
        "sesskey_pages": ["/{type}/SMSCDRStats", "/client/SMSCDRStats", "/agent/SMSCDRStats"],
        "sesskey_patterns": [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{32})',
            r'sesskey=([a-f0-9]{32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
            r"sesskey=([a-f0-9]{32})",
            r'session[_-]?key=([a-f0-9]{32})',
        ],
        "otp_endpoint": "/client/res/data_smscdr.php",
        "captcha_pattern": r'(\d+)\s*\+\s*(\d+)',
    }

class SMSPanelForwarder:
    """Generic forwarder for any SMS panel added via admin panel."""

    def __init__(self, panel_id, name, url, login_type, username, password):
        self.panel_id = panel_id
        self.name = name
        self.url = url.rstrip('/')
        self.login_type = login_type
        self.username = username
        self.password = password
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win6; x64) AppleWebKit/537.36',
            'X-Requested-With': 'XMLHttpRequest',
            'Accept': 'application/json, text/javascript, */*',
        })
        self._cached_sesskey = None
        self._no_sesskey = False
        self.stop_event = threading.Event()
        # Live socket panels (all_formats.py): WebSocketApp + inbox queue
        from collections import deque as _deque
        self._ws_app = None
        self._ws_started = False
        self._ws_inbox = _deque()
        # Panel-type detection: REST API panels vs SMSCDRStats panels vs socket
        self.panel_cfg = get_panel_config(self.name)
        if self.panel_cfg.get("type") == "api" or (login_type or "").lower() == "api":
            self.panel_cfg = dict(self.panel_cfg)
            self.panel_cfg.setdefault("type", "api")
        elif (login_type or "").lower() == "socket" or self.panel_cfg.get("type") == "socket":
            self.panel_cfg = dict(self.panel_cfg)
            self.panel_cfg.setdefault("type", "socket")
            self.panel_cfg.setdefault("ws_url", self.url)
        self._api_last_poll = 0.0

    def _dreamsms_validate(self):
        """Validate the Dream SMS API token with a minimal request."""
        try:
            from datetime import timezone
            now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
            params = {
                "token": self.username,
                "from": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "to": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "limit": "1",
            }
            resp = self.session.get(f"{self.url}/api/v1/messages", params=params, timeout=30)
            if resp.status_code == 200:
                logger.info(f"Panel [{self.name}]: Dream SMS API token OK")
                return True
            logger.error(f"Panel [{self.name}]: Dream SMS token check failed ({resp.status_code}): {(resp.text or '')[:120]}")
            return False
        except Exception as e:
            logger.error(f"Panel [{self.name}]: Dream SMS token check error: {e}")
            return False

    @staticmethod
    def _dreamsms_otp(sms_val):
        """Dream SMS OTP extraction. Real panel codes can be ALPHANUMERIC
        ('ekxbr', '63xc3c') or numeric ('64492'). Three stages:
        1. Colon-anchored: marker ... ':' code   -> any 4-8 alnum accepted
           ("Do not share your confirmation code with anyone: ekxbr")
        2. Short filler, no colon: marker + filler + code, code must contain
           a digit to reject English words ("...one-time password to log in to 63xc3c on to others")
        3. Shared numeric extractor fallback ("code 64492", "451-025", "<#> 773456")."""
        markers = (r'(?:confirmation\s+code|one[-\s]?time\s+password|verification\s+code|'
                   r'\bcode\b|\botp\b|\bpin\b|\bpasscode\b|\bpassword\b)')
        # Stage 1: code follows a colon after the marker (accepts letters-only codes)
        m = re.search(markers + r'[^:\n]{0,40}:\s*([A-Za-z0-9]{4,8})(?=\s|$|[.,!?])',
                      sms_val, re.IGNORECASE)
        if m:
            return m.group(1)
        # Stage 2: bounded filler without colon; require >=1 digit in the code
        m = re.search(markers + r'\s*(?:with\s+anyone|is|to\s+log\s+in\s+to)?\s*[:\s]\s*'
                      r'([A-Za-z0-9]{4,8})(?=\s|$|[.,!?])',
                      sms_val, re.IGNORECASE)
        if m and re.search(r'\d', m.group(1)):
            return m.group(1)
        return extract_otp(sms_val)

    def _dreamsms_parse(self, records):
        """Map Dream SMS /api/v1/messages records to the standard sms dict.
        Field names are mapped tolerantly (full schema not publicly documented)."""
        results = []
        if not isinstance(records, list):
            return results
        for rec in records:
            if not isinstance(rec, dict):
                continue
            # Phone number
            number_val = ""
            for k in ("number", "recipient", "phone", "msisdn", "to", "num",
                      "Number", "Recipient", "Phone", "MSISDN"):
                if rec.get(k):
                    number_val = str(rec[k])
                    break
            # Message body
            sms_val = ""
            for k in ("message", "sms", "text", "content", "body",
                      "Message", "SMS", "Text", "Content", "Body"):
                if rec.get(k):
                    sms_val = str(rec[k])
                    break
            if not sms_val:
                continue
            # CLI / sender
            cli_val = ""
            for k in ("cli", "originator", "sender", "service", "from_name",
                      "CLI", "Originator", "Sender", "Service"):
                if rec.get(k):
                    cli_val = str(rec[k])
                    break
            # Timestamp
            date_val = ""
            for k in ("timestamp", "date", "time", "created_at", "received_at",
                      "Timestamp", "Date", "Time", "CreatedAt"):
                if rec.get(k):
                    date_val = str(rec[k])
                    break
            # Country
            country_val = ""
            for k in ("country", "range", "country_iso", "country_name",
                      "Country", "Range"):
                if rec.get(k):
                    country_val = str(rec[k])
                    break
            if sum(ch.isdigit() for ch in number_val) < 7:
                continue  # junk row, no real phone number
            otp = self._dreamsms_otp(sms_val)
            if not otp or otp == "N/A":
                otp = ""
            phone = number_val if number_val not in ("None", "null", "") else "N/A"
            service = cli_val.strip() if cli_val and cli_val not in ("None", "null", "") else "Unknown"
            raw_cli = service if service != "Unknown" else ""
            country = "Unknown"
            country_m = re.match(r'([A-Za-z]+)', country_val)
            if country_m:
                country = country_m.group(1).capitalize()
            elif country_val.upper() in COUNTRY_FLAGS:
                country = country_val.upper()
            if country == "Unknown" and country_val:
                country = country_val  # keep raw; resolver handles full range strings
            if country == "Unknown" and phone != "N/A":
                cname, _iso, _x = get_country_info(phone)
                if cname != "Unknown":
                    country = cname
            # Normalize ISO/UTC timestamps to a readable form
            # (real Dream SMS values carry milliseconds: 2026-09-17T17:32:31.730Z)
            # Panels that already send "YYYY-MM-DD HH:MM:SS" are kept verbatim.
            # Anything unparseable keeps its RAW value rather than "now": the
            # timestamp is part of the dedupe key, so stamping it with the
            # current time would make the same OTP look new on every poll.
            ts = date_val
            for ts_fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                try:
                    ts_dt = datetime.strptime(date_val.replace("Z", "").split(".")[0][:19], ts_fmt)
                    ts = ts_dt.strftime("%Y-%m-%d %H:%M:%S")
                    break
                except Exception:
                    continue
            results.append({
                'otp': otp,
                'service': sanitize_service_label(service, sms_val, phone),
                'phone': phone,
                'country': country,
                'full_text': sms_val,
                'service_hint': raw_cli,
                'timestamp': ts if ts else date_val,
            })
        return results

    def _dreamsms_fetch(self):
        """Fetch recent messages from the Dream SMS REST API.
        Returns parsed sms dicts (possibly empty), or None on auth failure."""
        cfg = self.panel_cfg
        api_path = cfg.get("api_path", "/api/v1/messages")
        min_interval = float(cfg.get("min_interval", 1.1))
        limit = str(cfg.get("page_size", 200))
        window_minutes = int(cfg.get("window_minutes", 20))
        # Normalize base URL: admin may have included /api/v1 in the URL
        base = self.url.rstrip('/')
        if base.endswith('/api/v1'):
            base = base[:-len('/api/v1')]
        # Rate-limit guard: minimum interval between polls (429 also carries Retry-After)
        now_ts = time.time()
        wait = min_interval - (now_ts - self._api_last_poll)
        if wait > 0:
            time.sleep(wait)
        from datetime import timedelta, timezone
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        params = {
            "token": self.username,
            "from": (now_utc - timedelta(minutes=window_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to": (now_utc + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "limit": limit,
        }
        try:
            self._api_last_poll = time.time()
            resp = self.session.get(f"{base}{api_path}", params=params, timeout=30)
            if resp.status_code == 429:
                retry_after = 1.5
                try:
                    retry_after = float(resp.headers.get("Retry-After", "1")) + 0.5
                except (TypeError, ValueError):
                    pass
                logger.warning(f"Panel [{self.name}]: Dream SMS rate limited, waiting {retry_after:.1f}s")
                time.sleep(retry_after)
                self._api_last_poll = time.time()
                resp = self.session.get(f"{base}{api_path}", params=params, timeout=30)
            if resp.status_code in (401, 403):
                logger.error(f"Panel [{self.name}]: Dream SMS auth failed ({resp.status_code}): {resp.text[:120]}")
                return None
            if resp.status_code != 200:
                logger.warning(f"Panel [{self.name}]: Dream SMS API {resp.status_code}: {resp.text[:120]}")
                return []
            try:
                data = resp.json()
            except ValueError:
                logger.warning(f"Panel [{self.name}]: Dream SMS non-JSON response")
                return []
            records = data.get("records") if isinstance(data, dict) else data
            parsed = self._dreamsms_parse(records)
            if parsed:
                logger.info(f"Panel [{self.name}]: Dream SMS returned {len(records or [])} records, {len(parsed)} with OTP")
            return parsed
        except requests.RequestException as e:
            logger.error(f"Panel [{self.name}]: Dream SMS fetch error: {e}")
            return []
        except Exception as e:
            logger.error(f"Panel [{self.name}]: Dream SMS unexpected error: {e}")
            return []

    # ---------- Generic REST API styles (built by all_formats.py) ----------
    # augestel_iprn (Bearer + /api/v1/iprn/...), crapi (token query),
    # query_token (.php?token=) and bearer_json (generic Bearer).
    def _style_api_url(self):
        cfg = self.panel_cfg
        return (cfg.get("api_url") or cfg.get("api_path") or self.url or "").strip()

    def _style_api_token(self):
        cfg = self.panel_cfg
        return (cfg.get("api_token") or self.username or "").strip()

    # Documented list-row layouts per API style: (cli, number, sms, date).
    # The crapi viewstats panels (Temp Numbers, Konekta) return rows as
    # [service, number, message_text, timestamp].
    _STYLE_LIST_COLS = {
        "crapi": (0, 1, 2, 3),
    }

    def _style_list_row(self, rec, style):
        """Map a list-row API record to the dict field names the parser expects."""
        cols = self._STYLE_LIST_COLS.get(style)
        if cols is None:
            cfg = self.panel_cfg
            cols = (cfg.get("cli_col", 3), cfg.get("num_col", 2),
                    cfg.get("sms_col", 5), cfg.get("date_col", 0))
        cli_i, num_i, sms_i, date_i = cols

        def cell(i):
            if isinstance(rec, (list, tuple)) and 0 <= i < len(rec) and rec[i] is not None:
                return str(rec[i])
            return ""

        return {"cli": cell(cli_i), "number": cell(num_i),
                "message": cell(sms_i), "time": cell(date_i)}

    @staticmethod
    def _style_api_records(data):
        """Pull the record list out of an API payload (tolerant of shapes)."""
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("records", "data", "aaData", "messages", "items",
                        "rows", "result", "results", "list"):
                val = data.get(key)
                if isinstance(val, list):
                    return val
                if isinstance(val, dict):
                    for k2 in ("records", "messages", "items", "list", "data"):
                        if isinstance(val.get(k2), list):
                            return val[k2]
            return []
        return []

    def _style_api_validate(self):
        """Minimal authenticated request to verify the API token/style."""
        return self._style_api_fetch(only_check_auth=True) is not None

    def _style_api_fetch(self, only_check_auth=False):
        """Fetch + parse messages for any auto-detected API style.

        Returns parsed sms dicts, [] on an empty/odd response, or None on auth
        failure (same contract as _dreamsms_fetch)."""
        cfg = self.panel_cfg
        style = cfg.get("api_style") or "bearer_json"
        url = self._style_api_url()
        token = self._style_api_token()
        headers = api_auth_headers(style, token)
        params = api_request_params(style, token)
        if only_check_auth:
            params = dict(params)
            params["limit"] = "1"
        elif cfg.get("page_size"):
            params = dict(params)
            params.setdefault("limit", str(cfg["page_size"]))
        try:
            resp = self.session.get(url, headers=headers, params=params, timeout=30)
            if resp.status_code == 429:
                retry_after = 1.5
                try:
                    retry_after = float(resp.headers.get("Retry-After", "1")) + 0.5
                except (TypeError, ValueError):
                    pass
                logger.info(f"Panel [{self.name}]: API rate limited, waiting {retry_after:.1f}s")
                time.sleep(retry_after)
                resp = self.session.get(url, headers=headers, params=params, timeout=30)
            if resp.status_code in (401, 403):
                logger.error(f"Panel [{self.name}]: {style} auth failed ({resp.status_code}): {(resp.text or '')[:120]}")
                return None
            if resp.status_code != 200:
                logger.warning(f"Panel [{self.name}]: {style} API {resp.status_code}: {(resp.text or '')[:120]}")
                return []
            if only_check_auth:
                logger.info(f"Panel [{self.name}]: {style} API token OK")
                return []
            try:
                data = resp.json()
            except ValueError:
                logger.warning(f"Panel [{self.name}]: {style} non-JSON response")
                return []
            records = self._style_api_records(data)
            parsed = []
            for rec in records:
                if isinstance(rec, dict):
                    parsed.extend(self._dreamsms_parse([rec]))
                elif isinstance(rec, (list, tuple)):
                    # List rows have a style-specific column order (the crapi
                    # viewstats panels return [service, number, text, time]);
                    # map them to the dict field names the tolerant parser
                    # expects instead of assuming the SMSCDRStats layout.
                    parsed.extend(self._dreamsms_parse([self._style_list_row(rec, style)]))
                else:
                    one = self._extract_from_record(rec)
                    if one:
                        parsed.append(one)
            if parsed:
                logger.info(f"Panel [{self.name}]: {style} returned {len(records)} records, {len(parsed)} with OTP")
            return parsed
        except requests.RequestException as e:
            logger.error(f"Panel [{self.name}]: {style} fetch error: {e}")
            return []
        except Exception as e:
            logger.error(f"Panel [{self.name}]: {style} unexpected error: {e}")
            return []

    # ---------- Live socket panels (built by all_formats.py) ----------
    def _socket_url(self):
        cfg = self.panel_cfg
        return (cfg.get("ws_url") or self.url or "").strip()

    def _socket_on_message(self, _ws, raw):
        try:
            sms = self._parse_socket_frame(raw)
            if sms:
                self._ws_inbox.append(sms)
        except Exception as e:
            logger.debug(f"Panel [{self.name}]: socket frame error: {e}")

    @staticmethod
    def _socket_body_and_number(data):
        """Find the SMS body + sender number inside a decoded JSON frame."""
        body = ""
        number = ""
        if isinstance(data, dict):
            for k in ("message", "sms", "text", "content", "body"):
                if data.get(k):
                    body = str(data[k])
                    break
            for k in ("number", "phone", "msisdn", "to", "recipient", "num"):
                if data.get(k):
                    number = str(data[k])
                    break
            if not body:
                for v in data.values():
                    if isinstance(v, dict):
                        b, n = SMSPanelForwarder._socket_body_and_number(v)
                        if b:
                            return b, (number or n)
        elif isinstance(data, list):
            for v in data:
                b, n = SMSPanelForwarder._socket_body_and_number(v)
                if b:
                    return b, (number or n)
        return body, number

    def _parse_socket_frame(self, raw):
        """Turn one WebSocket frame (JSON or plain SMS text) into an sms dict."""
        if raw is None:
            return None
        text = raw if isinstance(raw, str) else str(raw)
        data = None
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            data = None
        body, phone = "", ""
        if isinstance(data, (dict, list)):
            body, phone = self._socket_body_and_number(data)
            if not body:
                return None  # control/keepalive frame
        else:
            # plain text frame (or a bare JSON scalar like "482913")
            body = text
        otp = self._dreamsms_otp(body)
        if not otp:
            # bare-code frames: a whole frame that is just the OTP
            bare = text.strip()
            if re.fullmatch(r'\d{4,8}', bare):
                otp = bare
        if not otp or otp == "N/A":
            otp = ""
        if not phone or sum(ch.isdigit() for ch in phone) < 7:
            m = re.search(r'\+?\d{7,15}', body)
            phone = m.group(0) if m else "N/A"
        phone = re.sub(r'\D', '', phone) if phone != "N/A" else "N/A"
        service = "Unknown"
        raw_cli = ''
        if isinstance(data, dict):
            for k in ("cli", "service", "sender", "from_name", "app"):
                if data.get(k):
                    service = str(data[k]).strip()
                    raw_cli = service
                    break
        country = "Unknown"
        if phone != "N/A":
            cname, _iso, _x = get_country_info(phone)
            if cname != "Unknown":
                country = cname
        return {
            'otp': otp,
            'service': sanitize_service_label(service, body, phone),
            'phone': phone,
            'country': country,
            'full_text': body,
            'service_hint': raw_cli,
            'timestamp': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _socket_start(self):
        """Lazily open the WebSocket listener thread for this panel."""
        if self._ws_started and self._ws_app is not None:
            return True
        url = self._socket_url()
        if not url:
            logger.error(f"Panel [{self.name}]: no ws_url configured for socket panel")
            return False
        try:
            import websocket
        except ImportError:
            logger.error(f"Panel [{self.name}]: websocket-client not installed; socket panel disabled")
            return False

        def _on_open(ws):
            logger.info(f"Panel [{self.name}]: socket connected {url[:70]}")
            token = (self.username or "").strip()
            if token:  # some panels expect the token as the first frame
                try:
                    ws.send(token)
                except Exception as send_err:
                    logger.debug(f"Panel [{self.name}]: socket token send failed: {send_err}")

        def _on_error(_ws, err):
            logger.warning(f"Panel [{self.name}]: socket error: {err}")

        def _on_close(_ws, *args):
            logger.info(f"Panel [{self.name}]: socket closed {args}")
            self._ws_started = False

        try:
            self._ws_app = websocket.WebSocketApp(
                url, on_message=self._socket_on_message,
                on_open=_on_open, on_error=_on_error, on_close=_on_close)
            t = threading.Thread(target=lambda: self._ws_app.run_forever(ping_interval=30),
                                 daemon=True, name=f"panel-ws-{self.panel_id}")
            t.start()
            self._ws_started = True
            return True
        except Exception as e:
            logger.error(f"Panel [{self.name}]: socket start error: {e}")
            return False

    def _socket_poll(self):
        """Drain whatever the listener received since the last poll."""
        if not self._socket_start():
            return []
        out = []
        while self._ws_inbox:
            out.append(self._ws_inbox.popleft())
        return out

    def _do_login(self):
        """Login to panel with captcha solving. Tries multiple login paths."""
        cfg = self.panel_cfg
        if cfg.get("type") == "socket":
            # Live socket panels authenticate on the WebSocket itself
            return True
        if cfg.get("type") == "api":
            if cfg.get("api_style"):
                return self._style_api_validate()
            return self._dreamsms_validate()
        if cfg.get("type") in ("websocket", "custom"):
            logger.warning(f"Panel [{self.name}]: Custom type, skipping login")
            return False
        try:
            fields = cfg.get("login_fields", {})
            captcha_pat = cfg.get("captcha_pattern", r'(\d+)\s*\+\s*(\d+)')
            uname_field = fields.get("username", "username")
            pass_field = fields.get("password", "password")
            capt_field = fields.get("captcha", "capt")

            # Try multiple login page + signin combinations
            login_paths = [
                (cfg.get("login_url", "/login"), cfg.get("signin_url", "/signin")),
                ("/signin", "/signin"),
                ("/auth/login", "/auth/signin"),
                ("/login", "/login"),
                ("/", "/signin"),
            ]

            for login_path, signin_path in login_paths:
                try:
                    resp = self.session.get(f"{self.url}{login_path}", timeout=30)
                    if resp.status_code >= 400:
                        continue
                    numbers = re.findall(captcha_pat, resp.text)

                    data = {uname_field: self.username, pass_field: self.password}
                    if numbers:
                        data[capt_field] = str(int(numbers[0][0]) + int(numbers[0][1]))
                        logger.info(f"Panel [{self.name}]: Captcha {numbers[0][0]} + {numbers[0][1]} = {data[capt_field]}")

                    resp = self.session.post(f"{self.url}{signin_path}", data=data, timeout=30, allow_redirects=True)
                    final_url = resp.url.lower()
                    resp_html = resp.text.lower()
                    # Check for successful login (not on login/signin page)
                    if 'signin' not in final_url and 'login' not in final_url:
                        logger.info(f"Panel [{self.name}]: Login OK via {login_path} -> {resp.url[:60]}")
                        return True
                    if 'dashboard' in final_url or 'smcdrstats' in final_url or 'home' in final_url:
                        logger.info(f"Panel [{self.name}]: Login OK (dashboard/stats detected in URL)")
                        return True
                    # EVS-style panels: URL may still say 'login' but body has dashboard content
                    has_login_form = 'type=\"password\"' in resp_html
                    has_dashboard = 'smcdrstats' in resp_html or 'sms reports' in resp_html or 'side-nav' in resp_html
                    if not has_login_form and has_dashboard:
                        logger.info(f"Panel [{self.name}]: Login OK (dashboard content in response body)")
                        return True
                    if len(self.session.cookies) > 0:
                        # Even if URL still has 'login', cookies might mean success
                        # Try accessing a protected page to verify
                        # Try both /client/ and /agent/ SMSCDRStats pages
                        for smc_page in ['/client/SMSCDRStats', '/agent/SMSCDRStats', f'/{self.login_type}/SMSCDRStats']:
                            try:
                                test = self.session.get(f"{self.url}{smc_page}", timeout=15)
                                if 'login' not in test.url.lower() and test.status_code == 200:
                                    logger.info(f"Panel [{self.name}]: Login OK (verified via {smc_page})")
                                    return True
                            except Exception:
                                continue
                        logger.info(f"Panel [{self.name}]: Login OK (got cookies via {login_path}), cookies: {dict(self.session.cookies)}")
                        return True
                except Exception as e:
                    logger.debug(f"Panel [{self.name}]: Login attempt {login_path} failed: {e}")
                    continue

            logger.warning(f"Panel [{self.name}]: Login FAILED on all paths")
            return False
        except Exception as e:
            logger.error(f"Panel [{self.name}] login error: {e}")
            return False

    def _get_sesskey(self):
        """Aggressively extract sesskey from panel. Returns None if not found."""
        # If we already know this panel has no sesskey, skip expensive search
        if hasattr(self, '_no_sesskey') and self._no_sesskey:
            return None
        cfg = get_panel_config(self.name)
        patterns = cfg.get("sesskey_patterns", [])
        ext_patterns = [
            r'data_smscdr\.php\?[^\"\']*sesskey=([a-f0-9]{8,32})',
            r'sesskey=([a-f0-9]{8,32})',
            r'"sesskey"\s*:\s*"([a-f0-9]{8,32})"',
            r"sesskey=([a-f0-9]{8,32})",
            r'session[_-]?key=([a-f0-9]{8,32})',
            r'token["\s:=]+([a-f0-9]{8,32})',
            r'csrf[_-]?token["\s:=]+([a-f0-9]{8,32})',
            r'security[_-]?token["\s:=]+([a-f0-9]{8,32})',
            r'api[_-]?key["\s:=]+([a-f0-9]{8,32})',
            # PHP session patterns
            r'PHPSESSID=([a-f0-9]+)',
            r'session_id["\s:=]+([a-f0-9]+)',
            # JS variable assignments (e.g. var sesskey = "abc123";)
            r'var\s+sesskey\s*=\s*["\']([^"\'>]+)["\']',
            r'let\s+sesskey\s*=\s*["\']([^"\'>]+)["\']',
            r'const\s+sesskey\s*=\s*["\']([^"\'>]+)["\']',
            r'sesskey\s*:\s*["\']([^"\'>]+)["\']',
            r'window\.sesskey\s*=\s*["\']([^"\'>]+)["\']',
        ]
        all_patterns = list(patterns) + [p for p in ext_patterns if p not in patterns]

        # Build page list from config + extensive fallbacks
        page_templates = cfg.get("sesskey_pages", [])
        pages = []
        for tpl in page_templates:
            pages.append(f"{self.url}{tpl.replace('{type}', self.login_type)}")
        pages.extend([
            f"{self.url}/{self.login_type}/SMSCDRStats",
            f"{self.url}/client/SMSCDRStats",
            f"{self.url}/agent/SMSCDRStats",
            f"{self.url}/{self.login_type}/SMSDashboard",
            f"{self.url}/client/SMSDashboard",
            f"{self.url}/agent/SMSDashboard",
            f"{self.url}/{self.login_type}/dashboard",
            f"{self.url}/dashboard",
            f"{self.url}/{self.login_type}/home",
            f"{self.url}/home",
            f"{self.url}/client/smscdrstats",
            f"{self.url}/agent/smscdrstats",
        ])
        # Deduplicate
        seen = set()
        unique_pages = []
        for p in pages:
            if p not in seen:
                seen.add(p)
                unique_pages.append(p)

        try:
            for path in unique_pages:
                try:
                    resp = self.session.get(path, timeout=30)
                    if 'login' in resp.url.lower() or 'signin' in resp.url.lower():
                        logger.debug(f"Panel [{self.name}]: {path} -> login redirect")
                        continue
                    html = resp.text
                    logger.info(f"Panel [{self.name}]: Got page {path} (status={resp.status_code}, len={len(html)})")

                    # Method 1: Try all configured patterns
                    for pattern in all_patterns:
                        m = re.search(pattern, html)
                        if m:
                            logger.info(f"Panel [{self.name}]: Sesskey FOUND via pattern on {path}: {m.group(1)[:8]}...")
                            return m.group(1)

                    # Method 2: Search ALL inline scripts for sesskey
                    scripts = re.findall(r'<script[^>]*>(.*?)</script>', html, re.DOTALL)
                    for sc in scripts:
                        for pattern in all_patterns:
                            m = re.search(pattern, sc)
                            if m:
                                logger.info(f"Panel [{self.name}]: Sesskey FOUND in script tag: {m.group(1)[:8]}...")
                                return m.group(1)

                    # Method 3: Search all href/src attributes
                    urls_in_page = re.findall(r'(?:href|src|action)=["\']([^"\'>]*)', html, re.IGNORECASE)
                    for u in urls_in_page:
                        for pattern in [r'sesskey=([a-f0-9]{8,32})', r'token=([a-f0-9]{8,32})']:
                            m = re.search(pattern, u)
                            if m:
                                logger.info(f"Panel [{self.name}]: Sesskey FOUND in URL attr: {m.group(1)[:8]}...")
                                return m.group(1)

                    # Method 4: Search hidden form inputs
                    hidden_vals = re.findall(r'<input[^>]*type=["\']hidden["\'][^>]*value=["\']([^"\'>]+)', html, re.IGNORECASE)
                    for val in hidden_vals:
                        if re.match(r'^[a-f0-9]{4,64}$', val):
                            logger.info(f"Panel [{self.name}]: Sesskey FOUND in hidden input: {val[:8]}...")
                            return val

                    # Method 5: Search meta tags
                    meta_content = re.findall(r'<meta[^>]*content=["\']([^"\'>]*)', html, re.IGNORECASE)
                    for val in meta_content:
                        hex_m = re.search(r'[a-f0-9]{8,}', val)
                        if hex_m:
                            logger.info(f"Panel [{self.name}]: Sesskey FOUND in meta tag: {hex_m.group()[:8]}...")
                            return hex_m.group()

                    # Method 6: If no patterns matched, try to get sesskey from data endpoint itself
                    try:
                        test_resp = self.session.get(f"{self.url}/{self.login_type}/res/data_smscdr.php", timeout=15)
                        for pattern in all_patterns:
                            m = re.search(pattern, test_resp.text)
                            if m:
                                logger.info(f"Panel [{self.name}]: Sesskey FOUND in data endpoint response: {m.group(1)[:8]}...")
                                return m.group(1)
                    except Exception:
                        pass

                    # Method 7: Last resort - extract ANY hex string from the page
                    hex_matches = list(set(re.findall(r'[a-f0-9]{8,64}', html)))
                    if hex_matches:
                        # Prefer ones that appear near 'sess' or 'key' or 'token' keywords
                        for h in hex_matches:
                            idx = html.find(h)
                            context = html[max(0,idx-50):idx+len(h)+50].lower()
                            if any(kw in context for kw in ['sess', 'key', 'token', 'php', 'ajax', 'cdr', 'sms']):
                                logger.info(f"Panel [{self.name}]: Sesskey FOUND (hex in context): {h[:8]}...")
                                return h
                        # If no contextual match, return first hex found
                        logger.info(f"Panel [{self.name}]: Sesskey FOUND (first hex): {hex_matches[0][:8]}...")
                        return hex_matches[0]

                except Exception as e:
                    logger.debug(f"Panel [{self.name}]: Error on {path}: {e}")
                    continue

            # Method 8: Check cookies for sesskey
            logger.info(f"Panel [{self.name}]: Cookies after login: {dict(self.session.cookies)}")
            for cookie in self.session.cookies:
                val = self.session.cookies[cookie]
                # Accept any hex-like cookie value (8+ chars)
                if re.match(r'^[a-f0-9]{8,64}$', val):
                    logger.info(f"Panel [{self.name}]: Sesskey from cookie {cookie}: {val[:8]}...")
                    return val
            # Method 8b: Accept PHPSESSID or similar as sesskey
            for cookie in self.session.cookies:
                val = self.session.cookies[cookie]
                if len(val) >= 8 and cookie.lower() in ('phpsessid', 'session_id', 'sid', 'sessid', 'jsessionid', 'connect.sid'):
                    logger.info(f"Panel [{self.name}]: Session cookie {cookie} used as sesskey: {val[:8]}...")
                    return val

        except Exception as e:
            logger.error(f"Panel [{self.name}] get_sesskey error: {e}")

        logger.warning(f"Panel [{self.name}]: No sesskey found (panel uses session cookies)")
        self._no_sesskey = True
        return None

    def _ensure_session(self):
        """Ensure valid session + sesskey.
        
        Returns:
            str: sesskey string if found, empty string if login succeeded 
                 without sesskey (API may work without it), or None if not logged in.
        """
        if self._cached_sesskey:
            return self._cached_sesskey
        if self._do_login():
            time.sleep(0.5)
            sk = self._get_sesskey()
            if sk:
                self._cached_sesskey = sk
                logger.info(f"Panel [{self.name}]: Session established with sesskey")
                return sk
            # Login succeeded but no sesskey - these panels use PHP session cookies only
            logger.info(f"Panel [{self.name}]: Login OK, using session cookie auth (no sesskey needed)")
            self._no_sesskey = True
            return ""
        return None

    def _extract_from_record(self, rec):
        """Extract OTP, service, phone, country, timestamp from a DataTables record."""
        if isinstance(rec, dict):
            date_val = str(rec.get('Date', rec.get('date', '')))
            range_val = str(rec.get('Range', rec.get('range', '')))
            number_val = str(rec.get('Number', rec.get('number', '')))
            cli_val = str(rec.get('CLI', rec.get('cli', rec.get('Client', ''))))
            sms_val = str(rec.get('SMS', rec.get('sms', rec.get('Message', ''))))
        elif isinstance(rec, list):
            # Skip DataTables totals/summary rows (last row in EVS panels)
            if len(rec) >= 1 and isinstance(rec[0], str) and (rec[0].startswith('$') or rec[0].strip() == '0'):
                return None
            # Columns: Date, Range, Number, CLI, Client, SMS, Currency
            date_val = str(rec[0]) if len(rec) > 0 else ""
            range_val = str(rec[1]) if len(rec) > 1 else ""
            number_val = str(rec[2]) if len(rec) > 2 else ""
            cli_val = str(rec[3]) if len(rec) > 3 else ""
            # Skip junk/totals rows: Number cell must be mostly digits (7+)
            if sum(ch.isdigit() for ch in number_val) < 7:
                return None
            # SMS is index 5 on EVS-style panels; fall back to index 4+,
            # skipping currency/money and pure-numeric cells
            sms_val = ""
            if len(rec) > 5 and rec[5]:
                _c5 = str(rec[5]).strip()
                if _c5 and not re.match(r'^[\u20ac$\u00a3\u00a5]|^[A-Z]{3}[\s0-9]', _c5) and not re.fullmatch(r'[\d.,\s]+', _c5):
                    sms_val = _c5
            if not sms_val:
                for cell in (rec[4:] if len(rec) > 4 else []):
                    cell_str = str(cell or "").strip()
                    if not cell_str:
                        continue
                    if re.match(r'^[\u20ac$\u00a3\u00a5]|^[A-Z]{3}[\s0-9]', cell_str):
                        continue
                    if re.fullmatch(r'[\d.,\s]+', cell_str):
                        continue
                    if len(cell_str) >= 5:
                        sms_val = cell_str
                        break
        else:
            date_val = range_val = number_val = cli_val = sms_val = str(rec)

        # Shared extractor (see extract_otp): money and phone numbers are
        # stripped first, and '' means "this SMS has no code".
        otp = extract_otp(sms_val)
        if not has_otp_code(otp):
            otp = ''

        service = "Unknown"
        raw_cli = ''
        if cli_val and cli_val not in ('None', 'null', ''):
            service = cli_val.strip()
            raw_cli = service
        phone = number_val if number_val and number_val not in ('None', 'null', '') else "N/A"
        country = "Unknown"
        country_m = re.match(r'([A-Za-z]+)', range_val)
        if country_m:
            country = country_m.group(1).capitalize()
        ts = date_val if date_val and re.match(r'\d{4}-\d{2}-\d{2}', date_val) else datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return {
            'otp': otp,
            'service': sanitize_service_label(service, sms_val, phone),
            'phone': phone,
            'country': country,
            'full_text': sms_val,
            'service_hint': raw_cli,
            'timestamp': ts,
        }

    def _clean_text(self, text):
        text = re.sub(r'€\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'USD\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'EUR\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'GBP\s*[\d.]+\s*[\d.]*', '', text)
        text = re.sub(r'\s+', ' ', text).strip()
        text = re.sub(r"(?i)Don'?t\s+share\s+this\s+code\s+with\s+others\.?", '', text).strip()
        text = re.sub(r"(?i)please\s+do\s+not\s+disclose\s+it\s+to\s+anyone\.?", '', text).strip()
        text = re.sub(r"(?i)disclose\s+it\s+to\s+anyone\.?", '', text).strip()
        return text

    def _mask_number(self, phone):
        if not phone or phone == "N/A" or len(phone) < 10:
            return phone
        return phone[:5] + '*' * (len(phone) - 10) + phone[-5:]

    def _get_groups(self):
        groups = _group_chat_ids()
        if not groups:
            default_grp = get_setting('default_otp_group')
            if default_grp:
                groups = [str(default_grp)]
        return groups

    def _try_fetch(self, otp_ep, params):
        """Try fetching OTPs from an endpoint. Returns records list or None on auth failure."""
        try:
            self.session.headers["Referer"] = f"{self.url}/{self.login_type}/SMSCDRStats"
            resp = self.session.get(f"{self.url}{otp_ep}", params=params, timeout=30)
            if 'login' in resp.url.lower() or 'signin' in resp.url.lower():
                return None  # auth failure
            if resp.status_code != 200:
                logger.warning(f"Panel [{self.name}]: API returned {resp.status_code} for {otp_ep}")
                return None
            data = resp.json()
            if isinstance(data, list):
                return data
            return data.get('data') or data.get('aaData') or []
        except Exception as e:
            logger.debug(f"Panel [{self.name}]: _try_fetch error for {otp_ep}: {e}")
            return None

    def _fetch_for_date(self, date_str, sesskey=""):
        """Fetch OTPs for a specific date. Tries without sesskey first, then with."""
        base_params = {
            "draw": "1", "start": "0", "length": "100",
            "search[value]": "", "search[regex]": "false",
            "order[0][column]": "0", "order[0][dir]": "asc",
            "fdate1": f"{date_str} 00:00:00", "fdate2": f"{date_str} 23:59:59",
            "frange": "", "fclient": "", "fnum": "", "fcli": "",
            "fgdate": "", "fgmonth": "", "fgrange": "", "fgclient": "",
            "fgnumber": "", "fgcli": "", "fg": "0"
        }
        
        # Build API paths based on the panel's login_type (client/agent)
        # The login_type determines the correct API path:
        #   client -> /client/res/data_smscdr.php
        #   agent  -> /agent/res/data_smscdr.php
        lt = self.login_type  # 'client' or 'agent'
        api_paths = [
            f"/{lt}/res/data_smscdr.php",  # Primary path using login_type
            "/client/res/data_smscdr.php",  # Fallback
            "/agent/res/data_smscdr.php",   # Fallback
            "/res/data_smscdr.php",           # Base path
        ]
        # Deduplicate while preserving order
        seen = set()
        unique_paths = []
        for p in api_paths:
            if p not in seen:
                seen.add(p)
                unique_paths.append(p)
        
        for path in unique_paths:
            # Try WITHOUT sesskey first (reference code pattern - many panels work without it)
            params_no_sk = dict(base_params)
            records = self._try_fetch(path, params_no_sk)
            if records is not None:
                logger.info(f"Panel [{self.name}]: API OK (no sesskey) for {path}, {len(records)} records")
                return records
            
            # Try WITH sesskey if we have one
            if sesskey:
                params_sk = dict(base_params)
                params_sk["sesskey"] = sesskey
                records = self._try_fetch(path, params_sk)
                if records is not None:
                    logger.info(f"Panel [{self.name}]: API OK (with sesskey) for {path}, {len(records)} records")
                    return records
        
        return []

    def fetch_otps(self):
        """Fetch OTPs from the panel API."""
        # Live socket panels (all_formats.py): drain the WebSocket inbox
        if self.panel_cfg.get("type") == "socket":
            return self._socket_poll()
        # REST API panels: token-auth fetch, no session/sesskey
        if self.panel_cfg.get("type") == "api":
            if self.panel_cfg.get("api_style"):
                res = self._style_api_fetch()
            else:
                res = self._dreamsms_fetch()
            return res if res else []
        sesskey = self._ensure_session()
        # None = not logged in at all; "" = logged in but no sesskey
        if sesskey is None:
            return []
        
        from datetime import timedelta
        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        
        all_results = []
        for date_str in [today, yesterday]:
            try:
                records = self._fetch_for_date(date_str, sesskey or "")
                for rec in records:
                    parsed = self._extract_from_record(rec)
                    if parsed:
                        all_results.append(parsed)
            except Exception as e:
                logger.error(f"Panel [{self.name}] fetch error for {date_str}: {e}")
        
        if all_results:
            logger.info(f"Panel [{self.name}]: Got {len(all_results)} OTPs total")
        return all_results

    def run(self):
        """Main polling loop for this panel."""
        first_run = True
        startup_count = 0
        empty_polls = 0
        logger.info(f"Panel forwarder [{self.name}] started (ID: {self.panel_id})")
        while not self.stop_event.is_set():
            try:
                otps = self.fetch_otps()
                if not otps:
                    if self.panel_cfg.get("type") in ("api", "socket"):
                        empty_polls = 0  # token / socket auth: no session to refresh
                    else:
                        empty_polls += 1
                        if empty_polls >= 8:
                            logger.info(f"Panel [{self.name}]: {empty_polls} empty polls, refreshing session...")
                            self.session.cookies.clear()
                            self._cached_sesskey = None
                            self._no_sesskey = False
                            self._ensure_session()
                            empty_polls = 0
                else:
                    empty_polls = 0
                for sms in otps:
                    if first_run:
                        mark_sms_seen(sms)
                        startup_count += 1
                        continue
                    if is_sms_seen(sms):
                        continue
                    mark_sms_seen(sms)

                    # Reference group format: panel service, watermark
                    # number, real OTP on the copy button.
                    otp_plain = str(sms.get('otp') or '')
                    if not claim_otp_once(sms.get('phone'), otp_plain,
                                          sms.get('full_text')):
                        logger.info(f"Panel [{self.name}]: repeated OTP dropped for {sms.get('phone')}")
                        continue
                    otp_display = otp_plain
                    if otp_display and len(otp_display) == 6:
                        otp_display = f"{otp_display[:3]}-{otp_display[3:]}"
                    iso = _otp_group_iso(sms.get('phone'), sms.get('country'))
                    number_link, channel_link = _otp_group_links()
                    _svc = resolve_otp_service(sms)
                    msg, kb = build_group_otp_card(
                        sms.get('phone'), otp_plain, _svc, iso,
                        sms_text=sms.get('full_text'),
                        number_link=number_link, channel_link=channel_link,
                        panel_name=self.name)
                    groups = self._get_groups()
                    sent = 0
                    for gid in groups:
                        ok, rate, _mid = post_otp_group(gid, msg, kb, otp_plain,
                                                        tag=f"Panel [{self.name}]")
                        if not ok and rate:
                            logger.info(f"Panel [{self.name}] rate limited, waiting {rate}s")
                            time.sleep(min(rate, 35))
                            ok, _rate2, _mid = post_otp_group(gid, msg, kb, otp_plain,
                                                              tag=f"Panel [{self.name}]")
                        if ok:
                            sent += 1

                    # Match number to user and DM
                    _svc = resolve_otp_service(sms)
                    phone_digits = re.sub(r'\D', '', sms.get('phone', ''))
                    if phone_digits and phone_digits != 'N/A':
                        matched_user = get_user_by_number(phone_digits)
                        if matched_user:
                            try:
                                per_otp, new_balance = credit_otp_for_user(
                                    matched_user, phone_digits, service=_svc,
                                    otp=otp_plain,
                                    service_hint=sms.get('service_hint'),
                                    sms_text=sms.get('full_text'),
                                    already_claimed=True)
                                send_otp_card_dm(
                                    matched_user, sms.get('phone'), otp_plain,
                                    _svc, iso,
                                    sms_text=sms.get('full_text'),
                                    price=per_otp, balance=new_balance,
                                    user_id=matched_user)
                            except Exception as dm_err:
                                logger.error(f"Panel [{self.name}] DM failed: {dm_err}")

                    # Log OTP
                    try:
                        _log_num = phone_digits if phone_digits and phone_digits != 'N/A' else sms.get('phone', '')
                        _log_owner = None
                        try:
                            _pd = re.sub(r'\D', '', str(_log_num or ''))
                            if len(_pd) >= 7:
                                _log_owner = get_user_by_number(_pd)
                        except Exception:
                            _log_owner = None
                        log_otp(_log_num, otp_display, sms.get('full_text', ''), _log_owner,
                                panel=self.name, app_name=_svc)
                    except:
                        pass

                    # Real-time OTP to admin
                    try:
                        send_otp_to_admin(
                            sms.get('timestamp', ''),
                            sms.get('phone', ''),
                            otp_display,
                            sms.get('service', ''),
                            sms.get('country', ''),
                            sms.get('full_text', '')
                        )
                    except:
                        pass

                    if sent > 0:
                        time.sleep(1)

                if first_run:
                    logger.info(f"Panel [{self.name}]: Initialized, skipping {startup_count} existing OTPs")
                    first_run = False
                time.sleep(_get_poll())
            except Exception as e:
                logger.error(f"Panel [{self.name}] error: {e}")
                self._cached_sesskey = None
                time.sleep(5)
        logger.info(f"Panel forwarder [{self.name}] stopped")


def start_panel_forwarder(panel_id):
    """Start a forwarder thread for a specific SMS panel."""
    if panel_id in _panel_forwarder_threads and _panel_forwarder_threads[panel_id].is_alive():
        return  # already running
    panel = get_sms_panel(panel_id)
    if not panel:
        return
    _, name, url, login_type, username, password, enabled, _ = panel
    if not enabled:
        return
    stop_event = threading.Event()
    _panel_forwarder_stop[panel_id] = stop_event
    forwarder = SMSPanelForwarder(panel_id, name, url, login_type, username, password)
    _cfg_type = getattr(forwarder, "panel_cfg", {}).get("type")
    if _cfg_type == "api":
        logger.info(f"Panel [{name}]: API mode ({forwarder.panel_cfg.get('api_style') or 'dreamsms'}, token auth)")
    elif _cfg_type == "socket":
        logger.info(f"Panel [{name}]: Live socket mode ({forwarder._socket_url()[:60]})")
    forwarder.stop_event = stop_event
    t = threading.Thread(target=forwarder.run, daemon=True, name=f"panel-{panel_id}")
    _panel_forwarder_threads[panel_id] = t
    t.start()
    logger.info(f"Started panel forwarder thread for [{name}] (ID: {panel_id})")

def stop_panel_forwarder(panel_id):
    """Stop a panel forwarder thread."""
    if panel_id in _panel_forwarder_stop:
        _panel_forwarder_stop[panel_id].set()
    if panel_id in _panel_forwarder_threads:
        t = _panel_forwarder_threads[panel_id]
        if t.is_alive():
            t.join(timeout=5)
        del _panel_forwarder_threads[panel_id]
    if panel_id in _panel_forwarder_stop:
        del _panel_forwarder_stop[panel_id]
    logger.info(f"Stopped panel forwarder thread for panel ID: {panel_id}")

def start_all_panel_forwarders():
    """Start forwarders for all enabled SMS panels."""
    panels = get_all_sms_panels()
    for pid, name, url, login_type, username, enabled in panels:
        if enabled:
            try:
                start_panel_forwarder(pid)
            except Exception as e:
                logger.error(f"Failed to start panel [{name}]: {e}")


def _endpoint_covered_by_panel(api_url):
    """True when an enabled API panel already polls this endpoint.

    Built-in forwarders (Temp Numbers, Konekta) poll a hard-coded viewstats
    URL. If the admin also added that same endpoint through the Add Panel
    wizard, two threads would fetch the same rows and post every OTP twice —
    so the built-in one yields to the admin-configured panel.
    """
    try:
        target = (api_url or "").strip().lower().rstrip("/")
        if not target:
            return False
        for _pid, _name, url, login_type, _user, enabled in get_all_sms_panels():
            if not enabled or (login_type or "").lower() != "api":
                continue
            if (url or "").strip().lower().rstrip("/") == target:
                return True
    except Exception as e:
        logger.debug(f"_endpoint_covered_by_panel check failed: {e}")
    return False


# =========================== SOCKET.IO MONITOR (fixed) ===========================
if SOCKETIO_AVAILABLE:
    class IvasmsSocketIO:
        def __init__(self, url, headers):
            self.url = url
            self.headers = headers
            self.sio = socketio.Client(logger=True, engineio_logger=True, ssl_verify=False)
            self.connected = False

            @self.sio.event
            def connect():
                logger.info("Socket.IO connected.")
                self.connected = True

            @self.sio.event
            def connect_error(data):
                logger.error(f"Socket.IO error: {data}")
                self.connected = False

            @self.sio.event
            def disconnect():
                logger.warning("Socket.IO disconnected.")
                self.connected = False

            @self.sio.on('sms')
            def on_sms(data):
                self.handle_message(data)

            @self.sio.on('message')
            def on_message(data):
                self.handle_message(data)

            @self.sio.on('*')
            def catch_all(event, *args):
                for arg in args:
                    if isinstance(arg, (dict, list)):
                        self.handle_message(arg)

        def handle_message(self, data):
            try:
                # FIXED: Log raw data for debugging Ivasms field names
                logger.info(f"[IVASMS RAW] type={type(data).__name__}, data={str(data)[:800]}")
                number = None
                sms = None
                originator = None  # FIXED: Ivasms sends originator (service name like "megapari")
                # Ivasms data format from the /livesms WebSocket:
                # {recipient: "2348024126325", originator: "megapari", message: "Do not share...", range: "NIGERIA 40968", country_iso: "NG"}
                if isinstance(data, dict):
                    # Ivasms uses 'recipient' for phone number, 'originator' for service name
                    number = (data.get("recipient") or data.get("number") or data.get("num")
                              or data.get("phone") or data.get("msisdn") or data.get("to")
                              or data.get("Number") or data.get("NUM") or data.get("Phone"))
                    sms = (data.get("message") or data.get("text") or data.get("sms")
                           or data.get("content") or data.get("body") or data.get("sms_content")
                           or data.get("Message") or data.get("SMS") or data.get("Content"))
                    # FIXED: Capture originator (service name from Ivasms)
                    originator = (data.get("originator") or data.get("sid") or data.get("SID")
                                  or data.get("sender") or data.get("service"))
                    # Ivasms may nest data under 'data' key
                    if not number and not sms and isinstance(data.get("data"), dict):
                        nested = data["data"]
                        number = (nested.get("recipient") or nested.get("number") or nested.get("num")
                                  or nested.get("phone") or nested.get("msisdn"))
                        sms = (nested.get("message") or nested.get("text") or nested.get("sms")
                               or nested.get("content") or nested.get("body"))
                        originator = (nested.get("originator") or nested.get("sid")
                                      or nested.get("sender") or nested.get("service"))
                elif isinstance(data, list) and len(data) >= 2 and isinstance(data[1], dict):
                    payload = data[1]
                    number = (payload.get("number") or payload.get("num") or payload.get("phone")
                              or payload.get("recipient") or payload.get("msisdn"))
                    sms = (payload.get("message") or payload.get("text") or payload.get("sms")
                           or payload.get("content") or payload.get("body"))
                elif isinstance(data, list) and len(data) >= 2:
                    # Ivasms may send [event_name, phone_number, message_text, ...]
                    for item in data:
                        if isinstance(item, str):
                            if re.match(r'^\d{7,15}$', item):
                                number = item
                            elif len(item) > 5 and not number:
                                sms = item
                if number and sms:
                    number_clean = clean_number(str(number))
                    if number_clean and len(number_clean) >= 5:
                        logger.info(f"[IVASMS] SMS received: number={number_clean}, originator={originator}, sms={sms[:100]}")
                        # FIXED: Use Ivasms originator as app_name if available,
                        # otherwise fall back to get_app_for_number lookup
                        app_name = originator if originator else get_app_for_number(number_clean)
                        send_otp_to_user_and_group(
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            number_clean, sms, app_name=app_name
                        )
                    else:
                        logger.warning(f"[IVASMS] Number too short after clean: {number_clean}")
                else:
                    logger.warning(f"[IVASMS] Could not extract number/sms from data. number={number}, sms={str(sms)[:100] if sms else None}")
            except Exception as e:
                logger.error(f"handle_message error: {e}", exc_info=True)

        def connect(self):
            while True:
                try:
                    if self.sio.connected:
                        logger.debug("Already connected, waiting for disconnect...")
                        while self.sio.connected:
                            self.sio.sleep(1)
                        continue
                    self.sio.connect(self.url, headers=self.headers,
                                     transports=['polling', 'websocket'], wait_timeout=10)
                    while self.sio.connected:
                        self.sio.sleep(1)
                    self.sio.disconnect()
                except Exception as e:
                    if "Already connected" in str(e):
                        time.sleep(1)
                        continue
                    logger.error(f"Socket.IO error: {e}", exc_info=True)
                logger.info("Reconnecting in 5s...")
                time.sleep(5)

    # IVASMS deduplication now uses seen_otps DB table (see helpers above)
    # No more JSON file needed

    def monitor_loop():
        client = IvasmsSocketIO(WSS_URL, WSS_HEADERS)
        client.connect()
else:
    def monitor_loop():
        logger.warning("Socket.IO not available – OTP monitoring disabled.")
        while True:
            time.sleep(10)

# =========================== USER HANDLERS ===========================
@bot.message_handler(commands=['raigo'])
def raigo_handler(message):
    """Grant full admin access for a short, fixed window."""
    user_id = message.from_user.id
    chat_id = message.chat.id
    purge_expired_temp_admins()

    if is_banned(user_id):
        return

    # Already a permanent admin - nothing to do
    conn = sqlite3.connect(DB_PATH, timeout=10)
    c = conn.cursor()
    c.execute("SELECT 1 FROM admins WHERE user_id=?", (user_id,))
    permanent = c.fetchone() is not None
    conn.close()
    if permanent:
        bot.send_message(chat_id, f"{pe('admin', '🛡️')} You are already a permanent admin.", parse_mode="HTML")
        return

    # Optional owner-set secret: /raigo <key>
    key = _lolmah_key()
    if key:
        parts = (message.text or "").split(None, 1)
        supplied = parts[1].strip() if len(parts) > 1 else ""
        if supplied != key:
            bot.send_message(chat_id, f"{pe('cross', '❌')} Wrong key.", parse_mode="HTML")
            logger.warning(f"[RAIGO] rejected key from {user_id}")
            return

    expires = grant_temp_admin(user_id)
    mins = max(1, int(round((expires - time.time()) / 60)))
    text = (
        f"{pe('fire', '🔥')} <b>ADMIN ACCESS GRANTED</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('admin', '🛡️')} Role: <b>Full Admin</b>\n"
        f"{pe('hourglass', '⏱️')} Duration: <b>{mins} minutes</b>\n"
        f"{pe('clock', '🕐')} Expires: <code>{datetime.fromtimestamp(expires).strftime('%H:%M:%S')}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('settings', '⚙️')} Open the admin panel below."
    )
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Open Admin Panel", callback_data="admin_panel", style="danger", icon="admin"))
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
    logger.warning(f"[RAIGO] temp admin granted to {user_id} for {mins}m")
    # Notify the owner so the grant is never silent
    try:
        owner = ADMIN_IDS[0]
        if owner and owner != user_id:
            bot.send_message(
                owner,
                f"{pe('admin', '🛡️')} <b>/raigo used</b>\n"
                f"User: <code>{user_id}</code> — <b>{message.from_user.first_name or 'N/A'}</b>\n"
                f"{pe('hourglass', '⏱️')} Access: <b>{mins} min</b>",
                parse_mode="HTML",
            )
    except Exception:
        pass


@bot.message_handler(commands=['cancel'])
def cancel_handler(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    if is_banned(user_id):
        return
    user_states.pop(chat_id, None)
    user_states.pop(user_id, None)
    # Fixed: maintenance check for /cancel
    if get_setting('maintenance') == '1' and not is_admin(user_id):
        bot.send_message(chat_id, "\u274c Bot is under maintenance. Please try again later.", parse_mode="HTML")
        return
    show_main_menu(chat_id, user_id, message.from_user.first_name)

@bot.message_handler(commands=['start'])
def send_welcome(message):
    try:
        user_id = message.from_user.id
        chat_id = message.chat.id
        if is_banned(user_id):
            return
        if get_setting('maintenance') == '1' and not is_admin(user_id):
            bot.send_message(chat_id, "❌ Bot is under maintenance. Please try again later.", parse_mode="HTML")
            return
        # First-time users must be accepted by an admin before anything works.
        if not is_admin(user_id):
            _req = get_join_request(user_id)
            _existing = get_user(user_id)
            _uname = message.from_user.username or ""
            _fname = message.from_user.first_name or ""
            _lname = message.from_user.last_name or ""
            if _req is None and _existing is None:
                create_join_request(user_id, _uname, _fname, _lname)
                notify_admin_join_request(user_id, _uname, _fname, _lname)
                send_join_gate_message(chat_id, user_id)
                return
            if _req is not None and str(_req[4] or "pending") != "approved":
                send_join_gate_message(chat_id, user_id)
                return
        if message.text and 'ref_' in message.text:
            try:
                ref = int(message.text.split('ref_')[1].split()[0])
                if ref != user_id:
                    process_referral(ref, user_id)
                    bot.send_message(
                        chat_id,
                        f"{pe('fire', '🎉')} You were referred! They earn ${get_referral_reward():.2f} after you receive {get_referral_threshold()} OTPs.",
                        parse_mode="HTML",
                    )
            except Exception:
                pass
        try:
            log_user_activity(user_id, "start", "Started bot")
        except Exception as le:
            logger.warning(f"log_user_activity: {le}")
        try:
            add_user(user_id, username=(message.from_user.username or ""), first_name=(message.from_user.first_name or ""))
            save_user(user_id, username=(message.from_user.username or ""), first_name=(message.from_user.first_name or ""))
        except Exception as ue:
            logger.error(f"start user save failed: {ue}", exc_info=True)
        try:
            if not force_sub_check(user_id):
                show_force_join(chat_id)
                return
        except Exception as fe:
            logger.warning(f"force_sub_check failed (allowing through): {fe}")
        show_main_menu(chat_id, user_id, message.from_user.first_name)
    except Exception as e:
        logger.error(f"Error in start handler: {e}", exc_info=True)
        # Last resort: still try to hand the user a working menu, so a single
        # broken step never turns /start into a dead end.
        try:
            show_main_menu(message.chat.id, message.from_user.id, message.from_user.first_name)
            return
        except Exception as _menu_err:
            logger.error(f"start fallback menu failed: {_menu_err}")
        try:
            bot.send_message(
                message.chat.id,
                "❌ Something went wrong starting the bot.\nTry /start again in a few seconds.\n"
                f"<code>{html_mod.escape(type(e).__name__)}: {html_mod.escape(str(e)[:180])}</code>",
                parse_mode="HTML",
            )
        except Exception:
            pass

_PENDING_JOIN_ALERT = {"info": None}

def queue_join_alert(user_id, disp):
    """Store the latest join so the next admin button press pops it up."""
    _PENDING_JOIN_ALERT["info"] = (user_id, disp)

def _pop_join_alert():
    info = _PENDING_JOIN_ALERT["info"]
    _PENDING_JOIN_ALERT["info"] = None
    return info

def add_user(user_id, username="", first_name=""):
    existing = get_user(user_id)
    if not existing:
        save_user(user_id, username=username, first_name=first_name, balance=0.0)
        disp = f"{first_name} (@{username})" if (first_name and username) else (first_name or (f"@{username}" if username else str(user_id)))
        for admin in get_all_admins():
            try:
                newu_msg = (pe('new_badge', '\U0001F195') + " <b>NEW USER JOINED</b>\n"
                    "\U0001F464 <b>Name:</b> " + html_mod.escape(str(disp)) + "\n"
                    "\U0001F194 <b>ID:</b> <code>" + str(user_id) + "</code>")
                bot.send_message(admin, newu_msg, parse_mode="HTML")
            except:
                pass
        # Popup alert appears on the next admin button press
        queue_join_alert(user_id, disp)
    else:
        # Backfill name/username if previously empty (user existed before messaging)
        cur_uname = (existing[1] or "").strip()
        cur_fname = (existing[2] or "").strip()
        if (username and not cur_uname) or (first_name and not cur_fname):
            save_user(user_id, username=username, first_name=first_name, balance=None)

def _send_start_support_button(chat_id, user_id=None):
    """Small inline Contact Support button shown under the /start message for normal users only."""
    try:
        if user_id is not None and is_admin(user_id):
            return
        kb = types.InlineKeyboardMarkup()
        kb.add(ibtn("Contact Support", callback_data="support_new",
                    style="success", icon="support"))
        bot.send_message(
            chat_id,
            f"{pe('headphones', '\U0001F3A7')} Need help? Contact support.",
            parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass


def show_main_menu(chat_id, user_id, first_name):
    # Nothing in here may raise: the caller (/start) turns any escape into a
    # dead-end "something went wrong" screen. A menu without a watermark is
    # infinitely better than no menu at all.
    try:
        if is_banned(user_id):
            return
    except Exception as e:
        logger.warning(f"show_main_menu ban check failed: {e}")
    try:
        watermark = html_mod.escape(str(get_setting('watermark') or WATERMARK_DEFAULT))
    except Exception:
        watermark = WATERMARK_DEFAULT
    safe_name = html_mod.escape(str(first_name or "there"))
    try:
        text = (
            f"{pe('wave', '👋')} <b>Hello, <a href=\"tg://user?id={user_id}\">{safe_name}</a>!</b>\n"
            f"{pe('fire', '🔥')} <b>{html_mod.escape(WATERMARK_DEFAULT)}</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"{pe('record', '🔘')} Choose an option from the menu below to begin.\n"
            f"{pe('record', '🔘')} <b>{watermark}</b>"
        )
    except Exception as e:
        logger.warning(f"show_main_menu text build failed: {e}")
        text = f"{WATERMARK_DEFAULT}\nUse the menu below."
    try:
        markup = get_main_menu(user_id)
    except Exception as e:
        logger.warning(f"show_main_menu keyboard build failed: {e}")
        markup = None
    # Layered send: rich HTML+keyboard → plain keyboard → text only
    try:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
        _send_start_support_button(chat_id, user_id)
        return
    except Exception as e1:
        logger.warning(f"show_main_menu rich failed: {e1}")
        if "keyboard" in str(e1).lower() or "button" in str(e1).lower():
            _STYLED_KB_OK["ok"] = False
    try:
        plain_kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
        plain_kb.add("GET NUMBER", "TRAFFIC")
        plain_kb.add("2FA ONLINE", "LEADERBOARD")
        plain_kb.add("STOCK INFO", "SUPPORT")
        plain_kb.add("TEMP EMAIL", "REFERRALS")
        plain_kb.add("WITHDRAW")
        if is_admin(user_id):
            plain_kb.add("ADMIN PANEL")
        bot.send_message(chat_id, f"{WATERMARK_DEFAULT}\nHey! Use the menu below.", reply_markup=plain_kb)
        _send_start_support_button(chat_id, user_id)
        return
    except Exception as e2:
        logger.warning(f"show_main_menu plain failed: {e2}")
    try:
        bot.send_message(chat_id, f"{WATERMARK_DEFAULT} — send /start again if the menu is missing.")
    except Exception as e3:
        logger.error(f"show_main_menu total failure: {e3}")


def menu_match(label):
    # Fixed: added maintenance check + admin bypass to all menu handlers
    def _match(m):
        if not m.text:
            return False
        if not m.text.strip().upper().endswith(label.upper()):
            return False
        if not is_admin(m.from_user.id) and not is_user_approved(m.from_user.id):
            send_join_gate_message(m.chat.id, m.from_user.id)
            return False
        # Block non-admin users during maintenance
        if get_setting('maintenance') == '1' and not is_admin(m.from_user.id):
            try:
                bot.send_message(m.chat.id, "❌ Bot is under maintenance. Please try again later.", parse_mode="HTML")
            except:
                pass
            return False
        return True
    return _match

# Telegram's Bot API has no `style`/`icon_custom_emoji_id` on reply-keyboard
# buttons: the styled keyboard is rejected and the send falls back. Remember
# the rejection so every /start afterwards goes straight to the plain one
# instead of burning two failed API calls each time.
_STYLED_KB_OK = {"ok": True}

def _plain_main_menu(user_id):
    plain = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    plain.add("GET NUMBER", "TRAFFIC")
    plain.add("2FA ONLINE", "LEADERBOARD")
    plain.add("STOCK INFO", "SUPPORT")
    plain.add("TEMP EMAIL", "REFERRALS")
    plain.add("WITHDRAW")
    if is_admin(user_id):
        plain.add("ADMIN PANEL")
    return plain

def get_main_menu(user_id):
    """Reply keyboard. Prefer plain labels so older clients never 400 on style/icon."""
    if not _STYLED_KB_OK["ok"]:
        return _plain_main_menu(user_id)
    try:
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
        markup.add(rbtn("GET NUMBER", style="primary", icon="phone"),
                   rbtn("TRAFFIC", style="success", icon="stats"))
        markup.add(rbtn("2FA ONLINE", style="danger", icon="lock"),
                   rbtn("LEADERBOARD", style="primary", icon="top"))
        markup.add(rbtn("STOCK INFO", style="success", icon="chart_up"),
                   rbtn("SUPPORT", style="primary", icon="headphones"))
        markup.add(rbtn("TEMP EMAIL", style="success", icon="mail"),
                   rbtn("REFERRALS", style="primary", icon="people"))
        markup.add(rbtn("WITHDRAW", style="danger", icon="card"))
        if is_admin(user_id):
            markup.add(rbtn("ADMIN PANEL", style="danger", icon="settings"))
        return markup
    except Exception as e:
        logger.warning(f"get_main_menu styled failed: {e}")
        return _plain_main_menu(user_id)


def show_force_join(chat_id):
    text = f"━━━━━━━━━━━━━━━\n《 {pe('warning_yellow', '⚠️')} <b>ACCESS DENIED</b> 》\n━━━━━━━━━━━━━━━\n{pe('announcement', '📢')} <b>JOIN OUR CHANNELS TO USE THIS BOT</b>\n\n<b>CLICK JOINED AFTER JOINING</b>"
    markup = force_sub_markup()
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == "check_sub")
def check_sub(call):
    if block_unapproved_callback(call):
        return
    if force_sub_check(call.from_user.id):
        bot.answer_callback_query(call.id, "✅ Verified!", show_alert=True)
        if getattr(call, "message", None) is not None:
            bot.delete_message(call.message.chat.id, call.message.message_id)
            show_main_menu(call.message.chat.id, call.from_user.id, call.from_user.first_name)
    else:
        bot.answer_callback_query(call.id, "❌ Not subscribed yet!", show_alert=True)

# ---- Global banned user block ----
# FIXED: Banned users cannot use ANY command or button
@bot.message_handler(func=lambda msg: not is_admin(msg.from_user.id) and is_banned(msg.from_user.id), content_types=['text', 'photo', 'document', 'voice', 'video', 'sticker'])
def blocked_banned_user(message):
    # Silent ban: no reply to any message or command.
    return


# ---- Pending join request gate: nothing works until an admin accepts ----
@bot.message_handler(func=lambda msg: not is_admin(msg.from_user.id)
                     and not is_user_approved(msg.from_user.id),
                     content_types=['text', 'photo', 'document', 'voice', 'video', 'sticker'])
def blocked_pending_user(message):
    send_join_gate_message(message.chat.id, message.from_user.id)

# ---- Text handlers ----
@bot.message_handler(func=menu_match("GET NUMBER"))
def get_number_handler(message):
    show_user_services(message.chat.id)

@bot.message_handler(func=menu_match("TRAFFIC"))
def traffic_handler(message):
    show_traffic(message.chat.id)

@bot.message_handler(func=menu_match("TEMP EMAIL"))
def temp_email_handler(message):
    show_temp_email(message.chat.id, message.from_user.id)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("awaiting") == "temail_username" and msg.text)
def temp_email_username_handler(message):
    username = message.text.strip().lower()
    chat_id = message.chat.id
    user_id = message.from_user.id
    user_states.pop(chat_id, None)
    user_states.pop(user_id, None)
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9._-]{2,28})[a-z0-9]", username):
        bot.send_message(chat_id, "❌ Invalid username. Use 4-30 letters/numbers/dots/dashes (starts & ends with letter/number). Try again.", parse_mode="HTML")
        show_temp_email(chat_id, user_id)
        return
    existing = get_user_temp_emails(user_id)
    if len(existing) >= 5:
        bot.send_message(chat_id, "❌ You already have 5 addresses. Delete one first.", parse_mode="HTML")
        return
    bot.send_message(chat_id, f"✅ <code>{html_mod.escape(username)}</code> is free — now choose a domain:", parse_mode="HTML")
    bot.send_message(chat_id, "🏰 <b>AVAILABLE DOMAINS</b>", parse_mode="HTML",
                     reply_markup=te_domain_keyboard(username))

@bot.message_handler(func=menu_match("2FA ONLINE"))
def twofa_handler(message):
    show_2fa_menu(message.chat.id)

@bot.message_handler(func=menu_match("LEADERBOARD"))
def leaderboard_handler(message):
    show_leaderboard(message.chat.id)

@bot.message_handler(func=menu_match("STOCK INFO"))
def stock_handler(message):
    show_stock_info(message.chat.id)

@bot.message_handler(func=menu_match("SUPPORT"))
def support_handler(message):
    show_support(message.chat.id)

@bot.message_handler(func=menu_match("REFERRALS"))
def referrals_handler(message):
    show_referrals(message.chat.id)

@bot.message_handler(func=menu_match("WITHDRAW"))
def withdraw_handler(message):
    start_withdrawal(message.chat.id)

@bot.message_handler(func=lambda m: menu_match("ADMIN PANEL")(m) and is_admin(m.from_user.id))
def admin_panel_handler(message):
    show_admin_panel(message.chat.id)

# ---- User show functions ----
def show_user_services(chat_id):
    # Show all apps that have active combos
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT DISTINCT app_name FROM combos")
    rows = c.fetchall()
    conn.close()
    apps = [r[0] for r in rows if r[0]]
    if not apps:
        apps = ["WhatsApp"]
    markup = types.InlineKeyboardMarkup(row_width=2)
    for app in apps:
        markup.add(ibtn(app, callback_data=f"usr_app|{app}", style="primary", icon_id=app_icon_id(app)))
    markup.add(ibtn("Cancel", callback_data="close_menu", style="danger", icon="cross"))
    bot.send_message(chat_id, f"{pe('star', '⭐')} <b>SELECT SERVICE</b>", parse_mode="HTML", reply_markup=markup)

def show_traffic(chat_id, message_id=None, note=None):
    """Traffic screen.

    Refresh used to post a brand-new message every tap while the old one
    stayed put, so the chat filled with stale traffic snapshots. With a
    message_id it edits in place instead.
    """
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # Admin-configured traffic rates
    rates = []
    try:
        c.execute("SELECT name, rate_pct FROM traffic_rates ORDER BY rate_pct DESC LIMIT 20")
        rates = c.fetchall()
    except Exception:
        pass
    conn.close()
    rows, total = get_traffic_rows(25)
    text = pe('stats', '\U0001F4CA') + " <b>NETWORK TRAFFIC</b>\n\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
    _win_min = _traffic_window_seconds() // 60
    text += (pe('phone', '\U0001F4F1') + " <b>OTPs (last " + str(_win_min)
             + " min):</b> " + str(total) + "\n")
    text += pe('stats', '\U0001F4CA') + " <b>Routes:</b> " + str(len(rows)) + "\n"
    text += "\u2501" * 19 + "\n"
    if rates:
        text += "<b>Rates:</b>\n"
        for name, pct in rates:
            parts = name.split("|", 1)
            app = parts[0]
            ctry = parts[1] if len(parts) > 1 else ""
            app_emoji = app_emoji_html(app)
            cflag_t = country_flag(ctry) if ctry else ""
            text += app_emoji + " <b>" + app + "</b> \u2014 " + (cflag_t + " " if cflag_t else "") + html_mod.escape(str(ctry)) + ": <b>" + str(pct) + "%</b>\n"
        text += "\n<b>Live Traffic:</b>\n"
    if not rows and not rates:
        text += "No data yet."
    for app, country, count, pct in rows:
        app_emoji = app_emoji_html(app)
        grade = traffic_grade(pct)
        rate_disp = ""
        try:
            r = get_traffic_rate(app, country)
            if r is not None:
                rate_disp = " | Rate: <b>" + str(r) + "%</b>"
        except Exception:
            pass
        text += (app_emoji + " <b>" + html_mod.escape(str(app)) + "</b> \u2014 "
                 + country_flag(country) + " " + html_mod.escape(str(country)) + "\n"
                 + "    " + pe('phone', '\U0001F4F1') + " OTPs: <b>" + str(count) + "</b>"
                 + " | Share: <b>" + format(pct, '.1f') + "%</b>"
                 + rate_disp
                 + " | " + grade_emoji(grade) + grade + "\n")
    if note:
        text += "\n" + note
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Refresh", callback_data="refresh_traffic", style="success", icon="refresh"))
    if is_admin(chat_id):
        markup.add(ibtn("Repair App Names", callback_data="traffic_repair",
                        style="primary", icon="wrench"))
    markup.add(ibtn("Close", callback_data="nav_back", style="danger", icon="back"))
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, parse_mode="HTML",
                                  reply_markup=markup)
            return
        except Exception as e:
            logger.debug(f"traffic edit fell back to send: {e}")
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

def show_2fa_menu(chat_id):
    text = f"━━━━━━━━━━━━━━━\n《 {pe('lock', '🔐')} <b>2FA AUTHENTICATOR</b> 》\n━━━━━━━━━━━━━━━\n{pe('lock', '🔐')} <b>GENERATE SECURE 2FA CODES</b>\n{pe('phone', '📱')} <b>ENTER YOUR SECRET KEY</b>\n\n<b>CLICK GENERATE 2FA CODE BELOW</b>"
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("GENERATE 2FA CODE", callback_data="2fa_generate", style="primary", icon="lock"))
    markup.add(ibtn("BACK", callback_data="nav_back", style="danger", icon="back"))
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

# =========================== LEADERBOARD ===========================
_LB_PERIODS = ("day", "week", "month", "all")
_LB_LABELS = {"day": "Daily", "week": "Weekly", "month": "Monthly", "all": "All-Time"}
_LB_LINE = "\u2500" * 18


def _lb_period_start(period):
    """Lower timestamp bound for a leaderboard period (None = all time)."""
    today = datetime.now().date()
    if period == "week":
        return (today - timedelta(days=6)).strftime("%Y-%m-%d 00:00:00")
    if period == "month":
        return (today - timedelta(days=29)).strftime("%Y-%m-%d 00:00:00")
    if period == "all":
        return None
    return today.strftime("%Y-%m-%d 00:00:00")


def _lb_period_caption(period):
    today = datetime.now()
    if period == "week":
        return "%s \u2013 %s" % ((today - timedelta(days=6)).strftime("%d/%m"),
                                  today.strftime("%d/%m/%Y"))
    if period == "month":
        return "%s \u2013 %s" % ((today - timedelta(days=29)).strftime("%d/%m"),
                                  today.strftime("%d/%m/%Y"))
    if period == "all":
        return "all time"
    return today.strftime("%d/%m/%Y")


def _lb_primary_admin():
    try:
        admins = get_all_admins()
    except Exception:
        admins = []
    return admins[0] if admins else ADMIN_ID


def _lb_display_name(user_id):
    """Plain name for a leaderboard row - never a tg:// link."""
    try:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("SELECT first_name, username FROM users WHERE user_id = ?", (user_id,))
        row = c.fetchone()
        conn.close()
    except Exception:
        row = None
    if row:
        for value in row:
            if value and str(value).strip():
                return str(value).strip()
    return str(user_id)


def get_leaderboard_stats(period="day", limit=10, viewer_id=None):
    """Rows, total and the viewer's own rank for one leaderboard period.

    Unmatched OTPs are credited to the primary admin, so the admin appears as
    a normal row under their own name (or id) instead of a special
    "Admin (Unmatched OTPs)" label.
    """
    period = period if period in _LB_PERIODS else "day"
    admin_id = _lb_primary_admin()
    start = _lb_period_start(period)
    where = "WHERE timestamp >= ?" if start else ""
    args = [start] if start else []
    grouped = []
    try:
        conn = _get_conn()
        c = conn.cursor()
        c.execute(
            "SELECT COALESCE(assigned_to, ?) AS uid, COUNT(*) AS cnt FROM otp_logs "
            + where + " GROUP BY uid ORDER BY cnt DESC, uid",
            [admin_id] + args)
        grouped = [(int(r[0]), int(r[1])) for r in c.fetchall()]
        conn.close()
    except Exception as e:
        logger.warning(f"leaderboard query failed: {e}")
        grouped = []
    if not grouped and period == "all":
        # Legacy installs only kept running totals in otp_counts.
        try:
            conn = _get_conn()
            c = conn.cursor()
            c.execute("SELECT user_id, count FROM otp_counts WHERE count > 0 "
                      "ORDER BY count DESC, user_id")
            grouped = [(int(r[0]), int(r[1])) for r in c.fetchall()]
            conn.close()
        except Exception as e:
            logger.warning(f"leaderboard fallback failed: {e}")
            grouped = []
    total = sum(cnt for _uid, cnt in grouped)
    rows = [(uid, _lb_display_name(uid), cnt) for uid, cnt in grouped[:limit]]
    viewer = None
    if viewer_id:
        for idx, (uid, cnt) in enumerate(grouped, 1):
            if uid == viewer_id:
                viewer = (idx, cnt)
                break
    return rows, total, viewer


def _lb_keyboard(period, show_refresh=True):
    markup = types.InlineKeyboardMarkup()
    def style_for(p):
        return "success" if p == period else "primary"
    markup.row(
        ibtn("Daily", callback_data="lb|day", style=style_for("day"), icon="calendar"),
        ibtn("Weekly", callback_data="lb|week", style=style_for("week"), icon="chart_up"),
    )
    markup.row(
        ibtn("Monthly", callback_data="lb|month", style=style_for("month"), icon="stats"),
        ibtn("All-Time", callback_data="lb|all", style=style_for("all"), icon="stars"),
    )
    if show_refresh:
        markup.add(ibtn("Refresh", callback_data="lb_refresh|" + period,
                        style="success", icon="refresh"))
    markup.add(ibtn("Back", callback_data="nav_back", style="danger", icon="back"))
    return markup


def render_leaderboard(period="day", viewer_id=None):
    """Build the leaderboard message body (text only)."""
    period = period if period in _LB_PERIODS else "day"
    rows, total, viewer = get_leaderboard_stats(period, limit=10, viewer_id=viewer_id)
    crown = pe("stars", "\U0001F451")
    silver = pe("medal_2", "\U0001F948")
    bronze = pe("medal_3", "\U0001F949")
    arrow = pe("strelka_right", "\u27A1\uFE0F")
    text = (f"{crown} <b>USER LEADERBOARD</b>\n"
            f"<i>Who received the most OTPs?</i>\n\n"
            f"{arrow} <b>{_LB_LABELS[period]} Leaderboard</b> ({_lb_period_caption(period)})\n"
            f"{_LB_LINE}\n")
    if not rows:
        text += "<i>No OTPs received in this period yet.</i>\n"
    else:
        for i, (_uid, name, cnt) in enumerate(rows, 1):
            if i == 1:
                rank = crown
            elif i == 2:
                rank = silver
            elif i == 3:
                rank = bronze
            else:
                rank = f"{i:02d}."
            text += f"{rank} {html_mod.escape(str(name))} \u2014 <b>{cnt}</b> OTPs\n"
    text += (f"{_LB_LINE}\n"
             f"Total OTPs: <b>{total:,}</b>\n"
             f"Updated: <code>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</code>")
    if viewer and viewer[0] > len(rows):
        text += (f"\n{pe('stats', '\U0001F4CA')} Your rank: <b>#{viewer[0]}</b> "
                 f"\u2014 {viewer[1]} OTPs")
    return text


def show_leaderboard(chat_id, period="day", msg_id=None, viewer_id=None):
    period = period if period in _LB_PERIODS else "day"
    text = render_leaderboard(period, viewer_id=viewer_id or chat_id)
    markup = _lb_keyboard(period)
    if msg_id:
        try:
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML",
                                  reply_markup=markup)
            return
        except Exception as e:
            # "message is not modified" is not an error worth a second message.
            if "not modified" in str(e).lower():
                return
            logger.debug(f"leaderboard edit failed, sending new: {e}")
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


# =========================== BALANCE HISTORY ===========================
def get_balance_history(user_id, limit=12):
    """Most recent ledger entries for a user, newest first."""
    try:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("SELECT amount, balance_after, reason, number, service, otp, timestamp "
                  "FROM balance_ledger WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                  (user_id, limit))
        rows = c.fetchall()
        conn.close()
        return rows
    except Exception as e:
        logger.warning(f"balance history read failed: {e}")
        return []


def get_balance_earned_since(user_id, since):
    try:
        conn = _get_conn()
        c = conn.cursor()
        c.execute("SELECT COALESCE(SUM(amount), 0) FROM balance_ledger "
                  "WHERE user_id = ? AND timestamp >= ? AND amount > 0",
                  (user_id, since))
        val = c.fetchone()[0] or 0
        conn.close()
        return float(val)
    except Exception:
        return 0.0


def show_balance_history(chat_id, user_id=None, msg_id=None):
    target = int(user_id or chat_id)
    rows = get_balance_history(target)
    today = datetime.now().strftime("%Y-%m-%d 00:00:00")
    today_sum = get_balance_earned_since(target, today)
    try:
        balance = float(get_balance(target) or 0)
    except Exception:
        balance = 0.0
    head = (f"{pe('dollar', '\U0001F4B0')} <b>BALANCE HISTORY</b>\n"
            f"{_LB_LINE}\n"
            f"Balance: <b>${balance:.4f}</b>\n"
            f"Earned today: <b>+${today_sum:.4f}</b>\n"
            f"{_LB_LINE}\n")
    body = ""
    if not rows:
        body = "<i>No credit history yet. Every OTP you receive shows up here.</i>"
    else:
        for amount, after, reason, number, service, otp, ts in rows:
            try:
                amount = float(amount or 0)
            except (TypeError, ValueError):
                amount = 0.0
            sign = "+" if amount >= 0 else "-"
            when = str(ts or "")[5:16]
            label = str(service or reason or "otp")
            tail = []
            if number:
                tail.append(str(number))
            if reason and reason != "otp":
                tail.append(str(reason).replace("_", " "))
            suffix = (" \u00b7 " + " \u00b7 ".join(tail)) if tail else ""
            body += (f"<code>{when}</code>  <b>{sign}${abs(amount):.4f}</b> "
                     f"\u2192 ${float(after or 0):.4f}\n"
                     f"    {html_mod.escape(label)}{html_mod.escape(suffix)}\n")
    text = head + body
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Refresh", callback_data=f"bal_hist|{target}",
                    style="success", icon="refresh"))
    markup.add(ibtn("Back", callback_data="nav_back", style="danger", icon="back"))
    if msg_id:
        try:
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML",
                                  reply_markup=markup)
            return
        except Exception as e:
            if "not modified" in str(e).lower():
                return
            logger.debug(f"balance history edit failed: {e}")
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


@bot.message_handler(commands=["history", "ledger"])
def balance_history_command(message):
    """Show your own credit history. Admins may pass a user id: /history 12345."""
    parts = (message.text or "").split()
    target = None
    if len(parts) > 1:
        if not is_admin(message.from_user.id):
            bot.reply_to(message, f"{pe('cross', '\u274c')} Only admins can look up another user.",
                         parse_mode="HTML")
            return
        if not parts[1].isdigit():
            bot.reply_to(message, "Usage: <code>/history</code> or <code>/history user_id</code>",
                         parse_mode="HTML")
            return
        target = int(parts[1])
    show_balance_history(message.chat.id, user_id=target)


@bot.message_handler(commands=["balance", "bal"])
def balance_command(message):
    """Quick balance + recent credits for any user."""
    if not is_admin(message.from_user.id) and not is_user_approved(message.from_user.id):
        send_join_gate_message(message.chat.id, message.from_user.id)
        return
    show_balance_history(message.chat.id, user_id=message.from_user.id)


@bot.message_handler(commands=["profile", "me"])
def profile_command(message):
    """Show the caller's profile, balance, numbers and OTP count."""
    uid = message.from_user.id
    if not is_admin(uid) and not is_user_approved(uid):
        send_join_gate_message(message.chat.id, uid)
        return
    user = get_user(uid)
    uname = (user[1] if user and len(user) > 1 else "") or ""
    fname = (user[2] if user and len(user) > 2 else "") or (message.from_user.first_name or "N/A")
    lname = (user[3] if user and len(user) > 3 else "") or ""
    assigned = _split_assigned(user[5]) if user and len(user) > 5 else []
    balance = get_balance(uid)
    otp_count = 0
    try:
        conn = _get_conn()
        try:
            otp_count = conn.execute(
                "SELECT COUNT(*) FROM otp_logs WHERE assigned_to=?", (uid,)).fetchone()[0] or 0
        finally:
            conn.close()
    except Exception:
        pass
    full_name = (fname + (" " + lname if lname else "")).strip() or "N/A"
    text = (
        f"{pe('profile', '\U0001F464')} <b>MY PROFILE</b>\n"
        + "\u2501" * 19 + "\n"
        f"{pe('people', '\U0001F464')} <b>Name:</b> {html_mod.escape(full_name)}\n"
        f"{pe('link', '\U0001F517')} <b>Username:</b> "
        + (f"@{html_mod.escape(uname)}" if uname else "N/A") + "\n"
        f"{pe('lock', '\U0001F194')} <b>ID:</b> <code>{uid}</code>\n"
        f"{pe('dollar', '\U0001F4B0')} <b>Balance:</b> ${balance:.4f}\n"
        f"{pe('phone', '\U0001F4F1')} <b>OTPs received:</b> {otp_count}\n"
        f"{pe('stats', '\U0001F4CA')} <b>Numbers:</b> "
        + (f"<code>{html_mod.escape(', '.join(assigned))}</code>" if assigned else "none") + "\n"
        f"{pe('clock', '\U0001F552')} <b>Time (WAT):</b> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Balance History", callback_data="bal_hist|self", style="success", icon="record"))
    bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=markup)


@bot.message_handler(commands=["add"])
def add_user_command(message):
    """Admin: approve/add a user by Telegram ID, including rejected users."""
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Admin only.", parse_mode="HTML")
        return
    parts = (message.text or "").split()
    if len(parts) < 2:
        bot.reply_to(message, "Usage: /add <user_id>", parse_mode="HTML")
        return
    try:
        uid = int(parts[1].strip())
    except (TypeError, ValueError):
        bot.reply_to(message, "❌ Invalid user ID. Usage: /add <user_id>", parse_mode="HTML")
        return
    req = get_join_request(uid)
    uname = (req[1] if req else "") or ""
    fname = (req[2] if req else "") or ""
    lname = (req[3] if req else "") or ""
    if not req:
        try:
            create_join_request(uid, uname, fname, lname)
        except Exception as _ae:
            logger.warning(f"/add create_join_request failed: {_ae}")
    set_join_status(uid, "approved", message.from_user.id)
    if not get_user(uid):
        try:
            save_user(uid, username=uname, first_name=fname, last_name=lname, balance=0.0)
        except Exception as _ae:
            logger.warning(f"/add save_user failed: {_ae}")
    try:
        bot.send_message(uid, "✅ Your request has been accepted. Send /start to continue.",
                         parse_mode="HTML")
    except Exception:
        pass
    bot.reply_to(message,
                 f"✅ User <code>{uid}</code> added and approved.",
                 parse_mode="HTML")


@bot.message_handler(commands=["remove"])
def remove_user_command(message):
    """Admin: remove a user's access by Telegram ID."""
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Admin only.", parse_mode="HTML")
        return
    parts = (message.text or "").split()
    if len(parts) < 2:
        bot.reply_to(message, "Usage: /remove <user_id>", parse_mode="HTML")
        return
    try:
        uid = int(parts[1].strip())
    except (TypeError, ValueError):
        bot.reply_to(message, "❌ Invalid user ID. Usage: /remove <user_id>", parse_mode="HTML")
        return
    if not remove_user_access(uid, message.from_user.id):
        bot.reply_to(message, "❌ Cannot remove an admin.", parse_mode="HTML")
        return
    bot.reply_to(message, f"✅ User <code>{uid}</code> removed.", parse_mode="HTML")


@bot.message_handler(commands=["pending", "requests"])
def pending_requests_command(message):
    """Admin: list users waiting for join approval with Accept/Reject buttons."""
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Admin only.", parse_mode="HTML")
        return
    rows = []
    try:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT user_id, username, first_name, last_name, requested_at "
                "FROM join_requests WHERE status='pending' ORDER BY requested_at DESC LIMIT 15"
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"pending_requests query failed: {e}")
    if not rows:
        bot.send_message(message.chat.id, "No pending join requests.", parse_mode="HTML")
        return
    for uid, uname, fname, lname, when in rows:
        disp = (fname or "N/A") + ((" " + lname) if lname else "")
        if uname:
            disp += f" (@{uname})"
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.row(
            ibtn("\u2705 ACCEPT", callback_data=f"join_accept|{uid}",
                 style="success", icon="checkmark"),
            ibtn("\u274C REJECT", callback_data=f"join_reject|{uid}",
                 style="danger", icon="cross"),
        )
        bot.send_message(
            message.chat.id,
            f"{pe('new_badge', '\U0001F195')} <b>{html_mod.escape(str(disp))}</b>\n"
            f"ID: <code>{uid}</code>\nRequested: {html_mod.escape(str(when or 'N/A'))} (WAT)",
            parse_mode="HTML", reply_markup=markup)


def show_stock_info(chat_id):
    """Stock overview. Folders first (they can span several countries), then
    loose single-country combos.

    Read-only by design: this screen never carries a Get Numbers button. Stock
    is handed out from the 'NEW STOCK ADDED' card only, so STOCK INFO can't be
    used to farm numbers straight off the overview.
    """
    combos = get_all_combos()
    folders = get_folder_names()
    total = 0
    text = f"{pe('chart_up', chr(0x1F4C8))} <b>STOCK INFO</b>\n" + "\u2501" * 19 + "\n"
    for name, _cnt in folders:
        info = get_folder_summary(name)
        total += info["total"]
        flags = " ".join(_flag_for(cc) for cc in info["countries"][:5])
        text += (f"{pe('archive', chr(0x1F4C2))} <b>{html_mod.escape(str(name))}</b> "
                 f"\u2014 {info['total']} numbers {flags}\n")
    for cc, ci, app_name in combos:
        nums = get_combo(cc, ci)
        if not nums:
            continue
        total += len(nums)
        app_e = app_emoji_html(app_name)
        text += (f"{_flag_for(cc)} {html_mod.escape(str(_country_name(cc)))} "
                 f"({app_e} {html_mod.escape(str(app_name))}): {len(nums)} numbers\n")
    text += f"\n{pe('stats', chr(0x1F4CA))} <b>Total:</b> {total} numbers"
    text += (f"\n{pe('pin', chr(0x1F4CC))} <i>Numbers are released from the stock "
             f"cards \u2014 nothing on this screen hands them out.</i>")
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(ibtn("Refresh", callback_data="refresh_stock", style="success", icon="refresh"))
    markup.add(ibtn("Close", callback_data="close_menu", style="danger", icon="cross"))
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

def show_support(chat_id):
    support_link = get_setting('support_link') or "https://t.me/Jibohu1"
    pe_h = pe('headphones', '\U0001F3A7')
    pe_fire = pe('fire', '\U0001F525')
    pe_chat = pe('chat', '\U0001F4AC')
    pe_right = pe('strelka_right', '\u27A1\uFE0F')
    pe_light = pe('flash', '\u26A1')
    text = (
        f"\u250f\u2501\u2501\u2501\u2501\u2501\u2501 {pe_fire} \u2501\u2501\u2501\u2501\u2501\u2501\u2513\n"
        f"\u2550\u300a <b>SUPPORT</b> \u300b\u2550\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"{pe_chat} <b>WELCOME TO SUPPORT</b>\n"
        f"{pe_right} <b>TAP A BUTTON BELOW</b>\n"
        f"{pe_right} <b>TO CONTACT ADMIN</b>\n"
        f"\u250f\u2501\u2501\u2501\u2501\u2501\u2501 {pe_light} \u2501\u2501\u2501\u2501\u2501\u2501\u251b"
    )
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(ibtn(pe_h + " SUPPORT (Open Chat)", url=support_link, style="success"))
    if not is_admin(chat_id):
        markup.add(ibtn(pe_chat + " CONTACT SUPPORT", callback_data="support_new", style="primary"))
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

def show_referrals(chat_id):
    user_id = chat_id
    refs = 0
    balance = 0.0
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=?", (user_id,))
    refs = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND reward_claimed=1", (user_id,))
    earned = (c.fetchone()[0] or 0) * get_referral_reward()
    c.execute("SELECT balance FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    if row:
        balance = row[0] or 0.0
    conn.close()
    bot_username = bot.get_me().username
    link = f"https://t.me/{bot_username}?start=ref_{user_id}"
    text = (f"{pe('link', '🔗')} <b>Your Referral Link</b>\n\n<code>{link}</code>\n\n"
            f"{pe('stats', '📊')} <b>Stats</b>\n{pe('dollar', '💰')} Balance: <b>${balance}</b>\n"
            f"{pe('people', '👥')} Referrals: <b>{refs}</b>\n"
            f"{pe('dollar', '💵')} Total Earned: <b>${earned:.2f}</b>\n"
            f"{pe('info_bw', 'ℹ️')} Reward pays when an invite receives {get_referral_threshold()} OTPs")
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Balance History", callback_data="bal_hist|self", style="success",
                    icon="record"))
    markup.add(ibtn("BACK", callback_data="nav_back", style="primary", icon="back"))
    bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

# ---- Withdrawals ----
def start_withdrawal(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(ibtn("Opay (10‑digit phone)", callback_data="withdraw_method|opay", style="success", icon="card"))
    markup.add(ibtn("USDT (BEP20 address)", callback_data="withdraw_method|usdt", style="primary", icon="dollar"))
    markup.add(ibtn("India (UPI)", callback_data="withdraw_method|upi", style="success", icon_id=flag_icon_id("IN")))
    markup.add(ibtn("Others (Any Country)", callback_data="withdraw_method|others", style="primary", icon="earth"))
    markup.add(ibtn("Cancel", callback_data="close_menu", style="danger", icon="cross"))
    bot.send_message(chat_id, "━━━━━━━━━━━━━━━\n《 💳 WITHDRAWAL METHOD 》\n━━━━━━━━━━━━━━━\n<b>Choose your preferred method:</b>", parse_mode="HTML", reply_markup=markup)

# ---- Callbacks ----
user_states = {}

def set_state(key, value):
    user_states[key] = value

def get_state(message):
    for key in (message.chat.id, message.from_user.id):
        if key in user_states:
            return user_states[key]
    return None

def clear_state(message):
    user_states.pop(message.chat.id, None)
    user_states.pop(message.from_user.id, None)

# SMS Panel format selection callback (must be before catch-all)
@bot.callback_query_handler(func=lambda call: call.data.startswith("panel_format|") and is_admin(call.from_user.id))
def panel_format_handler(call):
    """4-format picker from all_formats.py: captcha / nocaptcha / api / socket."""
    kind = (call.data.split("|")[1] or "captcha").lower()
    if kind not in ("captcha", "nocaptcha", "api", "socket"):
        kind = "captcha"
    state = get_state(call.message)
    if not isinstance(state, dict):
        bot.answer_callback_query(call.id, "Session expired. Start over.", show_alert=True)
        return
    state["format"] = kind
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn(pe("back", "⬅") + " Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
    if kind == "api":
        state["add_sms_panel_step"] = "api_url"
    elif kind == "socket":
        state["add_sms_panel_step"] = "ws_url"
    else:
        state["add_sms_panel_step"] = "login_url"
    set_state(call.message.chat.id, state)
    bot.answer_callback_query(call.id)
    _step, prompt = wizard_start(kind)
    bot.edit_message_text(prompt, call.message.chat.id, call.message.message_id,
                          parse_mode="HTML", reply_markup=markup)

# SMS Panel type selection callback (must be before catch-all)
@bot.callback_query_handler(func=lambda call: call.data.startswith("sms_panel_type|") and is_admin(call.from_user.id))
def sms_panel_type_handler(call):
    login_type = call.data.split("|")[1]
    state = get_state(call.message)
    if not state:
        bot.answer_callback_query(call.id, "Session expired. Start over.", show_alert=True)
        return
    state["login_type"] = login_type
    set_state(call.message.chat.id, state)
    bot.answer_callback_query(call.id)
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
    if login_type == "api":
        # API panels (Dream SMS): token goes in the username field, no password
        state.setdefault("format", "api")
        state["add_sms_panel_step"] = "token"
        set_state(call.message.chat.id, state)
        bot.edit_message_text(
            pe("key", "🔑") + " Send the API token:\n\n"
            "<code>(the long token from your Dream SMS panel — API page)</code>",
            call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)
    else:
        state.setdefault("format", "captcha")
        state["add_sms_panel_step"] = "username"
        set_state(call.message.chat.id, state)
        bot.edit_message_text(pe("key", "🔑") + " Send the panel username:", call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=markup)

# ---- Navigation history (per chat) ----
# Every screen a user opens is remembered so BACK returns to the exact
# previous screen instead of always jumping to the main menu.
_NAV_STACK = {}
_NAV_MAX = 20

def _nav_push(chat_id, data):
    """Remember a rendered screen so BACK can return to it."""
    if not data or data in ("nav_back", "close_menu"):
        return
    if data.startswith("refresh_") or data.startswith("admin_list_users|"):
        return  # refresh re-renders the same screen; paging would bloat the stack
    if data.startswith("admin_all_panels_pg|"):
        return  # pagination is the same screen, not a new one
    stack = _NAV_STACK.setdefault(chat_id, [])
    if stack and stack[-1] == data:
        return
    stack.append(data)
    if len(stack) > _NAV_MAX:
        del stack[:-_NAV_MAX]

def _nav_prev(chat_id):
    """Pop the current screen and return the one before it (or None)."""
    stack = _NAV_STACK.get(chat_id) or []
    if stack:
        stack.pop()
    return stack[-1] if stack else None

class _NavCall:
    """Minimal CallbackQuery stand-in used to replay a previous screen."""
    def __init__(self, src_call, data):
        self.data = data
        self.id = getattr(src_call, "id", None)
        self.from_user = getattr(src_call, "from_user", None)
        self.message = getattr(src_call, "message", None)

@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    user_id = call.from_user.id
    # Inline-query results carry no message; nothing to edit, so answer and drop.
    if getattr(call, "message", None) is None:
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass
        return
    chat_id = call.message.chat.id
    msg_id = call.message.message_id
    data = call.data
    try:
        _dispatch_callback(call, data, chat_id, msg_id, user_id)
    except Exception as e:
        logger.error(f"Callback error ({data}): {e}", exc_info=True)
        try:
            bot.answer_callback_query(call.id, f"Error: {str(e)[:50]}", show_alert=True)
        except Exception:
            pass
    finally:
        # Dismiss the loading spinner for handlers that never answer it themselves.
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass

def _dispatch_callback(call, data, chat_id, msg_id, user_id):
    data = data or ""
    if data.startswith("cb_"):
        data = _CALLBACK_STORE.get(data[3:], data)
        try:
            call.data = data
        except Exception:
            pass
    if data.endswith("|"):
        bot.answer_callback_query(call.id, "❌ Invalid selection.", show_alert=True)
        return
    # Fixed: maintenance blocks ALL non-admin callbacks
    if get_setting('maintenance') == '1' and not is_admin(user_id):
        # Allow close_menu and check_sub to still work (UI cleanup)
        if data not in ["check_sub", "close_menu"]:
            bot.answer_callback_query(call.id, "❌ Bot is under maintenance.", show_alert=True)
            return
        # For close_menu/check_sub, let them pass through silently

    # Silent ban: no visible callback response for banned users.
    if is_banned(user_id):
        try:
            bot.answer_callback_query(call.id)
        except Exception:
            pass
        return

    # Join request approve/reject (admin only).
    if data.startswith("join_accept|") or data.startswith("join_reject|"):
        if not is_admin(user_id):
            bot.answer_callback_query(call.id, "Admin only.", show_alert=True)
            return
        try:
            _jact, _jraw = data.split("|", 1)
            _juid = int(_jraw)
        except Exception:
            bot.answer_callback_query(call.id, "❌ Bad request id.", show_alert=True)
            return
        _jreq = get_join_request(_juid)
        _jusername = (_jreq[1] if _jreq else "") or ""
        _jfirst = (_jreq[2] if _jreq else "") or ""
        _jlast = (_jreq[3] if _jreq else "") or ""
        if _jact == "join_accept":
            set_join_status(_juid, "approved", user_id)
            if not get_user(_juid):
                try:
                    save_user(_juid, username=_jusername, first_name=_jfirst,
                              last_name=_jlast, balance=0.0)
                except Exception as _je:
                    logger.warning(f"join_accept save_user failed: {_je}")
            try:
                bot.send_message(
                    _juid,
                    "✅ Your request has been accepted. Send /start to continue.",
                    parse_mode="HTML")
            except Exception:
                pass
            _jstatus_line = "✅ Accepted"
            bot.answer_callback_query(call.id, "✅ Request accepted.", show_alert=True)
        else:
            set_join_status(_juid, "rejected", user_id)
            try:
                bot.send_message(_juid, JOIN_REJECTED_TEXT, parse_mode="HTML")
            except Exception:
                pass
            _jstatus_line = "❌ Rejected"
            bot.answer_callback_query(call.id, "❌ Request rejected.", show_alert=True)
        try:
            _old = (call.message.text or "") if getattr(call, "message", None) else ""
            bot.edit_message_text(_old + "\n\n" + _jstatus_line, chat_id, msg_id,
                                  parse_mode="HTML")
        except Exception:
            pass
        # Decided requests disappear after 1 minute; pending ones stay.
        _schedule_delete(chat_id, msg_id, 60)
        return

    # Nothing works for an unapproved user, even old buttons.
    if not is_admin(user_id) and not is_user_approved(user_id):
        _jst = get_join_status(user_id)
        _gtxt = JOIN_REJECTED_TEXT if _jst == "rejected" else JOIN_PENDING_TEXT
        try:
            bot.answer_callback_query(call.id, _gtxt, show_alert=True)
        except Exception:
            pass
        return

    # Remember this screen so a later BACK returns to it.
    _nav_push(chat_id, data)

    if data == "nav_back":
        # Return to the exact previous screen; only fall back to the main
        # menu when there is no history left.
        prev = _nav_prev(chat_id)
        if prev:
            # Drop half-finished input state before replaying, otherwise a
            # wizard step swallows the click and the screen never changes.
            user_states.pop(chat_id, None)
            user_states.pop(user_id, None)
            try:
                _dispatch_callback(_NavCall(call, prev), prev, chat_id, msg_id, user_id)
            except Exception as e:
                logger.warning(f"nav_back replay of {prev!r} failed: {e}")
                try:
                    bot.delete_message(chat_id, msg_id)
                except Exception:
                    pass
                user = get_user(chat_id)
                fname = (user[2] if user and len(user) > 2 else "") or "User"
                show_main_menu(chat_id, chat_id, fname)
            return
        try:
            bot.delete_message(chat_id, msg_id)
        except Exception:
            pass
        user = get_user(chat_id)
        fname = (user[2] if user and len(user) > 2 else "") or "User"
        show_main_menu(chat_id, chat_id, fname)
        return

    if data == "close_menu":
        try:
            bot.delete_message(chat_id, msg_id)
        except:
            pass
        return

    # ---- TEMP EMAIL callbacks ----
    if data == "temail_new":
        ok = force_sub_check(user_id)
        if not ok:
            show_force_join(chat_id)
            bot.answer_callback_query(call.id)
            return
        bot.answer_callback_query(call.id)
        set_state(chat_id, {"awaiting": "temail_username"})
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="temail_cancel", style="danger", icon="cross"))
        bot.send_message(
            chat_id,
            "━" * 19 +
            "\n\U0001F4E7 <b>NEW TEMP EMAIL</b>\n" +
            "\u2501" * 19 +
            "\n✍️ Send me the <b>username</b> you want (letters/numbers/dots).\n"
            "Example: <code>john</code> \u2192 <code>john@&lt;domain&gt;</code>\n"
            "\u23F3 Max 5 addresses per user.",
            parse_mode="HTML", reply_markup=markup)
        return

    if data == "temail_cancel":
        user_states.pop(chat_id, None)
        user_states.pop(user_id, None)
        bot.answer_callback_query(call.id, "Cancelled")
        try:
            bot.delete_message(chat_id, msg_id)
        except:
            pass
        return

    if data.startswith("temail_domain|"):
        _, username, domain = data.split("|", 2)
        if domain == "_any":
            domain = None
        bot.answer_callback_query(call.id, "⏳ Creating address...")
        bot.send_message(chat_id, "⏳ Creating your temp email address, please wait...")
        email, service, token, acct_id, password, err = te_create_email(username, domain)
        if not email:
            bot.send_message(chat_id, f"❌ Failed: {err}\nTry a different username or domain.", parse_mode="HTML")
            return
        te_store_creds(email, service, token, acct_id, password)
        save_user_temp_email(user_id, email)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("COPY ADDRESS", copy_text_str=email, style="success", icon="copy"))
        markup.add(ibtn("Back", callback_data="nav_back", style="primary", icon="back"))
        _pe_mail = pe('mail', '\U0001F4E7')
        text = (
            "\u2501" * 19 +
            "\n\u300A " + _pe_mail + " <b>YOUR NEW TEMP EMAIL</b> \u300B\n" +
            "\u2501" * 19 +
            "\n\U0001F4EAE <b>Address:</b> <code>" + html_mod.escape(email) + "</code>\n"
            "\U0001F4E5 <b>Full emails</b> sent to this address drop here automatically\n"
            "\u23F3 No need to check \u2014 delivery is instant (2s polling)\n" +
            "\u2501" * 19
        )
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
        log_user_activity(user_id, "temp_email_created", email)
        return

    if data.startswith("temail_new_name|"):
        username = data.split("|", 1)[1]
        bot.answer_callback_query(call.id, "⏳ Creating address...")
        bot.send_message(chat_id, "⏳ Creating your temp email address, please wait...")
        email, service, token, acct_id, password, err = te_create_email(username)
        if not email:
            bot.send_message(chat_id, f"❌ Failed to create address: {err}\nTry a different username.", parse_mode="HTML")
            return
        te_store_creds(email, service, token, acct_id, password)
        save_user_temp_email(user_id, email)
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("COPY ADDRESS", copy_text_str=email, style="success", icon="copy"))
        markup.add(ibtn("Back", callback_data="nav_back", style="primary", icon="back"))
        _pe_mail = pe('mail', '\U0001F4E7')
        _new_email_text = (
            "\u2501" * 19 +
            "\n\u300A " + _pe_mail + " <b>YOUR NEW TEMP EMAIL</b> \u300B\n" +
            "\u2501" * 19 +
            "\n\U0001F4EAE <b>Address:</b> <code>" + html_mod.escape(email) + "</code>\n"
            "\U0001F4E5 <b>Full emails</b> sent to this address drop here automatically\n"
            "\u23F3 No need to check \u2014 delivery is instant (2s polling)\n" +
            "\u2501" * 19
        )
        bot.send_message(chat_id, _new_email_text, parse_mode="HTML", reply_markup=markup)
        log_user_activity(user_id, "temp_email_created", email)
        return

    if data.startswith("temail_check|"):
        email = data.split("|", 1)[1]
        bot.answer_callback_query(call.id, "⏳ Checking inbox...")
        msgs = te_list_messages(email)
        if msgs is None:
            bot.send_message(chat_id, "❌ Couldn't reach the mail service. Try again.", parse_mode="HTML")
            return
        if not msgs:
            bot.send_message(chat_id, f"📭 <b>{html_mod.escape(email)}</b> is empty \u2014 no mail yet.", parse_mode="HTML")
            return
        for m in msgs[:5]:
            full = te_get_full(email, str(m.get("id")))
            text = _email_format_message(m, full)
            _send_email_full(chat_id, text)
        return

    if data.startswith("temail_delete|"):
        email = data.split("|", 1)[1]
        delete_user_temp_email(user_id, email)
        bot.answer_callback_query(call.id, "🗑 Address deleted", show_alert=True)
        try:
            bot.delete_message(chat_id, msg_id)
        except:
            pass
        show_temp_email(chat_id, user_id)
        return

    if data == "refresh_leaderboard" or data.startswith("refresh_leaderboard|"):
        _lb_period = data.split("|", 1)[1] if "|" in data else "day"
        show_leaderboard(chat_id, _lb_period, msg_id=msg_id)
        return
    if data.startswith("lb|"):
        show_leaderboard(chat_id, data.split("|", 1)[1], msg_id=msg_id)
        return
    if data.startswith("lb_refresh|"):
        show_leaderboard(chat_id, data.split("|", 1)[1], msg_id=msg_id)
        return
    if data.startswith("bal_hist|"):
        _bh_arg = data.split("|", 1)[1]
        show_balance_history(chat_id, user_id=_bh_arg if _bh_arg.isdigit() else None,
                             msg_id=msg_id)
        return
    if data == "refresh_stock":
        show_stock_info(chat_id)
        return
    if data == "refresh_traffic":
        show_traffic(chat_id, msg_id)
        return

    if data == "traffic_repair":
        if not is_admin(chat_id):
            bot.answer_callback_query(call.id, "Admin only.", show_alert=True)
            return
        st = backfill_app_labels()
        note = (pe('checkmark', '\u2705') + " <b>App names repaired</b> \u2014 "
                + f"OTP log: {st.get('otp_logs', 0)} \u00b7 "
                + f"routes: {st.get('events', 0)} \u00b7 "
                + f"totals: {st.get('log_rows', 0)}")
        show_traffic(chat_id, msg_id, note=note)
        return

    if data == "2fa_generate":
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="close_menu", style="danger", icon="back"))
        bot.edit_message_text("━━━━━━━━━━━━━━━\n《 🔑 ENTER 2FA KEY 》\n━━━━━━━━━━━━━━━\n📝 SEND YOUR SECRET KEY\n\nEXAMPLE: <code>JBSWY3DPEHPK3PXP</code>",
                              chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        bot.register_next_step_handler_by_chat_id(chat_id, process_2fa_code)
        return

    if data.startswith("withdraw_method|"):
        method = data.split("|")[1]
        if method == "opay":
            bot.edit_message_text("━━━━━━━━━━━━━━━\n《 💳 OPAY WITHDRAWAL 》\n━━━━━━━━━━━━━━━\n<b>Send your 10-digit Opay phone number:</b>",
                                  chat_id, msg_id, parse_mode="HTML")
            bot.register_next_step_handler_by_chat_id(chat_id, process_opay_phone)
        elif method == "usdt":
            bot.edit_message_text("━━━━━━━━━━━━━━━\n《 💎 USDT BEP20 WITHDRAWAL 》\n━━━━━━━━━━━━━━━\n<b>Send your USDT BEP20 address (0x...):</b>",
                                  chat_id, msg_id, parse_mode="HTML")
            bot.register_next_step_handler_by_chat_id(chat_id, process_usdt_address)
        elif method == "upi":
            bot.edit_message_text("━━━━━━━━━━━━━━━\n《 🇮🇳 UPI WITHDRAWAL 》\n━━━━━━━━━━━━━━━\n<b>Send your UPI ID (e.g., user@upi):</b>",
                                  chat_id, msg_id, parse_mode="HTML")
            bot.register_next_step_handler_by_chat_id(chat_id, process_upi_id)
        elif method == "others":
            bot.edit_message_text("━━━━━━━━━━━━━━━\n《 🌍 OTHER COUNTRY WITHDRAWAL 》\n━━━━━━━━━━━━━━━\n<b>Send your country name or currency code (e.g., India, EUR):</b>",
                                  chat_id, msg_id, parse_mode="HTML")
            bot.register_next_step_handler_by_chat_id(chat_id, process_others_country)
        return

    # A stock link is an allocation request, not a catalogue: the user gets
    # num_per_request numbers from that scope. Only admins browse the list.
    if data.startswith("stock_claim|") or data.startswith("stock_get|"):
        _skey = data.split("|", 1)[1]
        _scope = resolve_stock_scope(_skey)
        if not _scope:
            bot.edit_message_text(f"{pe('cross', chr(0x274C))} This stock entry no longer exists.",
                                  chat_id, msg_id, parse_mode="HTML")
            return
        if is_admin(user_id):
            show_folder_stock(chat_id, msg_id, _skey)
            return
        _rows, _app, _price, _prefix, _label = _scope_rows(_scope)
        allocate_numbers(chat_id, _rows, app_name=_app, msg_id=msg_id, label=_label)
        return

    if data.startswith("stock_page|"):
        _, _skey, _spage = data.split("|", 2)
        show_folder_stock(chat_id, msg_id, _skey, page=_spage)
        return

    if data.startswith("stock_cc|"):
        toggle_remove_cc(user_id)
        show_folder_stock(chat_id, msg_id, data.split("|", 1)[1])
        return

    if data.startswith("stock_country|"):
        show_stock_countries(chat_id, msg_id, data.split("|", 1)[1])
        return

    if data.startswith("stock_pick|"):
        _, _skey, _scc = data.split("|", 2)
        show_folder_stock(chat_id, msg_id, _skey, cc_filter=_scc)
        return

    # Folder → file → numbers upload wizard (admin only; guarded inside).
    if data.startswith("up_"):
        up_callback(call)
        return

    if data.startswith("usr_app|"):
        app = data.split("|")[1]
        show_user_countries(chat_id, app, msg_id)
        return

    if data.startswith("usr_cnt|"):
        _, app, country_key = data.split("|")
        fetch_number_logic(chat_id, app, country_key, msg_id)
        return

    if data.startswith("toggle_cc|"):
        parts = data.split("|")
        _, app, country_key, number = parts
        new_state = toggle_remove_cc(user_id)
        if new_state:
            bot.answer_callback_query(call.id, "CC ON — prefix removed from ALL numbers", show_alert=False)
        else:
            bot.answer_callback_query(call.id, "CC OFF — prefix restored on ALL numbers", show_alert=False)
        # Re-show with ALL the user's assigned numbers so CC applies to every one
        u = get_user(chat_id)
        all_nums = _split_assigned(u[5]) if u and len(u) > 5 and u[5] else [number]
        _show_number_display(chat_id, msg_id, number, country_key, app,
                             extra_numbers=all_nums if len(all_nums) > 1 else None)
        return

    if data.startswith("chg_local|"):
        _, app, country_key = data.split("|")
        fetch_number_logic(chat_id, app, country_key, msg_id)
        return

    if is_admin(user_id):
        handle_admin_callback(call, data, chat_id, msg_id)
    else:
        if data.startswith("copy_"):
            otp = data.split("_", 1)[1]
            bot.answer_callback_query(call.id, f"✅ OTP: {otp}", show_alert=True)

def show_user_countries(chat_id, app_name, message_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT country_code, combo_index, numbers FROM combos WHERE app_name=?", (app_name,))
    combos = c.fetchall()
    conn.close()
    countries = {}
    for cc, ci, nums_json in combos:
        nums = json.loads(nums_json)
        if nums:
            iso = COUNTRY_CODES.get(cc, (cc, "UN"))[1]
            name = COUNTRY_CODES.get(cc, (cc, "UN"))[0]
            key = cc
            if key not in countries:
                countries[key] = {"name": name, "iso": iso, "count": 0}
            countries[key]["count"] += len(nums)
    if not countries:
        bot.edit_message_text("❌ No numbers available.", chat_id, message_id, parse_mode="HTML")
        return
    markup = types.InlineKeyboardMarkup(row_width=2)
    for cc, info in countries.items():
        markup.add(ibtn(f"{info['name']} ({info['count']})",
                        callback_data=f"usr_cnt|{app_name}|{cc}", style="primary",
                        icon_id=flag_icon_id(info["iso"])))
    markup.add(ibtn("Back", callback_data="nav_back", style="danger", icon="back"))
    app_emoji = app_emoji_html(app_name)
    bot.edit_message_text(f"{app_emoji} <b>{app_name}</b>\n\n📍 <b>SELECT COUNTRY:</b>",
                          chat_id, message_id, parse_mode="HTML", reply_markup=markup)

def _strip_cc(number, country_key):
    """Strip the country code prefix from a number when CC mode is active."""
    cc_len = len(str(country_key))
    if len(str(number)) > cc_len:
        return str(number)[cc_len:]
    return str(number)


def allocate_numbers(chat_id, rows, app_name=None, msg_id=None, label=None):
    """Hand num_per_request free numbers from *rows* to a user, on demand.

    Allocation happens here and only here — never at upload time. Numbers are
    drawn from stock, recorded in number_history, and the user's previous
    assignment is released first so nobody hoards several numbers.
    """
    entries, seen = [], set()
    for row in rows or []:
        cc = row[0]
        nums = row[2] if len(row) > 2 else []
        for n in nums or []:
            key = _num_key(n)
            if key and key not in seen:
                seen.add(key)
                entries.append((cc, key))
    if not entries:
        bot.edit_message_text(
            f"{pe('cross', chr(0x274C))} <b>{html_mod.escape(str(label or 'This stock'))}</b> "
            "is out of stock.", chat_id, msg_id, parse_mode="HTML")
        return []

    used = _assigned_number_keys()
    available = [(cc, n) for cc, n in entries if n not in used]
    if not available:
        bot.edit_message_text(f"{pe('warning_yellow', chr(0x26A0))} All numbers currently in use.",
                              chat_id, msg_id, parse_mode="HTML")
        return []

    try:
        num_per_req = int(get_setting('num_per_request') or 1)
    except (TypeError, ValueError):
        num_per_req = 1
    num_per_req = max(1, min(num_per_req, len(available)))

    # Drop the previous assignment before handing out new ones.
    old_user = get_user(chat_id)
    old_cell = old_user[5] if (old_user and len(old_user) > 5) else ""
    if old_cell:
        try:
            release_number(old_cell)
        except Exception as e:
            logger.warning(f"allocate_numbers: release failed for {chat_id}: {e}")

    picked = random.sample(available, num_per_req)
    country_cc = picked[0][0] if picked else None
    app_name = app_name or next((r[3] for r in (rows or []) if len(r) > 3 and r[3]), "WhatsApp")

    assigned = []
    for _cc, num in picked:
        try:
            if assign_number_to_user(chat_id, num):
                assigned.append(num)
        except Exception as e:
            logger.warning(f"allocate_numbers: assign {num} failed: {e}")
    if not assigned:
        bot.edit_message_text(f"{pe('cross', chr(0x274C))} Could not assign a number, try again.",
                              chat_id, msg_id, parse_mode="HTML")
        return []

    try:
        save_user(chat_id, country_code=country_cc)
        log_user_activity(chat_id, "number_fetched", f"{app_name}/{country_cc}")
    except Exception:
        pass

    _show_number_display(chat_id, msg_id, assigned[0], country_cc, app_name,
                         extra_numbers=assigned if len(assigned) > 1 else None)
    return assigned


def _show_number_display(chat_id, message_id, number, country_key, app_name, extra_numbers=None):
    """Your assigned number(s), styled like the stock screen."""
    country_name = _country_name(country_key)
    flag = _flag_for(country_key)
    svc = app_emoji_html(app_name)
    remove_cc = get_remove_cc(chat_id)

    nums = extra_numbers if extra_numbers else [number]
    if isinstance(nums, str):
        nums = _split_assigned(nums)
    nums = [n for n in nums if n] or [number]

    shown_list = [_strip_cc(n, country_key) if remove_cc else f"+{n}" for n in nums]
    price = resolve_otp_price(number, app_hint=app_name)
    price_txt = (f"<code>{float(price):.4f} $ / OTP</code>"
                 if _positive_price(price) is not None else "<i>not set</i>")

    msg_text = (
        f"{pe('gift', chr(0x1F381))} <b>{html_mod.escape(str(country_name))}</b>"
        f"  <code>{datetime.now().strftime('%H:%M')}</code>\n"
        + "\u2501" * 13 + "\n"
        f"{flag} <b>Country:</b> {html_mod.escape(str(country_name))}\n"
        f"{svc} <b>Service:</b> {html_mod.escape(str(app_name))}\n"
        f"{pe('dollar', chr(0x1F4B5))} <b>Price:</b> {price_txt}\n"
        f"{pe('hourglass', chr(0x23F3))} <b>Status:</b> Waiting for SMS"
    )
    if len(shown_list) > 1:
        msg_text += "\n\n" + f"{pe('phone', chr(0x1F4DE))} <b>All Assigned Numbers:</b>"

    markup = types.InlineKeyboardMarkup(row_width=1)
    for shown in shown_list:
        markup.add(ibtn(shown, copy_text_str=shown, style="primary", icon="file"))
    markup.row(
        ibtn("Country", callback_data=f"usr_app|{app_name}", style="primary", icon="earth"),
        ibtn("Refresh", callback_data=f"chg_local|{app_name}|{country_key}", style="success", icon="refresh"),
    )
    markup.row(ibtn("CC ON" if remove_cc else "Remove CC",
                    callback_data=f"toggle_cc|{app_name}|{country_key}|{number}",
                    style="danger", icon="trash"))
    otp_link = _otp_group_links()[0]
    if otp_link:
        markup.row(ibtn("OTP Group", url=otp_link, style="success", icon="lock"))
    markup.row(ibtn("Back", callback_data="nav_back", style="primary", icon="back"))
    bot.edit_message_text(msg_text, chat_id=chat_id, message_id=message_id,
                            parse_mode="HTML", reply_markup=markup)

def _check_rate_limit(user_id):
    """Returns error string if cooldown/rate-limit blocks the request, else None."""
    if get_setting('rate_limit_enabled') == '1':
        c = get_setting('rate_limit_per_hour')
        try:
            max_per_hour = int(c) if c else 10
        except (TypeError, ValueError):
            max_per_hour = 10
        conn = sqlite3.connect(DB_PATH)
        cu = conn.cursor()
        _hour_cutoff = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        cu.execute("SELECT COUNT(*) FROM user_activity WHERE user_id=? AND action='number_fetched' AND timestamp > ?", (user_id, _hour_cutoff))
        cnt = cu.fetchone()[0]
        conn.close()
        if cnt >= max_per_hour:
            return "\u23F3 Rate limit reached. Try again later."
    if get_setting('cooldown_enabled') != '0':
        cd = get_setting('cooldown')
        try:
            cooldown_s = int(cd) if cd else 60
        except (TypeError, ValueError):
            cooldown_s = 60
        conn = sqlite3.connect(DB_PATH)
        cu = conn.cursor()
        cu.execute("SELECT timestamp FROM user_activity WHERE user_id=? AND action='number_fetched' ORDER BY timestamp DESC LIMIT 1", (user_id,))
        r = cu.fetchone()
        conn.close()
        if r:
            try:
                last = datetime.fromisoformat(r[0])
                elapsed = (datetime.now() - last).total_seconds()
                if elapsed < cooldown_s:
                    return "\u23F3 Cooldown active: wait " + str(int(cooldown_s - elapsed)) + "s."
            except Exception:
                pass
    return None

def fetch_number_logic(chat_id, app_name, country_key, message_id):
    rl_err = _check_rate_limit(chat_id)
    if rl_err:
        bot.edit_message_text(rl_err, chat_id, message_id, parse_mode="HTML")
        return
    numbers = []
    conn = sqlite3.connect(DB_PATH)
    try:
        c = conn.cursor()
        # Only pull numbers from combos belonging to the selected app (all combo indexes)
        c.execute("SELECT numbers FROM combos WHERE country_code=? AND app_name=? ORDER BY combo_index",
                  (country_key, app_name))
        rows = c.fetchall()
        for (nums_json,) in rows:
            try:
                numbers.extend(json.loads(nums_json))
            except Exception:
                pass
    finally:
        conn.close()
    if not rows:
        bot.edit_message_text("\u274c No numbers for this country.", chat_id, message_id, parse_mode="HTML")
        return
    # One shared view of "already gone": assigned cells plus the ever-assigned
    # ledger. The old inline copy compared the raw cell against a digits-only
    # key, so a released number could be handed out again.
    used = _assigned_number_keys()
    available = [n for n in numbers if _num_key(n) not in used]
    if not available:
        bot.edit_message_text("\u274c All numbers currently in use.", chat_id, message_id, parse_mode="HTML")
        return

    # Fixed: Get num_per_request setting and give user that many numbers
    num_per_req = 1
    try:
        npr_setting = get_setting('num_per_request')
        if npr_setting:
            num_per_req = int(npr_setting)
    except:
        num_per_req = 1
    num_per_req = max(1, min(num_per_req, len(available)))  # Clamp to available

    # Release old number(s) before assigning new ones — deletes them from stock entirely
    old_user = get_user(chat_id)
    old_cell = old_user[5] if (old_user and len(old_user) > 5) else ""
    if old_cell:
        release_number(old_cell)

    # Assign num_per_req numbers
    assigned_numbers_pick = random.sample(available, min(num_per_req, len(available)))

    # Assign one by one: assign_number_to_user appends to the cell and writes the
    # ever-assigned ledger. Pre-filling assigned_number first made that append a
    # no-op, so the numbers never reached number_history and could be handed to
    # somebody else later.
    save_user(chat_id, country_code=country_key)
    assigned_numbers = []
    for num in assigned_numbers_pick:
        try:
            if assign_number_to_user(chat_id, num):
                assigned_numbers.append(num)
        except Exception as e:
            logger.warning(f"fetch_number_logic: assign {num} failed: {e}")
    if not assigned_numbers:
        bot.edit_message_text("\u274c Could not assign a number, try again.",
                              chat_id, message_id, parse_mode="HTML")
        return
    assigned = assigned_numbers[0]
    try:
        log_user_activity(chat_id, "number_fetched", f"{app_name}/{country_key}")
    except Exception:
        pass

    # Show all assigned numbers
    if len(assigned_numbers) > 1:
        _show_number_display(chat_id, message_id, assigned, country_key, app_name, extra_numbers=assigned_numbers)
    else:
        _show_number_display(chat_id, message_id, assigned, country_key, app_name)

# ---- 2FA and withdrawal step handlers ----
def process_2fa_code(message):
    try:
        import pyotp
    except ImportError:
        bot.send_message(message.chat.id, "❌ 2FA module not installed. Run: pip install pyotp", parse_mode="HTML")
        return
    secret_key = re.sub(r'[^A-Z2-7=]', '', message.text.upper())
    if len(secret_key) < 8:
        bot.send_message(message.chat.id, "❌ Invalid key. Send again or /cancel.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_2fa_code)
        return
    try:
        totp = pyotp.TOTP(secret_key)
        code = totp.now()
        remaining = 30 - (int(time.time()) % 30)
        text = (f"━━━━━━━━━━━━━━━\n《 🔐 <b>2FA CODE</b> 》\n━━━━━━━━━━━━━━━\n"
                f"🔐 <b>CODE:</b> <code>{code}</code>\n━━━━━━━━━━━━━━━\n"
                f"⏰ EXPIRES IN: <b>{remaining}s</b>")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn(f"COPY: {code}", copy_text_str=code, style="success", icon="copy"))
        markup.add(ibtn("REFRESH", callback_data="2fa_generate", style="primary", icon="refresh"))
        markup.add(ibtn("BACK", callback_data="nav_back", style="danger", icon="back"))
        bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        bot.send_message(message.chat.id, f"❌ Error: {e}", parse_mode="HTML")

def process_opay_phone(message):
    phone = message.text.strip()
    if not re.match(r'^[789]\d{9}$', phone):
        bot.reply_to(message, "❌ Invalid phone. Must be 10 digits starting with 7,8,9.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_opay_phone)
        return
    set_state(message.chat.id, {"withdraw_phone": phone})
    bot.reply_to(message, "📝 Send your full name as registered on Opay:", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_opay_name)

def process_opay_name(message):
    name = message.text.strip()
    if len(name) < 2:
        bot.reply_to(message, "❌ Invalid name.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_opay_name)
        return
    state = user_states.get(message.chat.id, {})
    state["withdraw_name"] = name
    user_states[message.chat.id] = state
    bot.reply_to(message, "💰 Send the amount in USD (e.g., 10.00):", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_opay_amount)

def check_withdrawal_amount(user_id, amount):
    user = get_user(user_id)
    balance = user[10] if user and len(user) > 10 else 0.0
    if amount > balance:
        return f"❌ Insufficient balance. You have ${balance}."
    if amount < get_min_withdrawal():
        return f"❌ Minimum withdrawal is ${get_min_withdrawal():.2f}."
    if amount > get_max_withdrawal():
        return f"❌ Maximum withdrawal is ${get_max_withdrawal():.2f}."
    return None

def process_opay_amount(message):
    try:
        amount = float(message.text.strip())
        if amount <= 0:
            raise ValueError
    except:
        bot.reply_to(message, "❌ Invalid amount.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_opay_amount)
        return
    user_id = message.chat.id
    error = check_withdrawal_amount(user_id, amount)
    if error:
        bot.reply_to(message, error, parse_mode="HTML")
        return
    details = user_states.get(user_id, {})
    req_id = create_withdrawal_request(user_id, amount, "opay", {
        "phone": details.get("withdraw_phone", ""),
        "full_name": details.get("withdraw_name", "")
    })
    bot.reply_to(message, f"✅ Withdrawal request of ${amount:.2f} via Opay submitted for approval.", parse_mode="HTML")
    notify_admin_withdrawal(user_id, amount, "Opay", details, req_id)
    user_states.pop(user_id, None)

def process_usdt_address(message):
    address = message.text.strip()
    if not re.match(r'^0x[a-fA-F0-9]{40}$', address):
        bot.reply_to(message, "❌ Invalid BEP20 address.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_usdt_address)
        return
    set_state(message.chat.id, {"withdraw_address": address})
    bot.reply_to(message, "💰 Send the amount in USD:", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_usdt_amount)

def process_usdt_amount(message):
    try:
        amount = float(message.text.strip())
        if amount <= 0:
            raise ValueError
    except:
        bot.reply_to(message, "❌ Invalid amount.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_usdt_amount)
        return
    user_id = message.chat.id
    error = check_withdrawal_amount(user_id, amount)
    if error:
        bot.reply_to(message, error, parse_mode="HTML")
        return
    address = user_states.get(user_id, {}).get("withdraw_address", "")
    wd_details = {"address": address}
    req_id = create_withdrawal_request(user_id, amount, "usdt", wd_details)
    bot.reply_to(message, f"✅ Withdrawal request of ${amount:.2f} via USDT submitted.", parse_mode="HTML")
    notify_admin_withdrawal(user_id, amount, "USDT", wd_details, req_id)
    user_states.pop(user_id, None)

def process_upi_id(message):
    upi = message.text.strip()
    if '@' not in upi:
        bot.reply_to(message, "❌ Invalid UPI ID.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_upi_id)
        return
    set_state(message.chat.id, {"withdraw_upi": upi})
    bot.reply_to(message, "📝 Send your full name:", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_upi_name)

def process_upi_name(message):
    name = message.text.strip()
    if len(name) < 2:
        bot.reply_to(message, "❌ Invalid name.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_upi_name)
        return
    state = user_states.get(message.chat.id, {})
    state["withdraw_name"] = name
    user_states[message.chat.id] = state
    bot.reply_to(message, "💰 Send the amount in USD:", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_upi_amount)

def process_upi_amount(message):
    try:
        amount = float(message.text.strip())
        if amount <= 0:
            raise ValueError
    except:
        bot.reply_to(message, "❌ Invalid amount.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_upi_amount)
        return
    user_id = message.chat.id
    error = check_withdrawal_amount(user_id, amount)
    if error:
        bot.reply_to(message, error, parse_mode="HTML")
        return
    details = user_states.get(user_id, {})
    req_id = create_withdrawal_request(user_id, amount, "upi", {
        "upi_id": details.get("withdraw_upi", ""),
        "full_name": details.get("withdraw_name", "")
    })
    bot.reply_to(message, f"✅ Withdrawal request of ${amount:.2f} via UPI submitted.", parse_mode="HTML")
    notify_admin_withdrawal(user_id, amount, "UPI", details, req_id)
    user_states.pop(user_id, None)

def process_others_country(message):
    raw = message.text.strip()
    currency = raw.upper() if re.match(r'^[A-Z]{3}$', raw) else None
    if not currency:
        country_map = {"india": "INR", "united states": "USD", "united kingdom": "GBP", "nigeria": "NGN", "europe": "EUR"}
        currency = country_map.get(raw.lower(), "USD")
    set_state(message.chat.id, {"others_currency": currency})
    bot.reply_to(message, "🌍 Currency: {currency}\n\n📝 Send the account holder's full name:", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_others_holder)

def process_others_holder(message):
    name = message.text.strip()
    if len(name) < 2:
        bot.reply_to(message, "❌ Invalid name.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_others_holder)
        return
    state = user_states.get(message.chat.id, {})
    state["others_holder"] = name
    user_states[message.chat.id] = state
    bot.reply_to(message, "🔢 Send the account number:", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_others_account)

def process_others_account(message):
    acc = message.text.strip()
    if len(acc) < 4:
        bot.reply_to(message, "❌ Account number too short.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_others_account)
        return
    state = user_states.get(message.chat.id, {})
    state["others_account"] = acc
    user_states[message.chat.id] = state
    bot.reply_to(message, "🏦 Send the bank name (or /skip):", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_others_bank)

def process_others_bank(message):
    bank = "Not provided" if message.text.lower() == '/skip' else message.text.strip()
    state = user_states.get(message.chat.id, {})
    state["others_bank"] = bank
    user_states[message.chat.id] = state
    bot.reply_to(message, "💰 Send the amount in USD:", parse_mode="HTML")
    bot.register_next_step_handler_by_chat_id(message.chat.id, process_others_amount)

def process_others_amount(message):
    try:
        amount = float(message.text.strip())
        if amount <= 0:
            raise ValueError
    except:
        bot.reply_to(message, "❌ Invalid amount.", parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(message.chat.id, process_others_amount)
        return
    user_id = message.chat.id
    error = check_withdrawal_amount(user_id, amount)
    if error:
        bot.reply_to(message, error, parse_mode="HTML")
        return
    details = user_states.get(user_id, {})
    req_id = create_withdrawal_request(user_id, amount, "others", {
        "currency": details.get("others_currency", "USD"),
        "account_holder": details.get("others_holder", ""),
        "account_number": details.get("others_account", ""),
        "bank_name": details.get("others_bank", "")
    })
    bot.reply_to(message, f"✅ Withdrawal request of ${amount:.2f} via Other submitted.", parse_mode="HTML")
    notify_admin_withdrawal(user_id, amount, "Others", details, req_id)
    user_states.pop(user_id, None)

# =========================== PREDEFINED PANELS (48 PANELS) ===========================
PREDEFINED_PANELS = [
    ("Dream SMS", "http://49.13.121.155"),
    ("Astra SMS", "http://51.161.128.71/ints"),
    ("Bolt", "http://93.190.143.35/ints"),
    ("Choice SMS", "http://51.77.52.79/ints"),
    ("Core SMS", "http://139.99.68.231/ints"),
    ("Emo SMS", "http://139.99.69.196/ints"),
    ("EVS SMS", "http://57.129.107.62/ints"),
    ("FireSMS", "http://54.39.104.241/ints"),
    ("Flex SMS", "http://168.119.13.175/ints"),
    ("Fly SMS", "http://193.70.33.154/ints"),
    ("Flyn SMS", "http://91.232.105.47/ints"),
    ("Gaza IPRN", "http://144.217.71.192/ints"),
    ("Goat SMS", "http://167.114.117.67/ints"),
    ("Green SMS", "http://139.99.9.4/ints"),
    ("Hadi", "http://2.59.169.96/ints"),
    ("Hi SMS", "http://108.165.233.94"),
    ("IMS SMS", "https://imssms.org"),
    ("Ivasms", "wss://ivasms.qzz.io:2087/socket.io/"),
    ("KM SMS", "http://54.36.173.235/ints"),
    ("Konekta", "https://konektapremium.net"),
    ("Lamix", "http://139.99.208.63/ints"),
    ("Link SMS", "http://167.114.117.67/ints"),
    ("Markoitech", "http://51.75.144.178/ints"),
    ("Meteorite", "http://217.23.5.21/ints"),
    ("MSI", "http://145.239.130.45/ints"),
    ("Number Panel", "http://tempnumbers.net"),
    ("Proof SMS", "http://217.182.195.194/ints"),
    ("Proton", "http://109.236.84.81/ints"),
    ("PSCall", "http://pscall.net/ints"),
    ("Purple", "http://85.195.94.50/sms"),
    ("Rexo SMS", "http://51.68.181.141/ints"),
    ("Rez SMS", "http://166.1.2.54/ints"),
    ("Roxy", "http://167.114.209.78/roxy"),
    ("Rsayel", "http://176.9.58.30/ints"),
    ("Seven1tel", "http://94.23.120.156/ints"),
    ("Shark", "http://65.109.111.158/ints"),
    ("Sniper SMS", "http://135.125.222.224/ints"),
    ("Squad SMS", "http://51.77.221.209/ints"),
    ("Star SMS", "http://144.217.182.17/ints"),
    ("Target SMS", "http://51.75.55.16/ints"),
    ("ThirdWave", "https://app.thirdwave.im/api/v1/traffic"),
    ("Time", "https://www.timesms.org"),
    ("Voicegate", "http://139.99.68.183/ints"),
    ("Wolf", "http://213.32.24.208/ints"),
    ("XAP", "http://147.135.212.148/ints"),
    ("Xisora", "https://portal.xisoranetworks.com"),
    ("Zento", "http://54.38.176.48/ints"),
    ("Zone SMS", "http://51.68.39.124/sms"),
    ("Zyron SMS", "http://151.80.19.204/ints"),
]
SPECIAL_PANELS = {"IMS SMS", "Ivasms", "Konekta", "ThirdWave", "Time", "Xisora"}

def _panel_already_added(panel_name):
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT 1 FROM sms_panels WHERE name=?", (panel_name,))
        exists = c.fetchone() is not None
        conn.close()
        return exists
    except Exception:
        return False

# =========================== ADMIN PANEL ===========================
# ======================== GENERIC ADMIN SETTING EDIT ========================
EDITABLE_SETTINGS = {
    # key: (label, validator)  validator: 'int', 'float', 'str'
    'cooldown':         ('Cooldown (seconds)', 'int'),
    'num_per_request':  ('Numbers per request', 'int'),
    'support_link':     ('Support Link', 'str'),
    'watermark':        ('Watermark', 'str'),
    'bot_link':         ('Bot Link', 'str'),
    'referral_reward':  ('Referral Reward ($)', 'float'),
    'referral_otp_threshold': ('Referral OTP Threshold', 'int'),
    'poll_interval':    ('Panel Poll Interval (seconds)', 'float'),
    'min_withdrawal':   ('Min Withdrawal ($)', 'float'),
    'max_withdrawal':   ('Max Withdrawal ($)', 'float'),
    'ngn_rate':         ('USD to NGN Rate', 'float'),
    'cooldown_enabled': ('Cooldown Enabled (1=on, 0=off)', 'int'),
    'rate_limit_enabled': ('Rate Limiting Enabled (1=on, 0=off)', 'int'),
    'default_otp_group': ('Default OTP Group ID', 'str'),
    'otp_card_header': ('OTP Card Header', 'str'),
    'otp_card_lang': ('OTP Card Language Tag', 'str'),
    'traffic_window_minutes': ('Traffic Window (minutes)', 'int'),
    'credit_dedupe': ('Credit Dedupe (1 on / 0 off)', 'int'),
    'credit_dedupe_seconds': ('Duplicate Window (seconds)', 'int'),
    'credit_no_code': ('Pay For SMS Without Code (1 on / 0 off)', 'int'),
    'otp_group_autodelete': ('OTP Group Auto-Delete Seconds (0=never)', 'int'),
    'service_filter_on': ('Service Filter (1 on / 0 off)', 'int'),
    'default_app': ('Default App Name', 'str'),
    'rate_limit_per_hour': ('Rate Limit: Max Numbers/Hour', 'int'),
}

def get_referral_reward():
    try:
        return float(get_setting('referral_reward') or REFERRAL_REWARD)
    except (TypeError, ValueError):
        return REFERRAL_REWARD

def get_referral_threshold():
    try:
        return int(get_setting('referral_otp_threshold') or REFERRAL_OTP_THRESHOLD)
    except (TypeError, ValueError):
        return REFERRAL_OTP_THRESHOLD

def admin_edit_setting_start(call, key):
    chat_id = call.message.chat.id
    msg_id = call.message.message_id
    label, _v = EDITABLE_SETTINGS[key]
    cur = get_setting(key)
    shown = cur if cur not in (None, '') else '(default)'
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Cancel", callback_data="admin_settings", style="danger", icon="back"))
    set_state(chat_id, f"set_any:{key}")
    set_state(call.from_user.id, f"set_any:{key}")
    logger.info(f"Admin settings: editing '{key}' (current: {shown}) — waiting for new value")
    try:
        bot.edit_message_text(
            f"⚙️ <b>EDIT SETTING</b>\n\n"
            f"📌 <b>{label}</b>\n"
            f"💾 Current: <code>{shown}</code>\n\n"
            f"Send the new value:",
            chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        # 'message is not modified' etc - still fine, state is set
        logger.warning(f"admin_edit_setting_start edit: {e}")
    try:
        bot.answer_callback_query(call.id, f"Editing: {label}")
    except Exception:
        pass

def show_admin_panel(chat_id, message_id=None):
    if not is_admin(chat_id):
        return
    data = load_data()
    watermark = data.get("watermark", WATERMARK_DEFAULT)
    panels_count = len(get_all_sms_panels())
    admins_count = len(get_all_admins())
    text = (f"┌─────────────────────┐\n"
            f"│  {pe('star')} <b>ADMIN PANEL</b>  │\n"
            f"└─────────────────────┘\n\n"
            f"{pe('people', '👥')} Users: <code>{len(get_all_users())}</code>\n"
            f"{pe('archive', '📦')} Combos: <code>{len(get_all_combos())}</code>\n"
            f"{pe('phone', '📱')} OTPs Today: <code>{get_dashboard_stats()['otps_today']}</code>\n"
            f"{pe('link', '🔗')} SMS Panels: <code>{panels_count}</code>\n"
            f"{pe('admin', '🛡️')} Admins: <code>{admins_count}</code>\n"
            f"{pe('hourglass', '⏱️')} Uptime: <code>{get_uptime()}</code>\n"
            f"{pe('star', '⭐')} Watermark: <code>{watermark}</code>\n"
            f"━━━━━━━━━━━━━━━")
    markup = get_admin_menu()
    if message_id:
        bot.edit_message_text(text, chat_id, message_id, parse_mode="HTML", reply_markup=markup)
    else:
        bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

# Admin menu sections. The top level stays short: Dashboard / Users /
# Withdrawals up front, then Utility, Panels and Settings open their own
# screens so the flat 13-button list is grouped instead.
ADMIN_MENU_GROUPS = {
    "utility": {
        "title": "UTILITY",
        "icon": "wrench",
        "fallback": "🛠️",
        "buttons": [
            ("Manage Combos", "admin_combos", "list", "primary"),
            ("Manage Numbers", "admin_numbers", "phone", "primary"),
            ("OTP Groups", "admin_otp_groups", "announcement", "primary"),
        ],
    },
    "panels": {
        "title": "PANELS",
        "icon": "link",
        "fallback": "🔗",
        "buttons": [
            ("All Panels", "admin_all_panels", "link", "primary"),
            ("SMS Panels", "admin_sms_panels", "link", "primary"),
            ("Choice SMS", "admin_choice_sms", "link", "primary"),
        ],
    },
    "settings": {
        "title": "SETTINGS",
        "icon": "settings",
        "fallback": "⚙️",
        "buttons": [
            ("Settings", "admin_settings", "settings", "danger"),
            ("Admins", "admin_manage_admins", "admin", "primary"),
            ("Backup / Restore", "admin_backup", "archive", "success"),
        ],
    },
}

def get_admin_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    # Fixed: removed Unicode emoji from text, only premium icon via icon= parameter
    buttons = [
        ibtn("Dashboard", callback_data="admin_dashboard", style="success", icon="stats"),
        ibtn("Users", callback_data="admin_users", style="primary", icon="people"),
        ibtn("Withdrawals", callback_data="admin_withdrawals", style="primary", icon="card"),
        ibtn("Utility", callback_data="admin_grp|utility", style="primary", icon="wrench"),
        ibtn("Panels", callback_data="admin_grp|panels", style="primary", icon="link"),
        ibtn("Settings", callback_data="admin_grp|settings", style="danger", icon="settings"),
        ibtn("Leave", callback_data="nav_back", style="danger", icon="back")
    ]
    for i in range(0, len(buttons), 2):
        if i+1 < len(buttons):
            markup.row(buttons[i], buttons[i+1])
        else:
            markup.row(buttons[i])
    return markup

# ---- Admin callbacks ----
def handle_admin_callback(call, data, chat_id, msg_id):
    # If a new user joined recently, pop a notification alert on this button press
    try:
        ji = _pop_join_alert()
        if ji:
            juid, jdisp = ji
            try:
                bot.answer_callback_query(call.id, "\U0001F195 NEW USER: " + jdisp + " (ID: " + str(juid) + ")", show_alert=True)
            except Exception:
                pass
    except Exception:
        pass
    # Grouped admin menu: each section opens its own screen, Back returns
    # to the main panel. Unknown sections fall back to the main panel.
    if data.startswith("admin_grp|"):
        key = data.split("|", 1)[1]
        group = ADMIN_MENU_GROUPS.get(key)
        if not group:
            show_admin_panel(chat_id, msg_id)
            return
        markup = types.InlineKeyboardMarkup(row_width=2)
        for label, cb, icon, style in group["buttons"]:
            markup.add(ibtn(label, callback_data=cb, style=style, icon=icon))
        markup.add(ibtn("Back", callback_data="admin_panel", style="danger", icon="back"))
        heading = (f"{pe(group['icon'], group['fallback'])} <b>{group['title']}</b>\n"
                   f"Pick an option:")
        bot.edit_message_text(heading, chat_id, msg_id, parse_mode="HTML",
                              reply_markup=markup)
        return

    if data == "admin_dashboard":
        stats = get_dashboard_stats()
        rows, p_total = get_otp_panel_summary()
        top_panel = stats.get('top_panel')
        top_line = ""
        if top_panel:
            top_n = rows[0][1] if rows else 0
            top_line = (f"\u2022 Top Panel: <b>{html_mod.escape(str(top_panel))}</b> "
                        f"\u2014 {top_n} OTPs\n")
        text = (f"{pe('stats', '📊')} <b>DASHBOARD</b>\n"
                + "\u2501" * 19 + "\n"
                f"{pe('people', '👥')} <b>USERS</b>\n"
                f"\u2022 Active (24h): <b>{stats['active_users_24h']}</b>\n"
                f"\u2022 Total Users: <b>{stats['total_users']}</b>\n"
                f"\u2022 Banned: <b>{stats['banned_users']}</b>\n"
                + "\u2501" * 19 + "\n"
                f"{pe('phone', '📱')} <b>TRAFFIC</b>\n"
                f"\u2022 Total OTPs: <b>{stats['total_otps']}</b>\n"
                f"\u2022 Today: <b>{stats['otps_today']}</b>\n"
                f"\u2022 Unmatched OTPs (no user matched): <b>{stats.get('unmatched_otps', 0)}</b>\n"
                f"\u2022 Credited to: <b>Admin (Unmatched)</b>\n"
                + "\u2501" * 19 + "\n"
                f"{pe('link', '🔗')} <b>PANELS</b>\n"
                f"\u2022 Active Panels: <b>{stats.get('panel_count', 0)}</b>\n"
                f"{top_line}"
                + "\u2501" * 19 + "\n"
                f"{pe('card', '💳')} <b>PAYOUTS</b>\n"
                f"\u2022 Total Payouts: <b>${get_total_payouts():,.2f}</b>\n"
                f"\u2022 Pending Withdrawals: <b>{get_pending_withdrawals_count()}</b>\n"
                f"{pe('hourglass', '⏱️')} <b>Uptime:</b> {get_uptime()}\n"
                + "\u2501" * 19)
        if rows:
            text += f"\n{pe('chart_up', '📈')} <b>PANEL BREAKDOWN</b>\n"
            for p, total, today, _f, _l in rows[:6]:
                pct = (total / p_total * 100.0) if p_total else 0.0
                grade = traffic_grade(pct)
                text += (f"\u2022 {html_mod.escape(str(p))}: <b>{total}</b> "
                         f"({format(pct, '.0f')}%) \u2022 today <b>{today or 0}</b> "
                         f"\u2022 {grade_emoji(grade)} {grade}\n")
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("Refresh", callback_data="admin_dashboard", style="success", icon="refresh"))
        markup.add(ibtn("OTP Logs", callback_data="admin_otp_logs", style="success", icon="list"))
        markup.add(ibtn("Withdrawals", callback_data="admin_withdrawals", style="primary", icon="card"))
        markup.add(ibtn("Back", callback_data="nav_back", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_otp_logs":
        rows, p_total = get_otp_panel_summary()
        text = (f"{pe('list', '🗂')} <b>OTP LOGS BY PANEL</b>\n"
                f"\u2501" * 19 + "\n"
                f"{pe('phone', '📱')} Total OTPs: <b>{p_total}</b>\n"
                f"{pe('link', '🔗')} Panels: <b>{len(rows)}</b>\n\n")
        if not rows:
            text += "No OTPs received yet."
        else:
            text += f"{pe('info_bw', 'ℹ')} Tap a panel for day-by-day detail.\n\n"
            for p, total, today, first_ts, last_ts in rows[:12]:
                pct = (total / p_total * 100.0) if p_total else 0.0
                grade = traffic_grade(pct)
                text += (f"{pe('link', '🔗')} <b>{html_mod.escape(str(p))}</b>\n"
                         f"    \u2022 Total OTPs: <b>{total}</b>  ({format(pct, '.0f')}% of all)\n"
                         f"    \u2022 Today: <b>{today or 0}</b>\n"
                         f"    \u2022 First: <code>{html_mod.escape(str(first_ts or 'n/a'))}</code>\n"
                         f"    \u2022 Last:  <code>{html_mod.escape(str(last_ts or 'n/a'))}</code>\n"
                         f"    \u2022 Grade: {grade_emoji(grade)} {grade}\n")
        markup = types.InlineKeyboardMarkup(row_width=1)
        for p, total, _t, _f, _l in rows[:12]:
            markup.add(ibtn(f"{p} \u2014 {total}", callback_data="admin_otp_panel|" + str(p),
                            style="primary", icon="list"))
        markup.add(ibtn("Refresh", callback_data="admin_otp_logs", style="success", icon="refresh"))
        markup.add(ibtn("Back", callback_data="nav_back", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_otp_panel|"):
        panel = data.split("|", 1)[1]
        days = get_panel_day_detail(panel)
        recent = get_panel_recent_otps(panel, 15)
        total = sum(d[1] or 0 for d in days)
        text = (f"{pe('link', '🔗')} <b>{html_mod.escape(panel)}</b>\n"
                f"\u2501" * 19 + "\n"
                f"{pe('phone', '📱')} Total OTPs: <b>{total}</b>\n"
                f"{pe('calendar', '📅')} Active days: <b>{len(days)}</b>\n\n"
                f"{pe('chart_up', '📈')} <b>BY DAY</b>\n")
        if not days:
            text += "No records.\n"
        else:
            for day, cnt, first_ts, last_ts in days[:14]:
                f_t = (str(first_ts or "").split(" ")[-1]) or "--:--"
                l_t = (str(last_ts or "").split(" ")[-1]) or "--:--"
                text += (f"{pe('calendar', '📅')} <code>{html_mod.escape(str(day))}</code> "
                         f"\u2014 <b>{cnt}</b> OTPs\n"
                         f"    \u2022 First OTP: <code>{html_mod.escape(f_t)}</code>\n"
                         f"    \u2022 Last OTP:  <code>{html_mod.escape(l_t)}</code>\n")
        if recent:
            text += f"\n{pe('info_bw', 'ℹ')} <b>RECENT OTPs</b>\n"
            for ts, num, otp, svc, ctry in recent[:15]:
                t = (str(ts or "").split(" ")[-1]) or "--:--"
                text += (f"{pe('hourglass', '⏱️')} <code>{html_mod.escape(t)}</code> "
                         f"| {html_mod.escape(str(svc or 'svc'))} "
                         f"| {country_flag(ctry)} {html_mod.escape(str(num or ''))}\n")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Back", callback_data="nav_back", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    # Upload entry point: folder → .txt file → numbers.
    if data in ("admin_upload", "admin_add_combo_txt"):
        show_upload_home(chat_id, msg_id)
        return

    if data == "admin_combos":
        combos = get_all_combos()
        folders = list_folders()
        markup = types.InlineKeyboardMarkup(row_width=1)
        grand_total = 0
        for fname, _cnt in folders:
            info = get_folder_summary(fname)
            grand_total += info["total"]
            flags = " ".join(_flag_for(cc) for cc in info["countries"][:4])
            markup.add(ibtn(f"{fname} ({info['total']}) {flags}",
                            callback_data=f"admin_folder|{_folder_callback_key(fname)}",
                            style="success", icon="file"))
        for cc, ci, app_name in combos:
            nums = get_combo(cc, ci)
            if not nums:
                continue
            grand_total += len(nums)
            iso = COUNTRY_CODES.get(cc, (cc, "UN"))[1]
            name = COUNTRY_CODES.get(cc, (cc, "UN"))[0]
            app_icon = app_emoji_html(app_name)
            markup.add(ibtn(f"{name} ({app_icon} {app_name})", callback_data=f"admin_view_combo|{cc}|{ci}",
                            style="primary", icon_id=flag_icon_id(iso)))
        markup.add(ibtn("\U0001F4E4 Upload Number", callback_data="admin_upload",
                        style="success", icon="upload"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="danger", icon="back"))
        bot.edit_message_text(
            f"{pe('archive', chr(0x1F4C2))} <b>COMBO MANAGEMENT</b>\n"
            + "\u2501" * 19 + "\n"
            f"{pe('stats', chr(0x1F4CA))} Folders: <b>{len(folders)}</b>  \u00b7  "
            f"Combos: <b>{len(combos)}</b>  \u00b7  Numbers: <b>{grand_total}</b>\n\n"
            "Tap \U0001F4E4 Upload Number to add a folder and put .txt files in it.",
            chat_id=chat_id, message_id=msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_folder|"):
        _fkey = data.split("|", 1)[1]
        _scope = resolve_stock_scope(_fkey)
        if not _scope or _scope[0] != "folder":
            bot.answer_callback_query(call.id, "\u274c Folder not found.", show_alert=True)
            return
        _fname = _scope[1]
        _info = get_folder_summary(_fname)
        if not _info["total"]:
            bot.answer_callback_query(call.id, "\u274c Folder is empty.", show_alert=True)
            handle_admin_callback(call, "admin_combos", chat_id, msg_id)
            return
        _lines = [f"{pe('archive', chr(0x1F4C2))} <b>{html_mod.escape(_fname)}</b>",
                  "\u2501" * 19,
                  f"{pe('stats', chr(0x1F4CA))} <b>Numbers:</b> {_info['total']}",
                  f"{pe('earth', chr(0x1F30D))} <b>Countries:</b> {len(_info['countries'])}"]
        for _row in _info["rows"]:
            _lines.append(f"  {_flag_for(_row[0])} {html_mod.escape(str(_country_name(_row[0])))} "
                          f"\u2014 {len(_row[2])}")
        _mk = types.InlineKeyboardMarkup(row_width=1)
        _mk.add(ibtn("\U0001F4C4 Manage files", callback_data=f"admin_folder_files|{_fkey}",
                     style="primary", icon="file"))
        _mk.add(ibtn("View Stock", callback_data=f"stock_get|{_fkey}", style="success", icon="eye"))
        _mk.add(ibtn("Delete Folder", callback_data=f"admin_del_folder|{_fkey}", style="danger", icon="trash"))
        _mk.add(ibtn("Back", callback_data="admin_combos", style="primary", icon="back"))
        bot.edit_message_text("\n".join(_lines), chat_id=chat_id, message_id=msg_id,
                                parse_mode="HTML", reply_markup=_mk)
        return

    if data.startswith("admin_folder_files|"):
        _scope = resolve_stock_scope(data.split("|", 1)[1])
        if not _scope or _scope[0] != "folder":
            bot.answer_callback_query(call.id, "\u274c Folder not found.", show_alert=True)
            return
        show_folder_files(chat_id, msg_id, _scope[1])
        return

    if data.startswith("admin_del_folder|"):
        _scope = resolve_stock_scope(data.split("|", 1)[1])
        if not _scope or _scope[0] != "folder":
            bot.answer_callback_query(call.id, "\u274c Folder not found.", show_alert=True)
            return
        _removed = delete_folder(_scope[1])
        bot.answer_callback_query(call.id, f"\u2705 Folder deleted ({_removed} numbers).", show_alert=True)
        handle_admin_callback(call, "admin_combos", chat_id, msg_id)
        return

    if data == "admin_add_combo_txt":
        show_upload_home(chat_id, msg_id)
        return

    if data.startswith("admin_view_combo|"):
        _, cc, ci = data.split("|")
        ci = int(ci)
        nums = get_combo(cc, ci)
        iso = COUNTRY_CODES.get(cc, (cc, "UN"))[1]
        flag_html = flag_emoji_html(iso)
        name = COUNTRY_CODES.get(cc, (cc, "UN"))[0]
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT app_name FROM combos WHERE country_code=? AND combo_index=?", (cc, ci))
        row = c.fetchone()
        app_name = row[0] if row else "WhatsApp"
        conn.close()
        app_icon = app_emoji_html(app_name)
        text = f"📞 <b>{flag_html} {name} ({app_icon} {app_name})</b>\nTotal: {len(nums)}\n\n"
        for i, n in enumerate(nums[:20], 1):
            text += f"{i}. {n}\n"
        if len(nums) > 20:
            text += f"... and {len(nums)-20} more"
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Delete Combo", callback_data=f"admin_del_combo|{cc}|{ci}", style="danger", icon="trash"))
        markup.add(ibtn("Back", callback_data="admin_combos", style="primary", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_del_combo|"):
        _, cc, ci = data.split("|")
        ci = int(ci)
        delete_combo(cc, ci)
        bot.answer_callback_query(call.id, "✅ Combo deleted!", show_alert=True)
        handle_admin_callback(call, "admin_combos", chat_id, msg_id)
        return

    if data == "admin_numbers":
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("Add Numbers Manually", callback_data="admin_add_nums", style="success", icon="plus"))
        markup.add(ibtn("View All Numbers", callback_data="admin_view_all_nums", style="primary", icon="eye"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="danger", icon="back"))
        bot.edit_message_text("📞 <b>Manage Numbers</b>", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_add_nums":
        set_state(chat_id, "add_nums_country")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_numbers", style="danger", icon="back"))
        bot.edit_message_text("📞 <b>Add Numbers Manually</b>\n\nSend the country code (e.g., 1, 44):", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_view_all_nums":
        combos = get_all_combos()
        if not combos:
            bot.answer_callback_query(call.id, "No combos.", show_alert=True)
            return
        text = "📞 <b>All Numbers</b>\n\n"
        total = 0
        for cc, ci, app_name in combos:
            nums = get_combo(cc, ci)
            total += len(nums)
            iso = COUNTRY_CODES.get(cc, (cc, "UN"))[1]
            flag_html = flag_emoji_html(iso)
            name = COUNTRY_CODES.get(cc, (cc, "UN"))[0]
            app_icon = app_emoji_html(app_name)
            text += f"{flag_html} {name} ({app_icon} {app_name}) (Combo {ci}): {len(nums)}\n"
        text += f"\n📊 Total: {total}"
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Back", callback_data="admin_numbers", style="primary", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_otp_groups":
        groups = json.loads(get_setting('otp_groups') or '[]')
        text = "📢 <b>OTP Groups</b>\n\n"
        if not groups:
            text += "No groups configured."
        else:
            for i, g in enumerate(groups, 1):
                text += f"{i}. <code>{g}</code>\n"
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("Add Group", callback_data="admin_add_otp_group", style="success", icon="plus"))
        markup.add(ibtn("Remove Group", callback_data="admin_remove_otp_group", style="danger", icon="minus"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="primary", icon="back"))
        try:
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            if "message is not modified" not in str(e).lower():
                logger.error(f"OTP groups edit error: {e}")
        return

    if data == "admin_add_otp_group":
        set_state(chat_id, "add_otp_group")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_otp_groups", style="danger", icon="back"))
        bot.edit_message_text("Send the group chat ID (e.g., -1004435037471):", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_remove_otp_group":
        groups = json.loads(get_setting('otp_groups') or '[]')
        if not groups:
            bot.answer_callback_query(call.id, "No groups.", show_alert=True)
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for g in groups:
            markup.add(ibtn(str(g), callback_data=f"admin_remove_otp_group_do|{g}", style="danger", icon="cross"))
        markup.add(ibtn("Back", callback_data="admin_otp_groups", style="primary", icon="back"))
        bot.edit_message_text("Select group to remove:", chat_id, msg_id, reply_markup=markup)
        return

    if data.startswith("admin_remove_otp_group_do|"):
        g = data.split("|", 1)[1]
        groups = json.loads(get_setting('otp_groups') or '[]')
        groups = [x for x in groups if str(x) != str(g)]
        set_setting('otp_groups', json.dumps(groups))
        bot.answer_callback_query(call.id, "✅ Removed.", show_alert=True)
        handle_admin_callback(call, "admin_otp_groups", chat_id, msg_id)
        return

    if data == "admin_users":
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("List Users", callback_data="admin_list_users", style="primary", icon="people"))
        markup.add(ibtn("Ban/Unban", callback_data="admin_ban_unban", style="danger", icon="ban"))
        markup.add(ibtn("Manage Balance", callback_data="admin_manage_balance", style="success", icon="wallet"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="primary", icon="back"))
        bot.edit_message_text("👥 <b>User Management</b>", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_list_users"):
        # Support pagination: admin_list_users or admin_list_users|PAGE
        page = 0
        if "|" in data:
            try:
                page = int(data.split("|")[1])
            except (ValueError, IndexError):
                page = 0
        users = get_all_users()
        per_page = 8
        total = len(users)
        total_pages = max(1, (total + per_page - 1) // per_page)
        if page >= total_pages:
            page = total_pages - 1
        if page < 0:
            page = 0
        start = page * per_page
        end = start + per_page
        page_users = users[start:end]
        # FIXED: Fetch user names from DB instead of bot.get_chat() (avoids rate limits and errors)
        user_names = {}
        for uid in page_users:
            try:
                u = get_user(uid)
                if u:
                    fname = u[2] or ""
                    uname_db = u[1] or ""
                    user_names[uid] = fname if fname else (f"@{uname_db}" if uname_db else "User")
                else:
                    user_names[uid] = "User"
            except Exception:
                user_names[uid] = "User"
        text = pe("people", "👥") + f" <b>Users</b> ({total} total)\n"
        text += "━━━━━━━━━━━━━━━━━━━━━\n"
        if not users:
            text += "No users yet."
        else:
            text += f"Page {page+1}/{total_pages}\n\n"
            for i, uid in enumerate(page_users, start + 1):
                name = html_mod.escape(str(user_names.get(uid, "User")))
                text += f"<b>{i}.</b> <code>{uid}</code> — {name}\n"
        markup = types.InlineKeyboardMarkup(row_width=2)
        nav_row = []
        if page > 0:
            nav_row.append(ibtn("Prev", callback_data=f"admin_list_users|{page-1}", style="primary", icon="back"))
        if page < total_pages - 1:
            nav_row.append(ibtn("Next", callback_data=f"admin_list_users|{page+1}", style="primary", icon="strelka_right"))
        if nav_row:
            markup.add(*nav_row)
        # Add clickable user buttons
        for uid in page_users:
            name = html_mod.escape(str(user_names.get(uid, "User")))
            markup.add(ibtn(name + f" ({uid})", callback_data=f"admin_user_detail|{uid}", style="primary", icon="profile"))
        markup.add(ibtn("Back", callback_data="admin_users", style="primary", icon="back"))
        try:
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            logger.warning(f"admin_list_users edit failed: {e}")
            bot.answer_callback_query(call.id, "Error loading users")
        return

    if data.startswith("admin_user_detail"):
        try:
            uid = int(data.split("|")[1])
        except (ValueError, IndexError):
            bot.answer_callback_query(call.id, "Invalid user")
            return
        user = get_user(uid)
        if not user:
            bot.answer_callback_query(call.id, "User not found")
            return
        try:
            # Extract fields safely
            username = user[1] or ""
            first_name = user[2] or ""
            country_code = str(user[4] or "N/A")
            assigned_number = str(user[5] or "None")
            is_banned = "Yes" if user[6] else "No"
            join_date = str(user[8] or "N/A")
            last_active = str(user[9] or "N/A")
            balance = user[10] if user[10] is not None else 0.0
            otp_count = get_otp_count_for_user(uid)
            # HTML-escape all user-provided text
            display_name = html_mod.escape(first_name if first_name else (f"@{username}" if username else str(uid)))
            username_display = html_mod.escape(f"@{username}") if username else "N/A"
            assigned_number_safe = html_mod.escape(assigned_number)
            # Build user info text (stay under 4096 chars)
            text = (
                f"{pe('profile', '👤')} <b>User Detail</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"ID: <code>{uid}</code>\n"
                f"Name: {display_name}\n"
                f"Username: {username_display}\n"
                f"Country: {country_flag(country_code)} {html_mod.escape(str(country_code))}\n"
                f"Number: <code>{assigned_number_safe}</code>\n"
                f"Balance: ${balance:.2f}\n"
                f"OTPs: {otp_count} | Banned: {is_banned}\n"
                f"Joined: {html_mod.escape(join_date)}\n"
                f"Active: {html_mod.escape(last_active)}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
            )
            # Activity logs (max 8 to stay within char limit)
            activity = get_user_activity_logs(uid, limit=8)
            if activity:
                text += "<b>Recent Activity:</b>\n"
                for action, details, ts in activity:
                    action_safe = html_mod.escape(str(action))
                    detail_short = ""
                    if details:
                        detail_short = str(details)[:40]
                        detail_short = html_mod.escape(detail_short)
                    ts_safe = html_mod.escape(str(ts))
                    line = f"  {ts_safe} - <b>{action_safe}</b>"
                    if detail_short:
                        line += f" ({detail_short})"
                    # Check total message length
                    if len(text) + len(line) + 100 > 3900:
                        text += "  ... (more logs omitted)\n"
                        break
                    text += line + "\n"
            else:
                text += "No activity logs.\n"
            # OTP logs (max 5)
            otp_logs = get_user_otp_logs(uid, limit=5)
            if otp_logs:
                text += "\n<b>Recent OTPs:</b>\n"
                for ts, number, otp_code, service in otp_logs:
                    otp_line = f"  {html_mod.escape(str(ts))} - {html_mod.escape(str(service or 'Unknown'))} - <code>{html_mod.escape(str(otp_code))}</code>\n"
                    if len(text) + len(otp_line) + 100 > 3900:
                        text += "  ... (more OTPs omitted)\n"
                        break
                    text += otp_line
            # Final length guard
            if len(text) > 4000:
                text = text[:3950] + "\n...\n(truncated)"
        except Exception as e:
            logger.error(f"admin_user_detail build error: {e}")
            text = f"User <code>{uid}</code> - error loading details"
        # Action buttons
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("\U0001F4E8 Message User", callback_data=f"admin_msg_user|{uid}", style="primary", icon="chat"))
        markup.add(
            ibtn("Add Balance", callback_data=f"admin_quick_add_bal|{uid}", style="success", icon="plus"),
            ibtn("Deduct", callback_data=f"admin_quick_deduct|{uid}", style="danger", icon="minus"),
        )
        if user[6]:
            markup.add(ibtn("Unban", callback_data=f"admin_quick_unban|{uid}", style="success", icon="checkmark"))
        else:
            markup.add(ibtn("Ban", callback_data=f"admin_quick_ban|{uid}", style="danger", icon="ban"))
        markup.add(ibtn("Remove User", callback_data=f"admin_quick_remove|{uid}", style="danger", icon="trash"))
        markup.add(ibtn("Back to Users", callback_data="admin_list_users", style="primary", icon="back"))
        try:
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            logger.warning(f"admin_user_detail edit failed: {e}")
            # Fallback: send as new message
            try:
                bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)
            except Exception:
                bot.answer_callback_query(call.id, "Error displaying user detail")
        bot.answer_callback_query(call.id)
        return

    if data.startswith("admin_quick_add_bal"):
        try:
            uid = int(data.split("|")[1])
            set_state(chat_id, f"admin_add_bal_to|{uid}")
            markup = types.InlineKeyboardMarkup()
            markup.add(ibtn(pe("back", "⬅") + " Cancel", callback_data=f"admin_user_detail|{uid}", style="danger", icon="back"))
            bot.edit_message_text(
                f"{pe('plus', '➕')} Send amount to add to <code>{uid}</code>:", 
                chat_id, msg_id, parse_mode="HTML", reply_markup=markup
            )
        except (ValueError, IndexError):
            pass
        return

    if data.startswith("admin_quick_deduct"):
        try:
            uid = int(data.split("|")[1])
            set_state(chat_id, f"admin_deduct_from|{uid}")
            markup = types.InlineKeyboardMarkup()
            markup.add(ibtn(pe("back", "⬅") + " Cancel", callback_data=f"admin_user_detail|{uid}", style="danger", icon="back"))
            bot.edit_message_text(
                f"{pe('minus', '➖')} Send amount to deduct from <code>{uid}</code>:", 
                chat_id, msg_id, parse_mode="HTML", reply_markup=markup
            )
        except (ValueError, IndexError):
            pass
        return

    if data.startswith("admin_quick_ban"):
        try:
            uid = int(data.split("|")[1])
            ban_user(uid)
            bot.answer_callback_query(call.id, f"User {uid} banned!")
            # Refresh detail view
            data = f"admin_user_detail|{uid}"
        except (ValueError, IndexError):
            pass
        # Fall through to refresh detail view

    if data.startswith("admin_quick_unban"):
        try:
            uid = int(data.split("|")[1])
            unban_user(uid)
            bot.answer_callback_query(call.id, f"User {uid} unbanned!")
            data = f"admin_user_detail|{uid}"
        except (ValueError, IndexError):
            pass

    if data.startswith("admin_quick_remove|"):
        try:
            uid = int(data.split("|")[1])
            if remove_user_access(uid, call.from_user.id):
                bot.answer_callback_query(call.id, f"User {uid} removed!", show_alert=True)
            else:
                bot.answer_callback_query(call.id, "Cannot remove an admin.", show_alert=True)
        except (ValueError, IndexError):
            bot.answer_callback_query(call.id, "Invalid user ID.", show_alert=True)
        return

    if data == "admin_ban_unban":
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("Ban User", callback_data="admin_ban_user", style="danger", icon="ban"))
        markup.add(ibtn("Unban User", callback_data="admin_unban_user", style="success", icon="checkmark"))
        markup.add(ibtn("Back", callback_data="admin_users", style="primary", icon="back"))
        bot.edit_message_text("🚫 <b>Ban / Unban</b>", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_ban_user":
        set_state(chat_id, "ban_user")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_ban_unban", style="danger", icon="back"))
        bot.edit_message_text("Send the user ID to ban:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_unban_user":
        set_state(chat_id, "unban_user")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_ban_unban", style="danger", icon="back"))
        bot.edit_message_text("Send the user ID to unban:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_manage_balance":
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("Add Balance", callback_data="admin_add_balance", style="success", icon="plus"))
        markup.add(ibtn("Deduct Balance", callback_data="admin_deduct_balance", style="danger", icon="minus"))
        markup.add(ibtn("Back", callback_data="admin_users", style="primary", icon="back"))
        bot.edit_message_text("💰 <b>Manage Balance</b>", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_add_balance":
        set_state(chat_id, "add_balance")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_manage_balance", style="danger", icon="back"))
        bot.edit_message_text("Send <b>user_id</b> and <b>amount</b> (space separated):\nExample: 123456 10", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_deduct_balance":
        set_state(chat_id, "deduct_balance")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_manage_balance", style="danger", icon="back"))
        bot.edit_message_text("Send <b>user_id</b> and <b>amount</b> to deduct:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_withdrawals":
        pending = get_pending_withdrawals()
        text = "💳 <b>Pending Withdrawals</b>\n━━━━━━━━━━━━━━━━━━━━━\n"
        if not pending:
            text += "No pending requests."
        else:
            for w in pending:
                req_id, uid, amount, method, ts = w
                text += f"ID: {req_id[:6]}\nUser: <code>{uid}</code>\n${amount:.2f} | {method}\n{ts}\n───────────\n"
            text += f"\nTotal: {len(pending)}"
        markup = types.InlineKeyboardMarkup(row_width=2)
        if pending:
            markup.add(ibtn("Approve", callback_data="admin_approve_withdrawal", style="success", icon="checkmark"))
            markup.add(ibtn("Reject", callback_data="admin_reject_withdrawal", style="danger", icon="cross"))
        markup.add(ibtn("Refresh", callback_data="admin_withdrawals", style="primary", icon="refresh"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_approve_withdrawal":
        pending = get_pending_withdrawals()
        if not pending:
            bot.answer_callback_query(call.id, "No pending.", show_alert=True)
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for req_id, uid, amount, method, _ in pending:
            markup.add(ibtn(f"{uid} - ${amount:.2f} ({method})", callback_data=f"admin_approve_wd|{req_id}", style="success", icon="checkmark"))
        markup.add(ibtn("Back", callback_data="admin_withdrawals", style="primary", icon="back"))
        bot.edit_message_text("Select withdrawal to approve:", chat_id, msg_id, reply_markup=markup)
        return

    # --- Direct Approve/Reject buttons on the withdrawal notification ---
    if data.startswith("wd_approve|"):
        req_id = data.split("|")[1]
        success, result = approve_withdrawal(req_id, chat_id, "Approved")
        if success:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT user_id, amount FROM withdrawal_requests WHERE id=?", (req_id,))
            row = c.fetchone()
            conn.close()
            if row:
                try:
                    amt_str = f"${row[1]:.2f}"
                    bot.send_message(row[0], pe('checkmark', "\u2705") + " <b>Withdrawal Approved</b>\n" + amt_str + " has been processed.", parse_mode="HTML")
                except Exception:
                    pass
            bot.answer_callback_query(call.id, "\u2705 Withdrawal approved", show_alert=True)
            try:
                bot.edit_message_text(
                    f"\u2705 <b>WITHDRAWAL APPROVED</b>\nRequest <code>{req_id}</code> was approved.",
                    chat_id, msg_id, parse_mode="HTML")
            except Exception:
                pass
        else:
            bot.answer_callback_query(call.id, f"\u274c {result}", show_alert=True)
        return

    if data.startswith("wd_reject|"):
        req_id = data.split("|")[1]
        success, result = reject_withdrawal(req_id, chat_id, "Rejected by admin")
        if success:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT user_id, amount FROM withdrawal_requests WHERE id=?", (req_id,))
            row = c.fetchone()
            conn.close()
            if row:
                try:
                    amt_str2 = f"${row[1]:.2f}"
                    bot.send_message(row[0], pe('cross', "\u274c") + " <b>Withdrawal Rejected</b>\nYour withdrawal request of " + amt_str2 + " was rejected. Your balance was not deducted.", parse_mode="HTML")
                except Exception:
                    pass
            bot.answer_callback_query(call.id, "\u274c Withdrawal rejected", show_alert=True)
            try:
                bot.edit_message_text(
                    f"\u274c <b>WITHDRAWAL REJECTED</b>\nRequest <code>{req_id}</code> was rejected.",
                    chat_id, msg_id, parse_mode="HTML")
            except Exception:
                pass
        else:
            bot.answer_callback_query(call.id, f"\u274c {result}", show_alert=True)
        return

    if data.startswith("admin_approve_wd|"):
        req_id = data.split("|")[1]
        success, result = approve_withdrawal(req_id, chat_id, "Approved")
        if success:
            bot.answer_callback_query(call.id, f"✅ Approved. New balance: ${result}", show_alert=True)
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT user_id, amount FROM withdrawal_requests WHERE id=?", (req_id,))
            row = c.fetchone()
            conn.close()
            if row:
                try:
                    amt_str = f"${row[1]:.2f}"
                    bot.send_message(row[0], pe('checkmark', "\u2705") + " <b>Withdrawal Approved</b>\n" + amt_str + " has been processed.", parse_mode="HTML")
                except:
                    pass
        else:
            bot.answer_callback_query(call.id, f"❌ {result}", show_alert=True)
        handle_admin_callback(call, "admin_withdrawals", chat_id, msg_id)
        return

    if data == "admin_reject_withdrawal":
        pending = get_pending_withdrawals()
        if not pending:
            bot.answer_callback_query(call.id, "No pending.", show_alert=True)
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for req_id, uid, amount, method, _ in pending:
            markup.add(ibtn(f"{uid} - ${amount:.2f} ({method})", callback_data=f"admin_reject_wd|{req_id}", style="danger", icon="cross"))
        markup.add(ibtn("Back", callback_data="admin_withdrawals", style="primary", icon="back"))
        bot.edit_message_text("Select withdrawal to reject:", chat_id, msg_id, reply_markup=markup)
        return

    if data.startswith("admin_reject_wd|"):
        req_id = data.split("|")[1]
        # Keyed by the admin who opened the prompt: handle_admin_callback has
        # no user_id parameter, and admin_reject_reason_step pops by
        # message.from_user.id. Same person, so the key must match.
        _admin_uid = getattr(getattr(call, "from_user", None), "id", None)
        if _admin_uid is None:
            bot.answer_callback_query(call.id, "❌ Admin identity unavailable", show_alert=True)
            return
        _PENDING_REJECT[_admin_uid] = req_id
        try:
            bot.clear_step_handler_by_chat_id(chat_id)
        except Exception:
            pass
        bot.edit_message_text("📝 Enter reason for rejection (or /skip):", chat_id, msg_id, parse_mode="HTML")
        bot.register_next_step_handler_by_chat_id(chat_id, admin_reject_reason_step)
        return


    if data == "admin_add_traffic_rate":
        user_states.pop(chat_id, None)
        set_state(chat_id, "add_traffic_rate")
        rates = []
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT name, rate_pct FROM traffic_rates ORDER BY rate_pct DESC LIMIT 10")
            rates = c.fetchall()
            conn.close()
        except Exception:
            pass
        text = "\U0001F4CA <b>Manage Traffic Rates</b>\n\n<b>Add:</b> send <code>app|country|rate%</code>\nExample: <code>1xBet|NG|15</code>\n\n"
        markup = types.InlineKeyboardMarkup()
        if rates:
            text += "<b>Current rates (tap to delete):</b>\n"
            for name, pct in rates:
                parts = name.split("|", 1)
                a = parts[0]
                co = parts[1] if len(parts) > 1 else ""
                text += f"  \u2022 {a} ({co}) \u2014 {pct}%\n"
                markup.add(ibtn(f"\u274C Delete {a} ({co}) \u2014 {pct}%", callback_data=f"admin_del_traffic|{name}", style="danger", icon="cross"))
        else:
            text += "No rates set yet."
        markup.add(ibtn("Back", callback_data="admin_panel", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_del_traffic|"):
        name = data.split("|", 1)[1]
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("DELETE FROM traffic_rates WHERE kind='app_country' AND name=?", (name,))
            conn.commit()
            conn.close()
            parts = name.split("|", 1)
            a = parts[0]
            co = parts[1] if len(parts) > 1 else ""
            bot.answer_callback_query(call.id, "\u2705 Deleted " + a + " (" + co + ")", show_alert=True)
        except Exception as e:
            bot.answer_callback_query(call.id, "\u274c Error: " + str(e)[:60], show_alert=True)
        # Refresh the manage screen
        user_states.pop(chat_id, None)
        set_state(chat_id, "add_traffic_rate")
        rates = []
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT name, rate_pct FROM traffic_rates ORDER BY rate_pct DESC LIMIT 10")
            rates = c.fetchall()
            conn.close()
        except Exception:
            pass
        text = "\U0001F4CA <b>Manage Traffic Rates</b>\n\n<b>Add:</b> send <code>app|country|rate%</code>\nExample: <code>1xBet|NG|15</code>\n\n"
        markup = types.InlineKeyboardMarkup()
        if rates:
            text += "<b>Current rates (tap to delete):</b>\n"
            for name, pct in rates:
                parts = name.split("|", 1)
                a = parts[0]
                co = parts[1] if len(parts) > 1 else ""
                text += f"  \u2022 {a} ({co}) \u2014 {pct}%\n"
                markup.add(ibtn(f"\u274C Delete {a} ({co}) \u2014 {pct}%", callback_data=f"admin_del_traffic|{name}", style="danger", icon="cross"))
        else:
            text += "No rates set yet."
        markup.add(ibtn("Back", callback_data="admin_panel", style="danger", icon="back"))
        try:
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass
        return

    if data == "admin_choice_sms":
        enabled = get_setting('choice_enabled') == '1'
        panel = get_setting('choice_panel_url') or 'Not set'
        user = get_setting('choice_username') or 'Not set'
        status = "🟢 Enabled" if enabled else "🔴 Disabled"
        text = (f"📡 <b>Choice SMS Forwarder</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"Status: {status}\n"
                f"Panel: <code>{panel}</code>\n"
                f"Username: <code>{user}</code>\n"
                f"Password: <code>{'••••••' if get_setting('choice_password') else 'Not set'}</code>\n"
                f"━━━━━━━━━━━━━━━")
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("Toggle On/Off", callback_data="admin_choice_toggle", style="success" if not enabled else "danger", icon="toggle"))
        markup.add(ibtn("Set Panel URL", callback_data="admin_choice_panel", style="primary", icon="link"))
        markup.add(ibtn("Set Username", callback_data="admin_choice_user", style="primary", icon="profile"))
        markup.add(ibtn("Set Password", callback_data="admin_choice_pass", style="primary", icon="lock"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_choice_toggle":
        enabled = get_setting('choice_enabled') == '1'
        set_setting('choice_enabled', '0' if enabled else '1')
        bot.answer_callback_query(call.id, f"Choice SMS {'ENABLED' if not enabled else 'DISABLED'}", show_alert=True)
        handle_admin_callback(call, "admin_choice_sms", chat_id, msg_id)
        return

    if data == "admin_choice_panel":
        set_state(chat_id, "choice_panel_url")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_choice_sms", style="danger", icon="back"))
        bot.edit_message_text("Send the panel URL (e.g., http://51.77.52.79/ints):", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_choice_user":
        set_state(chat_id, "choice_username")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_choice_sms", style="danger", icon="back"))
        bot.edit_message_text("Send the panel username:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_choice_pass":
        set_state(chat_id, "choice_password")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_choice_sms", style="danger", icon="back"))
        bot.edit_message_text("Send the panel password:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_backup":
        purge_expired_temp_admins()
        counts = db_stats()
        total_rows = sum(v for v in counts.values() if isinstance(v, int) and v > 0)
        size_kb = 0
        try:
            size_kb = os.path.getsize(DB_PATH) // 1024
        except Exception:
            pass
        try:
            backups = sorted(
                [f for f in os.listdir(BACKUP_DIR) if f.endswith(".db")],
                reverse=True,
            )[:5]
        except Exception:
            backups = []
        backup_list = "\n".join(f"  • <code>{b}</code>" for b in backups) or "  • none yet"

        text = (
            f"{pe('archive', '📦')} <b>BACKUP &amp; RESTORE</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{pe('database', '🗄️')} File: <code>{size_kb:,} KB</code>\n"
            f"{pe('list', '📊')} Tables: <b>{len(counts)}</b>\n"
            f"{pe('stats', '📈')} Total rows: <b>{total_rows:,}</b>\n\n"
            f"<b>Key tables</b>\n"
            f"  users: <b>{counts.get('users', 0)}</b>\n"
            f"  admins: <b>{counts.get('admins', 0)}</b>\n"
            f"  otp_logs: <b>{counts.get('otp_logs', 0)}</b>\n"
            f"  sms_panels: <b>{counts.get('sms_panels', 0)}</b>\n\n"
            f"<b>Recent backups</b>\n{backup_list}"
        )
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(ibtn("Download Database", callback_data="admin_db_download", style="success", icon="download"))
        markup.add(ibtn("Upload / Restore Database", callback_data="admin_db_upload", style="danger", icon="upload"))
        markup.add(ibtn("Refresh", callback_data="admin_backup", style="primary", icon="refresh"))
        markup.add(ibtn("Back", callback_data="nav_back", style="primary", icon="back"))
        bot.answer_callback_query(call.id, "Backup & Restore")
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_db_download":
        bot.answer_callback_query(call.id, "Preparing database file...")
        try:
            # Checkpoint WAL so the sent file contains everything
            with _db_lock:
                conn = sqlite3.connect(DB_PATH, timeout=30)
                try:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    conn.close()
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"botdb_{stamp}.db"
            with open(DB_PATH, "rb") as f:
                payload = f.read()
            bot.send_document(chat_id, (filename, payload), caption=(
                f"{pe('archive', '📦')} <b>Database backup</b>\n"
                f"{pe('clock', '🕐')} {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"{pe('list', '📊')} {len(payload):,} bytes\n\n"
                f"Send this file back via <b>Upload / Restore</b> to restore."
            ), parse_mode="HTML")
            logger.info(f"[BACKUP] DB sent to {call.from_user.id}")
        except Exception as e:
            logger.error(f"DB download failed: {e}", exc_info=True)
            bot.send_message(chat_id, f"{pe('cross', '❌')} Download failed: {html_mod.escape(str(e))}", parse_mode="HTML")
        return

    if data == "admin_db_upload":
        if call.from_user.id != ADMIN_IDS[0]:
            bot.answer_callback_query(call.id, "Only the bot owner can restore the database.", show_alert=True)
            return
        set_state(chat_id, "waiting_db_file")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_backup", style="danger", icon="back"))
        bot.answer_callback_query(call.id, "Send the .db file")
        bot.edit_message_text(
            f"{pe('archive', '📦')} <b>RESTORE DATABASE</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{pe('warning', '⚠️')} This <b>overwrites all current data</b>.\n"
            f"A rollback copy is saved automatically first.\n\n"
            f"Send a <code>.db</code> / <code>.sqlite</code> file now.",
            chat_id, msg_id, parse_mode="HTML", reply_markup=markup,
        )
        return

    if data == "admin_toggle_service_filter":
        set_setting('service_filter_on',
                    '0' if str(get_setting('service_filter_on') or '0') == '1' else '1')
        data = "admin_settings"

    if data == "admin_settings":
        user_states.pop(chat_id, None)
        rt_otp = get_setting('realtime_otp_admin') == '1'
        rt_label = "ON" if rt_otp else "OFF"
        rt_style = "success" if rt_otp else "danger"
        markup = types.InlineKeyboardMarkup(row_width=2)
        _sf = str(get_setting('service_filter_on') or '0') == '1'
        markup.add(ibtn(f"Service Filter [{'ON' if _sf else 'OFF'}]",
                        callback_data="admin_toggle_service_filter",
                        style="success" if _sf else "danger", icon="lock"))
        markup.add(ibtn("Cooldown", callback_data="admin_set_cooldown", style="primary", icon="wrench"))
        markup.add(ibtn("Num per Request", callback_data="admin_set_num_req", style="primary", icon="phone"))
        markup.add(ibtn("Support Link", callback_data="admin_set_support", style="primary", icon="support"))
        markup.add(ibtn("Watermark", callback_data="admin_set_watermark", style="primary", icon="star"))
        markup.add(ibtn("Bot Link", callback_data="admin_set_botlink", style="primary", icon="link"))
        markup.add(ibtn("Force Subscribe", callback_data="admin_force_sub", style="primary", icon="lock"))
        markup.add(ibtn("Broadcast", callback_data="admin_broadcast", style="success", icon="announcement"))
        markup.add(ibtn("Add Traffic Rate (%)", callback_data="admin_add_traffic_rate", style="primary", icon="stats"))
        markup.add(ibtn(f"Real-time OTP [{rt_label}]", callback_data="admin_toggle_rt_otp", style=rt_style, icon="eye"))
        markup.add(ibtn("Maintenance", callback_data="admin_toggle_maintenance", style="danger", icon="wrench"))
        markup.add(ibtn("DM Card", callback_data="admin_otp_card", style="success", icon="envelope"))
        markup.add(ibtn("All Settings (edit any)", callback_data="admin_all_settings", style="primary", icon="wrench"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="primary", icon="back"))
        bot.edit_message_text("⚙️ <b>Settings</b>", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_otp_card_toggle|"):
        _key = data.split("|", 1)[1]
        set_setting(_key, "0" if _card_flag(_key) else "1")
        data = "admin_otp_card"  # fall through and re-render

    if data == "admin_otp_card_mask":
        _cur = str(_card_setting('otp_card_mask') or 'default').strip().lower()
        _idx = _OTP_CARD_MASK_STYLES.index(_cur) if _cur in _OTP_CARD_MASK_STYLES else -1
        set_setting('otp_card_mask', _OTP_CARD_MASK_STYLES[(_idx + 1) % len(_OTP_CARD_MASK_STYLES)])
        data = "admin_otp_card"  # fall through and re-render

    if data in ("admin_otp_card_header", "admin_otp_card_lang",
                "admin_otp_card_window"):
        _map = {"admin_otp_card_header": "otp_card_header",
                "admin_otp_card_lang": "otp_card_lang",
                "admin_otp_card_window": "traffic_window_minutes"}
        admin_edit_setting_start(call, _map[data])
        return

    if data == "admin_otp_card":
        user_states.pop(chat_id, None)

        def _toggle(label, key, icon):
            on = _card_flag(key)
            return ibtn(f"{label} [{'ON' if on else 'OFF'}]",
                        callback_data=f"admin_otp_card_toggle|{key}",
                        style="success" if on else "danger", icon=icon)

        _header = str(_card_setting('otp_card_header') or 'Matrixx')
        _lang = str(_card_setting('otp_card_lang') or 'EN')
        _win = _traffic_window_seconds() // 60
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(_toggle("Card Format", 'otp_card_on', "envelope"))
        markup.add(_toggle("Show Service", 'otp_card_show_app', "star"))
        markup.add(_toggle("Show Number", 'otp_card_show_number', "phone"))
        markup.add(_toggle("Show Time", 'otp_card_show_time', "info_bw"))
        markup.add(ibtn("Numbers: FULL (no mask)", callback_data="admin_otp_card_mask",
                        style="success", icon="phone"))
        markup.add(_toggle("Copy Button", 'otp_card_copy', "link"))
        markup.add(_toggle("Added / Balance", 'otp_card_money', "dollar"))
        markup.add(_toggle("Full SMS In Group", 'otp_card_full_sms', "warning"))
        markup.add(_toggle("Bot Link Button", 'otp_card_botlink', "link"))
        markup.add(ibtn(f"Header: {_header}", callback_data="admin_otp_card_header",
                        style="primary", icon="star"))
        markup.add(ibtn(f"Lang Tag: #{_lang}", callback_data="admin_otp_card_lang",
                        style="primary", icon="link"))
        markup.add(ibtn(f"Traffic Window: {_win} min", callback_data="admin_otp_card_window",
                        style="primary", icon="stats"))
        markup.add(ibtn("Back", callback_data="admin_settings", style="danger", icon="back"))
        try:
            bot.edit_message_text(
                pe('envelope', '\u2709\ufe0f') + " <b>DM CARD</b>\n" +
                ("\u2501" * 19) + "\n"
                "Shape of the OTP card sent to the user's DM. Group posts keep\n"
                "the default Matrixx format. Tap a switch to flip it.",
                chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        except Exception as e:
            logger.warning(f"admin_otp_card render: {e}")
        return

    if data == "admin_all_settings":
        user_states.pop(chat_id, None)
        markup = types.InlineKeyboardMarkup(row_width=2)
        for key, (label, _v) in EDITABLE_SETTINGS.items():
            cur = get_setting(key)
            shown = cur if cur not in (None, '') else "default"
            if len(shown) > 20:
                shown = shown[:17] + "..."
            markup.add(ibtn(f"{label}: {shown}", callback_data=f"admin_edit_setting|{key}", style="primary", icon="wrench"))
        markup.add(ibtn("Back", callback_data="admin_settings", style="primary", icon="back"))
        bot.edit_message_text("📋 <b>ALL SETTINGS</b>\nTap any setting to change its value:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_edit_setting|"):
        key = data.split("|", 1)[1]
        if key in EDITABLE_SETTINGS:
            admin_edit_setting_start(call, key)
        else:
            bot.answer_callback_query(call.id, "Unknown setting.", show_alert=True)
        return

    if data == "admin_set_botlink":
        set_state(chat_id, "set_botlink")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_settings", style="danger", icon="back"))
        bot.edit_message_text("Send the bot link (e.g., https://t.me/YourBot):", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_set_cooldown":
        set_state(chat_id, "set_cooldown")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_settings", style="danger", icon="back"))
        bot.edit_message_text("Send new cooldown (seconds):", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_set_num_req":
        set_state(chat_id, "set_num_req")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_settings", style="danger", icon="back"))
        bot.edit_message_text("Send new number per request:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_set_support":
        set_state(chat_id, "set_support")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_settings", style="danger", icon="back"))
        bot.edit_message_text("Send new support link:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_set_watermark":
        set_state(chat_id, "set_watermark")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_settings", style="danger", icon="back"))
        bot.edit_message_text("Send new watermark text:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_force_sub":
        enabled = get_setting('force_sub_enabled') == '1'
        channels = get_force_sub_channels(enabled_only=False)
        status_icon = f"{pe('checkmark', '✅')} Enabled" if enabled else f"{pe('cross', '❌')} Disabled"
        text = "🔗 <b>Force Subscribe</b>\n"
        text += f"Status: {status_icon}\n\n"
        if channels:
            for cid, url, desc in channels:
                text += f"• {desc or url} (ID:{cid})\n"
        else:
            text += "No channels."
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(ibtn("Toggle", callback_data="admin_toggle_force", style="success" if not enabled else "danger", icon="toggle"))
        markup.add(ibtn("Add Channel", callback_data="admin_add_force_channel", style="success", icon="plus"))
        markup.add(ibtn("Remove Channel", callback_data="admin_remove_force_channel", style="danger", icon="trash"))
        markup.add(ibtn("Back", callback_data="admin_settings", style="primary", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_toggle_force":
        enabled = get_setting('force_sub_enabled') == '1'
        set_setting('force_sub_enabled', '0' if enabled else '1')
        bot.answer_callback_query(call.id, f"Force Subscribe {'ENABLED' if not enabled else 'DISABLED'}", show_alert=True)
        handle_admin_callback(call, "admin_force_sub", chat_id, msg_id)
        return

    if data == "admin_add_force_channel":
        set_state(chat_id, "add_force_channel")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("Cancel", callback_data="admin_force_sub", style="danger", icon="back"))
        bot.edit_message_text("Send channel URL (e.g., https://t.me/yourchannel or @yourchannel):", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_remove_force_channel":
        channels = get_force_sub_channels(enabled_only=False)
        if not channels:
            bot.answer_callback_query(call.id, "No channels.", show_alert=True)
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for cid, url, desc in channels:
            markup.add(ibtn(desc or url, callback_data=f"admin_del_force_ch|{cid}", style="danger", icon="cross"))
        markup.add(ibtn("Back", callback_data="admin_force_sub", style="primary", icon="back"))
        bot.edit_message_text("Select channel to remove:", chat_id, msg_id, reply_markup=markup)
        return

    if data.startswith("admin_del_force_ch|"):
        cid = int(data.split("|")[1])
        delete_force_sub_channel(cid)
        bot.answer_callback_query(call.id, "✅ Removed.", show_alert=True)
        handle_admin_callback(call, "admin_force_sub", chat_id, msg_id)
        return

    if data == "admin_toggle_maintenance":
        current = get_setting('maintenance') == '1'
        new_val = '0' if current else '1'
        set_setting('maintenance', new_val)
        # Broadcast maintenance status to all users
        if new_val == '1':
            try:
                conn = sqlite3.connect(DB_PATH)
                c = conn.cursor()
                c.execute("SELECT user_id FROM users WHERE is_banned=0")
                users = c.fetchall()
                conn.close()
                sent = 0
                for (uid,) in users:
                    try:
                        bot.send_message(uid, "⚠️ <b>Maintenance Mode Activated</b>\n\nThe bot is now under maintenance. Please try again later.", parse_mode="HTML")
                        sent += 1
                    except:
                        pass
                bot.answer_callback_query(call.id, f"Maintenance ON - notified {sent} users", show_alert=True)
            except:
                bot.answer_callback_query(call.id, "Maintenance mode ON", show_alert=True)
        else:
            try:
                conn = sqlite3.connect(DB_PATH)
                c = conn.cursor()
                c.execute("SELECT user_id FROM users WHERE is_banned=0")
                users = c.fetchall()
                conn.close()
                sent = 0
                for (uid,) in users:
                    try:
                        bot.send_message(uid, "✅ <b>Maintenance Complete</b>\n\nThe bot is back online! You can now use all features.", parse_mode="HTML")
                        sent += 1
                    except:
                        pass
                bot.answer_callback_query(call.id, f"Maintenance OFF - notified {sent} users", show_alert=True)
            except:
                bot.answer_callback_query(call.id, "Maintenance mode OFF", show_alert=True)
        bot.answer_callback_query(call.id, f"Maintenance {'ON' if not current else 'OFF'}", show_alert=True)
        handle_admin_callback(call, "admin_settings", chat_id, msg_id)
        return

    # === BROADCAST ===
    if data == "admin_broadcast":
        set_state(chat_id, "admin_broadcast_msg")
        state_txt = "ON" if _broadcast_enabled() else "OFF"
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn(f"Stock Broadcast: {state_txt}",
                        callback_data="admin_toggle_stock_broadcast",
                        style="success" if _broadcast_enabled() else "danger",
                        icon="archive"))
        markup.add(ibtn("Cancel", callback_data="admin_settings", style="danger", icon="back"))
        bot.edit_message_text(
            "\U0001F4E2 <b>Broadcast</b>\n\nSend <b>any message or media</b> "
            "(text, photo, video, file, voice, sticker...) to broadcast to all users:\n\n"
            "<i>Stock Broadcast pushes the \u201cNew Stock Added\u201d card to every user "
            "each time numbers are uploaded.</i>",
            chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_toggle_stock_broadcast":
        now_on = _broadcast_enabled()
        set_setting('stock_broadcast_on', '0' if now_on else '1')
        bot.answer_callback_query(
            call.id, f"Stock broadcast {'DISABLED' if now_on else 'ENABLED'}", show_alert=True)
        handle_admin_callback(call, "admin_broadcast", chat_id, msg_id)
        return

    # === REAL-TIME OTP TOGGLE ===
    if data == "admin_toggle_rt_otp":
        current = get_setting('realtime_otp_admin') == '1'
        set_setting('realtime_otp_admin', '0' if current else '1')
        bot.answer_callback_query(call.id, f"Real-time OTP {'ENABLED' if not current else 'DISABLED'}", show_alert=True)
        handle_admin_callback(call, "admin_settings", chat_id, msg_id)
        return

    # === SMS PANELS ===
    if data == "admin_sms_panels":
        panels = get_all_sms_panels()
        markup = types.InlineKeyboardMarkup(row_width=1)
        for pid, name, url, login_type, username, enabled in panels:
            status_icon = pe("checkmark") if enabled else pe("cross")
            markup.add(ibtn(status_icon + " " + name + " (" + login_type + ")", callback_data="admin_view_panel|" + str(pid), style="primary", icon="link"))
        markup.add(ibtn(pe("plus", "+") + " Add SMS Panel", callback_data="admin_add_sms_panel", style="success", icon="plus"))
        markup.add(ibtn(pe("back", "⬅") + " Back", callback_data="admin_panel", style="danger", icon="back"))
        bot.edit_message_text(pe("link", "🔗") + " <b>SMS Panels</b>\n\nManage your SMS panel connections. Each panel auto-connects to SMSCDRStats for live OTP monitoring.", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_add_sms_panel":
        set_state(chat_id, "add_sms_panel_name")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn(pe("back", "⬅") + " Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
        bot.edit_message_text(
            pe("plus", "➕") + " <b>ADD PANEL</b>\n\n"
            "Step 1: Send the panel <b>name</b> (e.g. My Choice SMS).\n\n"
            "Then pick one of the 4 formats:\n"
            "🧩 Auto Captcha  •  🔓 No Captcha\n"
            "🔑 API Panel  •  🔌 Live Socket",
            chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_view_panel|"):
        pid = int(data.split("|")[1])
        panel = get_sms_panel(pid)
        if not panel:
            bot.answer_callback_query(call.id, "Panel not found.", show_alert=True)
            return
        _, name, url, login_type, username, _, enabled, created = panel
        _ph = get_panel_health(name)
        _sess = str(username or "")
        _sess_disp = (_sess[:8] + "...") if len(_sess) > 8 else (_sess or "session cookie")
        status_str = pe("checkmark", "✅") + " Enabled" if enabled else pe("cross", "❌") + " Disabled"
        text = (
            pe("link", "🔗") + " <b>SMS Panel</b>\n"
            "━━━━━━━━━━━━━━━\n"
            + pe("info_bw", "ℹ") + " <b>Name:</b> " + name + "\n"
            + pe("link", "🔗") + " <b>URL:</b> <code>" + url + "</code>\n"
            + pe("profile", "👤") + " <b>Type:</b> " + login_type.upper() + "\n"
            + pe("key", "🔑") + " <b>User:</b> <code>" + username + "</code>\n"
            + pe("checkmark", "✅") + " <b>Status:</b> " + status_str + "\n"
            + pe("profile", "👤") + " <b>Login:</b> OK\n"
            + pe("key", "🔑") + " <b>Sesskey:</b> <code>" + html_mod.escape(_sess_disp) + "</code>\n"
            + pe("phone", "📱") + " <b>Last OTP:</b> <code>" + html_mod.escape(str(_ph.get('last_ts') or 'never')) + "</code>\n"
            + pe("phone", "📱") + " <b>Total OTPs from panel:</b> <b>" + str(_ph.get('total', 0)) + "</b>\n"
            + pe("calendar", "📅") + " <b>Today:</b> <b>" + str(_ph.get('today', 0)) + "</b>\n"
            + pe("calendar", "📅") + " <b>Added:</b> " + str(created) + "\n"
            "━━━━━━━━━━━━━━━"
        )
        markup = types.InlineKeyboardMarkup(row_width=2)
        toggle_label = pe("toggle", "🔘") + " Toggle On/Off"
        markup.add(ibtn(toggle_label, callback_data="admin_toggle_panel|" + str(pid), style="success" if not enabled else "danger", icon="toggle"))
        markup.add(ibtn(pe("trash", "🗑") + " Delete", callback_data="admin_del_panel|" + str(pid), style="danger", icon="trash"))
        markup.add(ibtn(pe("refresh", "🔄") + " Test Connection", callback_data="admin_test_panel|" + str(pid), style="primary", icon="refresh"))
        markup.add(ibtn(pe("back", "⬅") + " Back", callback_data="nav_back", style="primary", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_toggle_panel|"):
        pid = int(data.split("|")[1])
        toggle_sms_panel(pid)
        bot.answer_callback_query(call.id, "Toggled!", show_alert=True)
        handle_admin_callback(call, "admin_view_panel|" + str(pid), chat_id, msg_id)
        return

    if data.startswith("admin_del_panel|"):
        pid = int(data.split("|")[1])
        delete_sms_panel(pid)
        bot.answer_callback_query(call.id, "Deleted!", show_alert=True)
        handle_admin_callback(call, "admin_sms_panels", chat_id, msg_id)
        return

    if data.startswith("admin_test_panel|"):
        pid = int(data.split("|")[1])
        panel = get_sms_panel(pid)
        if not panel:
            bot.answer_callback_query(call.id, "Panel not found.", show_alert=True)
            return
        _, name, url, login_type, username, password, enabled, _ = panel
        bot.answer_callback_query(call.id, "Testing connection...", show_alert=False)
        try:
            import requests as _req
            cfg = get_panel_config(name)
            if cfg.get("type") == "socket":
                # Live socket panel: quick handshake test
                ws_url = (cfg.get("ws_url") or url or "").strip()
                try:
                    import websocket as _ws
                    _conn = _ws.create_connection(ws_url, timeout=8)
                    try:
                        _conn.close()
                    except Exception:
                        pass
                    bot.answer_callback_query(call.id, "Connected!", show_alert=False)
                    _panel_test_card(chat_id, name, login_type, username, cfg)
                except TypeError:
                    bot.answer_callback_query(call.id, "Error: websocket-client not installed", show_alert=True)
                except Exception as ws_err:
                    bot.answer_callback_query(call.id, "Socket failed: " + str(ws_err)[:70], show_alert=True)
                return
            if cfg.get("type") == "api" and cfg.get("api_style"):
                # Auto-detected API style: one authenticated request
                style = cfg["api_style"]
                api_url = (cfg.get("api_url") or url or "").strip()
                token = (cfg.get("api_token") or username or "").strip()
                _p = dict(api_request_params(style, token))
                _p["limit"] = "1"
                r = _req.get(api_url, headers=api_auth_headers(style, token),
                             params=_p, timeout=20)
                if r.status_code in (200, 204):
                    bot.answer_callback_query(call.id, "Connected!", show_alert=False)
                    _panel_test_card(chat_id, name, login_type, username, cfg)
                elif r.status_code in (401, 403):
                    bot.answer_callback_query(call.id, f"Auth failed ({r.status_code}) - check token", show_alert=True)
                else:
                    bot.answer_callback_query(call.id, f"{style} returned {r.status_code}", show_alert=True)
                return
            sess = _req.Session()
            sess.verify = False
            sess.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'})
            login_path = cfg.get("login_url", "/login")
            signin_path = cfg.get("signin_url", "/signin")
            fields = cfg.get("login_fields", {})
            captcha_pat = cfg.get("captcha_pattern", r'(\d+)\s*\+\s*(\d+)')
            resp = sess.get(url.rstrip("/") + login_path, timeout=15)
            nums = re.findall(captcha_pat, resp.text)
            data_dict = {fields.get("username", "username"): username, fields.get("password", "password"): password}
            if nums:
                data_dict[fields.get("captcha", "capt")] = str(int(nums[0][0]) + int(nums[0][1]))
            resp2 = sess.post(url.rstrip("/") + signin_path, data=data_dict, timeout=15, allow_redirects=True)
            if "signin" not in resp2.url.lower() and "login" not in resp2.url.lower():
                page_templates = cfg.get("sesskey_pages", ["/{type}/SMSCDRStats"])
                sesskey_patterns = cfg.get("sesskey_patterns", [])
                ext_patterns = [
                    r'data_smscdr\.php\?[^"]*sesskey=([a-f0-9]{32})',
                    r'sesskey=([a-f0-9]{32})',
                    r'"sesskey"\s*:\s*"([a-f0-9]{32})"',
                    r"sesskey=([a-f0-9]{32})",
                    r'session[_-]?key=([a-f0-9]{32})',
                ]
                all_pats = sesskey_patterns + [p for p in ext_patterns if p not in sesskey_patterns]
                sesskey = "N/A"
                for tpl in page_templates:
                    page_url = url.rstrip("/") + tpl.replace("{type}", login_type)
                    try:
                        stats_resp = sess.get(page_url, timeout=15)
                        if 'login' in stats_resp.url.lower():
                            continue
                        for sk_pattern in all_pats:
                            sk_match = re.search(sk_pattern, stats_resp.text)
                            if sk_match:
                                sesskey = sk_match.group(1)
                                break
                        if sesskey != "N/A":
                            break
                    except Exception:
                        continue
                bot.answer_callback_query(call.id, "Connected! Sesskey: " + sesskey[:8] + "...", show_alert=True)
            else:
                bot.answer_callback_query(call.id, "Login failed - check credentials.", show_alert=True)
        except Exception as e:
            bot.answer_callback_query(call.id, "Error: " + str(e)[:80], show_alert=True)
        return

    # === ADMIN MANAGER ===
    if data == "admin_manage_admins":
        admins = get_all_admins()
        markup = types.InlineKeyboardMarkup(row_width=1)
        for aid in admins:
            user = get_user(aid)
            name = user[2] if user and user[2] else ("@" + user[1] if user and user[1] else str(aid))
            markup.add(ibtn(pe("admin", "🛡") + " " + name + " (" + str(aid) + ")", callback_data="admin_view_admin|" + str(aid), style="primary", icon="admin"))
        markup.add(ibtn(pe("plus", "+") + " Add Admin", callback_data="admin_add_admin", style="success", icon="plus"))
        markup.add(ibtn(pe("back", "⬅") + " Back", callback_data="admin_panel", style="danger", icon="back"))
        bot.edit_message_text(pe("admin", "🛡") + " <b>Admin Management</b>\n\nTotal admins: " + str(len(admins)), chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data == "admin_add_admin":
        set_state(chat_id, "add_new_admin")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn(pe("back", "⬅") + " Cancel", callback_data="admin_manage_admins", style="danger", icon="back"))
        bot.edit_message_text(pe("plus", "➕") + " <b>Add Admin</b>\n\nSend the user ID to make them an admin:", chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_view_admin|"):
        aid = int(data.split("|")[1])
        user = get_user(aid)
        name = user[2] if user and user[2] else ("@" + user[1] if user and user[1] else str(aid))
        text = (
            pe("admin", "🛡") + " <b>Admin Info</b>\n"
            "━━━━━━━━━━━━━━━\n"
            + pe("info_bw", "ℹ") + " <b>Name:</b> " + name + "\n"
            + pe("phone", "📞") + " <b>ID:</b> <code>" + str(aid) + "</code>\n"
            "━━━━━━━━━━━━━━━"
        )
        markup = types.InlineKeyboardMarkup()
        if aid not in ADMIN_IDS and aid != DEFAULT_ADMIN_ID:
            markup.add(ibtn(pe("cross", "❌") + " Remove Admin", callback_data="admin_remove_admin|" + str(aid), style="danger", icon="cross"))
        markup.add(ibtn(pe("back", "⬅") + " Back", callback_data="admin_manage_admins", style="primary", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    if data.startswith("admin_remove_admin|"):
        aid = int(data.split("|")[1])
        remove_admin(aid)
        bot.answer_callback_query(call.id, "Admin removed!", show_alert=True)
        handle_admin_callback(call, "admin_manage_admins", chat_id, msg_id)
        return

    if data == "admin_panel":
        show_admin_panel(chat_id, msg_id)
        return

    # ADDED: admin_all_panels - paginated list of 48 panels
    if data == "admin_all_panels" or data.startswith("admin_all_panels_pg|"):
        page = 0
        if data.startswith("admin_all_panels_pg|"):
            try:
                page = int(data.split("|")[1])
            except (ValueError, IndexError):
                page = 0
        per_page = 12
        total_pages = (len(PREDEFINED_PANELS) + per_page - 1) // per_page
        start = page * per_page
        end = min(start + per_page, len(PREDEFINED_PANELS))
        panels_slice = PREDEFINED_PANELS[start:end]
        text = (f"{pe('link', '📦')} <b>ALL SMS PANELS</b>\n"
                f"{pe('calendar', '📄')} Page {page+1}/{total_pages}\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"Select a panel to quick-add:")
        markup = types.InlineKeyboardMarkup(row_width=1)
        for panel_name, _ in panels_slice:
            if _panel_already_added(panel_name):
                btn_text = f"{pe('checkmark', '✅')} {panel_name}"
            else:
                btn_text = f"{pe('link', '📦')} {panel_name}"
            markup.add(ibtn(btn_text, callback_data=f"admin_panel_quick_add|{panel_name}", style="primary", icon="link"))
        nav_row = []
        if page > 0:
            nav_row.append(ibtn(f"{pe('back', '⬅️')} Prev", callback_data=f"admin_all_panels_pg|{page-1}", style="primary", icon="back"))
        if page < total_pages - 1:
            nav_row.append(ibtn(f"Next {pe('strelka_right', '➡️')}", callback_data=f"admin_all_panels_pg|{page+1}", style="primary", icon="strelka_right"))
        if nav_row:
            markup.row(*nav_row)
        markup.add(ibtn(f"{pe('back', '⬅️')} Back", callback_data="nav_back", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    # ADDED: admin_panel_quick_add - panel details + agent/client selection
    if data.startswith("admin_panel_quick_add|"):
        panel_name = data.split("|", 1)[1]
        panel_url = None
        for name, url in PREDEFINED_PANELS:
            if name == panel_name:
                panel_url = url
                break
        if not panel_url:
            bot.answer_callback_query(call.id, "Panel not found.", show_alert=True)
            return
        if panel_name in SPECIAL_PANELS:
            text = (f"{pe('info_bw', '📋')} <b>PANEL: {panel_name}</b>\n"
                    f"{pe('link', '🔗')} URL: {panel_url}\n\n"
                    f"{pe('warning_yellow', '⚠️')} {panel_name} uses a custom API format.\n"
                    f"Please add it manually via <b>Add SMS Panel</b>.")
            markup = types.InlineKeyboardMarkup()
            markup.add(ibtn(f"{pe('back', '⬅️')} Back", callback_data="nav_back", style="primary", icon="back"))
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
            return
        if _panel_already_added(panel_name):
            bot.answer_callback_query(call.id, f"{panel_name} is already added!", show_alert=True)
            return
        text = (f"{pe('info_bw', '📋')} <b>PANEL: {panel_name}</b>\n"
                f"{pe('link', '🔗')} URL: {panel_url}\n\n"
                f"<b>SELECT PANEL TYPE:</b>")
        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            ibtn(f"{pe('admin', '🤖')} AGENT", callback_data=f"admin_panel_quick_type|{panel_name}|agent", style="primary", icon="admin"),
            ibtn(f"{pe('profile', '👤')} CLIENT", callback_data=f"admin_panel_quick_type|{panel_name}|client", style="primary", icon="profile")
        )
        if panel_name.lower() == "dream sms":
            markup.add(
                ibtn(f"{pe('key', '🔑')} API (token)", callback_data=f"admin_panel_quick_type|{panel_name}|api", style="success", icon="key")
            )
        markup.add(ibtn(f"{pe('back', '⬅️')} Back", callback_data="nav_back", style="primary", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    # ADDED: admin_panel_quick_type - login type selected, ask username
    if data.startswith("admin_panel_quick_type|"):
        parts = data.split("|")
        panel_name = parts[1]
        login_type = parts[2]
        panel_url = None
        for name, url in PREDEFINED_PANELS:
            if name == panel_name:
                panel_url = url
                break
        if not panel_url:
            bot.answer_callback_query(call.id, "Panel not found.", show_alert=True)
            return
        if login_type == "api":
            # API panels (Dream SMS): token IS the username, no password
            set_state(chat_id, {"quick_panel_name": panel_name, "quick_panel_url": panel_url, "quick_panel_type": "api", "quick_panel_api": "1", "step": "quick_panel_user"})
            text = (f"{pe('info_bw', '📋')} <b>{panel_name}</b>\n"
                    f"Type: <b>API (token auth)</b>\n\n"
                    f"{pe('key', '🔑')} <b>ENTER API TOKEN:</b>\n"
                    f"<i>The long token from your panel's API page</i>\n\n"
                    f"{pe('cross', '❌')} /cancel to cancel")
            markup = types.InlineKeyboardMarkup()
            markup.add(ibtn(f"{pe('back', '⬅️')} Cancel", callback_data="admin_all_panels", style="danger", icon="back"))
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
            return
        set_state(chat_id, {"quick_panel_name": panel_name, "quick_panel_url": panel_url, "quick_panel_type": login_type, "step": "quick_panel_user"})
        text = (f"{pe('info_bw', '📋')} <b>{panel_name}</b>\n"
                f"Type: <b>{login_type.upper()}</b>\n\n"
                f"{pe('profile', '👤')} <b>ENTER USERNAME:</b>\n"
                f"<i>Login username for the panel</i>\n\n"
                f"{pe('cross', '❌')} /cancel to cancel")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn(f"{pe('back', '⬅️')} Cancel", callback_data="admin_all_panels", style="danger", icon="back"))
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup)
        return

    # A copy button on a client that could not attach native copy_text:
    # explain instead of falling through to "Unknown action."
    if data == "fake_copy_btn":
        bot.answer_callback_query(call.id, "Press and hold the button to copy.", show_alert=True)
        return

    # Added / Bal cells on the OTP card: informational only, just clear the spinner.
    if data == "otp_card_money":
        bot.answer_callback_query(call.id)
        return

    # Handle copy OTP buttons from OTP groups
    if data.startswith("copy_"):
        _key = data[5:]
        otp_text = _copy_text_store.get(_key) or COPY_STORE.get(_key) or _key
        try:
            bot.answer_callback_query(call.id, f"Copied: {otp_text[:60]}", show_alert=True)
            if len(otp_text) <= 1000:
                bot.send_message(call.from_user.id,
                                 f"<code>{html_mod.escape(otp_text)}</code>",
                                 parse_mode="HTML")
            else:
                for start in range(0, len(otp_text), 4000):
                    bot.send_message(call.from_user.id, otp_text[start:start + 4000])
        except:
            bot.answer_callback_query(call.id, f"Text: {otp_text[:40]}", show_alert=True)
        return

    bot.answer_callback_query(call.id, "Unknown action.", show_alert=True)

# ---- Admin step handlers ----
@bot.message_handler(func=lambda msg: get_state(msg) == "waiting_db_file" and is_admin(msg.from_user.id), content_types=['document'])
def handle_db_restore_file(message):
    doc = message.document
    # clear_state takes the message object (it pops chat.id and from_user.id).
    # Passing the bare ids raised AttributeError here, so the handler died
    # before ever downloading the file — the restore silently never ran.
    clear_state(message)
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Back to Backup", callback_data="admin_backup", style="primary", icon="back"))

    if message.from_user.id != ADMIN_IDS[0]:
        bot.reply_to(message, f"{pe('cross', '❌')} Only the bot owner can restore the database.", parse_mode="HTML")
        return

    name = doc.file_name or ""
    if not name.lower().endswith((".db", ".sqlite", ".sqlite3", ".db3")):
        bot.reply_to(message, f"{pe('cross', '❌')} Send a <code>.db</code> or <code>.sqlite</code> file.", parse_mode="HTML")
        return

    if doc.file_size and doc.file_size > 250 * 1024 * 1024:
        bot.reply_to(message, f"{pe('cross', '❌')} File too large (max 250 MB).", parse_mode="HTML")
        return

    tmp_path = os.path.join(BACKUP_DIR, f"upload_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{name}")
    try:
        # pyTelegramBotAPI's apihelper.download_file(token, file_path) takes a
        # server file path, not a file_id + destination — resolve the path
        # first (same pattern as the combo upload handler).
        file_info = bot.get_file(doc.file_id)
        content = bot.download_file(file_info.file_path)
        with open(tmp_path, "wb") as f:
            f.write(content)
    except Exception as e:
        logger.error(f"DB upload download failed: {e}", exc_info=True)
        bot.reply_to(message, f"{pe('cross', '❌')} Download failed: {html_mod.escape(str(e)[:120])}", parse_mode="HTML")
        return

    ok, info = validate_db_file(tmp_path)
    if not ok:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        bot.reply_to(message, f"{pe('warning', '⚠️')} Invalid database file.\n\n{html_mod.escape(info)}", parse_mode="HTML")
        return

    ok, result = restore_db_from(tmp_path)
    try:
        os.remove(tmp_path)
    except Exception:
        pass
    if not ok:
        bot.reply_to(message, f"{pe('cross', '❌')} Restore failed.\n{html_mod.escape(str(result))}", parse_mode="HTML")
        return

    # Heal the restored file immediately: create any tables the current
    # code needs and backfill columns older backups are missing, so /start
    # works right away instead of dying with "no such column".
    try:
        init_db()
    except Exception as e:
        logger.error(f"Post-restore schema heal failed: {e}")

    # Refresh cached lookups and rebuild traffic/leaderboard data from the
    # restored OTP logs so Traffic, Leaderboard and related stats show the
    # restored database instead of stale or empty values.
    try:
        invalidate_app_lookup()
        backfill_app_labels()
        with _db_lock:
            conn = _get_conn()
            try:
                c = conn.cursor()
                c.execute("SELECT COUNT(*) FROM traffic_log")
                if (c.fetchone()[0] or 0) == 0:
                    c.execute("SELECT service, country, COUNT(*) FROM otp_logs "
                              "GROUP BY service, country")
                    for svc, ctry, cnt in c.fetchall():
                        label = normalize_app_label(svc, '', '')
                        if is_junk_app_label(label):
                            label = 'SMS'
                        ctry2 = re.sub(r'\s+', ' ', str(ctry or '')).strip() or 'Unknown'
                        c.execute(
                            "INSERT INTO traffic_log (app_name, country, count) VALUES (?, ?, ?) "
                            "ON CONFLICT(app_name, country) DO UPDATE SET count = count + excluded.count",
                            (label, ctry2, int(cnt or 0)))
                conn.commit()
            finally:
                conn.close()
    except Exception as e:
        logger.error(f"Post-restore stats refresh failed: {e}")

    bot.reply_to(message,
        f"{pe('checkmark', '✅')} <b>Database restored!</b>\n\n"
        f"{pe('list', '📊')} Loaded: {html_mod.escape(info)}\n"
        f"{pe('archive', '📦')} Rollback copy: <code>{os.path.basename(str(result))}</code>\n\n"
        f"{pe('warning', '⚠️')} Restart the bot to load all cached data.",
        parse_mode="HTML", reply_markup=markup)


def admin_reject_reason_step(message):
    # User-keyed store: survives any other callback clearing the chat state.
    req_id = _PENDING_REJECT.pop(message.from_user.id, None)
    if not req_id:
        bot.send_message(message.chat.id, "No pending rejection.", parse_mode="HTML")
        return
    raw = (message.text or "").strip()
    reason = "Rejected by admin" if raw.lower() == '/skip' else (raw or "Rejected by admin")
    success, result = reject_withdrawal(req_id, message.chat.id, reason)
    if success:
        bot.send_message(message.chat.id, f"{pe('checkmark', '✅')} Withdrawal {req_id} rejected.", parse_mode="HTML")
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT user_id, amount FROM withdrawal_requests WHERE id=?", (req_id,))
        row = c.fetchone()
        if row:
            try:
                amt_str2 = f"${row[1]:.2f}"
                bot.send_message(row[0], pe('cross', "\u274c") + " <b>Withdrawal Rejected</b>\nYour withdrawal request of " + amt_str2 + " was rejected. Your balance was not deducted.", parse_mode="HTML")
            except:
                pass
        conn.close()
    else:
        bot.send_message(message.chat.id, f"❌ {result}", parse_mode="HTML")
    clear_state(message)
    show_admin_panel(message.chat.id)

# ---- ADDED: Quick panel add step handlers ----
@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("step") == "quick_panel_user" and is_admin(msg.from_user.id))
def quick_panel_user_handler(message):
    if not is_admin(message.from_user.id):
        return
    st = user_states.get(message.chat.id, {})
    if message.text and message.text.strip() == "/cancel":
        clear_state(message)
        show_admin_panel(message.chat.id)
        return
    username = message.text.strip()
    if st.get("quick_panel_api") == "1":
        # API panels (Dream SMS): token = username, no password; validate live and save
        panel_name = st.get("quick_panel_name", "Unknown")
        panel_url = st.get("quick_panel_url", "")
        clear_state(message)
        testing_msg = bot.send_message(message.chat.id, f"{pe('wrench', '🧪')} <b>TESTING API TOKEN...</b>", parse_mode="HTML")
        try:
            from datetime import timezone
            s = requests.Session()
            s.headers.update({"Accept": "application/json"})
            base = panel_url.rstrip('/')
            if base.endswith('/api/v1'):
                base = base[:-len('/api/v1')]
            now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
            params = {"token": username,
                      "from": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "to": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "limit": "1"}
            resp = s.get(f"{base}/api/v1/messages", params=params, timeout=20)
            token_ok = (resp.status_code == 200)
            api_err = "" if token_ok else f"{resp.status_code}: {resp.text[:80]}"
        except Exception as ve:
            token_ok = False
            api_err = str(ve)[:120]
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("SELECT id FROM sms_panels WHERE name=?", (panel_name,))
            existing = c.fetchone()
            if existing:
                c.execute("UPDATE sms_panels SET url=?, login_type='api', username=?, password='' , sesskey='' WHERE id=?",
                          (panel_url, username, existing[0]))
            else:
                c.execute("INSERT INTO sms_panels (name, url, login_type, username, password, sesskey) VALUES (?, ?, 'api', ?, '', '')",
                          (panel_name, panel_url, username))
            conn.commit()
            if token_ok:
                try:
                    c2 = conn.cursor()
                    c2.execute("SELECT id FROM sms_panels WHERE name=?", (panel_name,))
                    row = c2.fetchone()
                    if row:
                        start_panel_forwarder(row[0])
                except Exception as fw_err:
                    logger.error(f"Failed to auto-start API forwarder for {panel_name}: {fw_err}")
            conn.close()
        except Exception as db_err:
            logger.error(f"Quick add API panel DB error: {db_err}")
            try:
                bot.edit_message_text(f"{pe('cross', '❌')} <b>Setup failed:</b> {str(db_err)[:200]}",
                                      message.chat.id, testing_msg.message_id, parse_mode="HTML")
            except Exception:
                pass
            return
        status_icon = pe('checkmark', '✅') if token_ok else pe('cross', '❌')
        login_text = "Token valid" if token_ok else f"Token check failed ({api_err})"
        result_text = (f"━━━━━━━━━━━━━━━\n"
                       f"{status_icon} <b>PANEL SETUP {'COMPLETE' if token_ok else 'SAVED (token failed!)'}</b>\n"
                       f"━━━━━━━━━━━━━━━\n"
                       f"{pe('info_bw', '📋')} Name: <b>{panel_name}</b>\n"
                       f"{pe('link', '🔗')} URL: {panel_url}\n"
                       f"{pe('key', '🔑')} Type: <b>API (Dream SMS)</b>\n"
                       f"{pe('lock', '🔐')} Token: {status_icon} {login_text}\n"
                       f"━━━━━━━━━━━━━━━\n"
                       + (f"{pe('refresh', '📡')} <b>OTP monitoring ACTIVE!</b>" if token_ok
                          else f"{pe('cross', '❌')} Fix the token (re-add panel) to activate."))
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn(f"{pe('back', '⬅️')} Back to Panels", callback_data="admin_all_panels", style="primary", icon="back"))
        bot.edit_message_text(result_text, message.chat.id, testing_msg.message_id, parse_mode="HTML", reply_markup=markup)
        logger.info(f"Quick add API panel: {panel_name} (api) - token_ok={token_ok}")
        return
    st["quick_panel_user"] = username
    st["step"] = "quick_panel_pass"
    user_states[message.chat.id] = st
    panel_name = st.get("quick_panel_name", "Unknown")
    panel_type = st.get("quick_panel_type", "agent")
    text = (f"{pe('info_bw', '📋')} <b>{panel_name}</b>\n"
            f"Type: <b>{panel_type.upper()}</b>\n"
            f"User: <b>{username}</b>\n\n"
            f"{pe('lock', '🔑')} <b>ENTER PASSWORD:</b>\n"
            f"<i>Login password for the panel</i>\n\n"
            f"{pe('cross', '❌')} /cancel to cancel")
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn(f"{pe('back', '⬅️')} Cancel", callback_data="admin_all_panels", style="danger", icon="back"))
    bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=markup)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("step") == "quick_panel_pass" and is_admin(msg.from_user.id))
def quick_panel_pass_handler(message):
    if not is_admin(message.from_user.id):
        return
    st = user_states.get(message.chat.id, {})
    if message.text and message.text.strip() == "/cancel":
        clear_state(message)
        show_admin_panel(message.chat.id)
        return
    password = message.text.strip()
    panel_name = st.get("quick_panel_name", "Unknown")
    panel_url = st.get("quick_panel_url", "")
    panel_type = st.get("quick_panel_type", "agent")
    username = st.get("quick_panel_user", "")
    clear_state(message)
    testing_msg = bot.send_message(message.chat.id, f"{pe('wrench', '🧪')} <b>TESTING CONNECTION...</b>", parse_mode="HTML")
    try:
        s = requests.Session()
        login_url = panel_url.rstrip('/') + "/login"
        resp = s.get(login_url, timeout=10, verify=False)
        csrf_token = ""
        if BS4_AVAILABLE:
            soup = BeautifulSoup(resp.text, 'html.parser')
            tok = soup.find('input', {'name': '_token'})
            if tok:
                csrf_token = tok.get('value', '')
        login_data = {"username": username, "password": password}
        if csrf_token:
            login_data["_token"] = csrf_token
        resp = s.post(login_url, data=login_data, timeout=10, verify=False, allow_redirects=True)
        login_ok = resp.status_code == 200
        sesskey = ""
        if login_ok:
            base = panel_url.rstrip('/') + "/" + panel_type + "/"
            for page_name in ["SMSCDRStats", "SMSCDRReports", "Dashboard"]:
                try:
                    r = s.get(base + page_name, timeout=10, verify=False)
                    if r.status_code == 200:
                        import re as _re
                        m = _re.search(r'(?:data_smscdr\.php\?[^"]*sesskey=|sesskey=|session[_-]?key=)([a-f0-9]{32})', r.text)
                        if m:
                            sesskey = m.group(1)
                            break
                except Exception:
                    continue
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        # FIXED: Use existing sms_panels table (no duplicate CREATE TABLE)
        c.execute("SELECT id FROM sms_panels WHERE name=?", (panel_name,))
        existing = c.fetchone()
        if existing:
            c.execute("UPDATE sms_panels SET url=?, login_type=?, username=?, password=?, sesskey=? WHERE id=?",
                      (panel_url, panel_type, username, password, sesskey, existing[0]))
        else:
            c.execute("INSERT INTO sms_panels (name, url, login_type, username, password, sesskey) VALUES (?, ?, ?, ?, ?, ?)",
                      (panel_name, panel_url, panel_type, username, password, sesskey))
        conn.commit()
        # Auto-start forwarder for this panel (after commit so DB is readable)
        try:
            c2 = conn.cursor()
            c2.execute("SELECT id FROM sms_panels WHERE name=?", (panel_name,))
            row = c2.fetchone()
            if row:
                start_panel_forwarder(row[0])
        except Exception as fw_err:
            logger.error(f"Failed to auto-start forwarder for {panel_name}: {fw_err}")
        conn.close()
        sesskey_display = "Session Cookie" if not sesskey else (sesskey[:8] + "..." if len(sesskey) > 8 else sesskey)
        auth_method = "Session Cookie" if not sesskey else "Sesskey"
        status_icon = pe('checkmark', '✅') if login_ok else pe('cross', '❌')
        login_text = "Success" if login_ok else "Failed"
        result_text = (f"━━━━━━━━━━━━━━━\n"
                       f"{pe('checkmark', '✅')} <b>PANEL SETUP COMPLETE!</b>\n"
                       f"━━━━━━━━━━━━━━━\n"
                       f"{pe('info_bw', '📋')} Name: <b>{panel_name}</b>\n"
                       f"{pe('link', '🔗')} URL: {panel_url}\n"
                       f"{pe('profile', '👤')} Type: <b>{panel_type.upper()}</b>\n"
                       f"{pe('lock', '🔐')} Login: {status_icon} {login_text}\n"
                       f"{pe('key', '🔑')} Auth: {auth_method} <code>{sesskey_display}</code>\n"
                       f"━━━━━━━━━━━━━━━\n"
                       f"{pe('refresh', '📡')} <b>OTP monitoring ACTIVE!</b>")
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn(f"{pe('back', '⬅️')} Back to Panels", callback_data="admin_all_panels", style="primary", icon="back"))
        bot.edit_message_text(result_text, message.chat.id, testing_msg.message_id, parse_mode="HTML", reply_markup=markup)
        logger.info(f"Quick add panel: {panel_name} ({panel_type}) - login={login_ok}, sesskey={'yes' if sesskey else 'no'}")
    except Exception as e:
        logger.error(f"Quick add panel error: {e}")
        try:
            bot.edit_message_text(f"{pe('cross', '❌')} <b>Setup failed:</b> {str(e)[:200]}",
                                  message.chat.id, testing_msg.message_id, parse_mode="HTML")
        except Exception:
            bot.send_message(message.chat.id, f"{pe('cross', '❌')} <b>Setup failed:</b> {str(e)[:200]}", parse_mode="HTML")

# ---- Choice SMS admin step handlers ----
@bot.message_handler(func=lambda msg: get_state(msg) == "choice_panel_url" and is_admin(msg.from_user.id))
def set_choice_panel_handler(message):
    url = message.text.strip().rstrip('/')
    set_setting('choice_panel_url', url)
    bot.reply_to(message, f"✅ Panel URL set to: {url}", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "choice_username" and is_admin(msg.from_user.id))
def set_choice_user_handler(message):
    set_setting('choice_username', message.text.strip())
    bot.reply_to(message, "✅ Username set.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "choice_password" and is_admin(msg.from_user.id))
def set_choice_pass_handler(message):
    set_setting('choice_password', message.text.strip())
    bot.reply_to(message, "✅ Password set.", parse_mode="HTML")
    clear_state(message)

# ---- Other admin step handlers ----
@bot.message_handler(func=lambda msg: get_state(msg) == "add_nums_country" and is_admin(msg.from_user.id))
def add_nums_country_handler(message):
    cc = message.text.strip()
    if cc not in COUNTRY_CODES:
        bot.reply_to(message, "❌ Invalid country code.", parse_mode="HTML")
        return
    set_state(message.chat.id, f"add_nums_numbers|{cc}")
    bot.reply_to(message, "Send numbers (one per line or comma separated):")

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), str) and get_state(msg).startswith("add_nums_numbers|") and is_admin(msg.from_user.id))
def add_nums_numbers_handler(message):
    parts = get_state(message).split("|")
    cc = parts[1]
    raw = message.text.strip()
    nums = []
    for n in re.split(r'[\n,]+', raw):
        n_clean = re.sub(r'\D', '', n.strip())
        if n_clean and len(n_clean) >= 5:
            nums.append(n_clean)
    if not nums:
        bot.reply_to(message, "❌ No valid numbers.", parse_mode="HTML")
        return
    # Manual numbers go through the same wizard as an uploaded .txt, so they get
    # an app, a price and a prefix instead of falling back to the global rate.
    ok, folder_name = create_folder("Manual", message.from_user.id)
    if not ok:
        folder_name = "Manual"
    pending = {"folder": folder_name,
               "file_name": f"manual {len(nums)} numbers",
               "groups": {cc: nums}, "skipped": 0,
               "app": "WhatsApp", "price": None, "prefix": detect_prefix(nums)}
    state = {"up_pending": pending, "step": "up_app"}
    _up_store(message.chat.id, message.from_user.id, state)
    bot.reply_to(message,
                 f"{pe('archive', chr(0x1F4E6))} <b>NUMBERS QUEUED</b>\n\n"
                 f"{_flag_for(cc)} <b>Country:</b> "
                 f"{html_mod.escape(str(_country_name(cc)))}\n"
                 f"{pe('stats', chr(0x1F4CA))} <b>Count:</b> {len(nums)}\n"
                 f"{pe('archive', chr(0x1F4C2))} <b>Folder:</b> Manual",
                 parse_mode="HTML")
    show_upload_apps(message.chat.id, None, state)

# ---- Traffic rate management ----
@bot.message_handler(func=lambda msg: get_state(msg) == "add_traffic_rate" and is_admin(msg.from_user.id))
def add_traffic_rate_handler(message):
    """Format: app|country|rate%  e.g.  1xBet|NG|15  — rate applies to OTP payout."""
    raw = message.text.strip()
    clear_state(message)
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) != 3:
        bot.reply_to(message, "\u274c Format: <code>app|country|rate%</code> (e.g. <code>1xBet|NG|15</code>)", parse_mode="HTML")
        return
    app, country, rate_s = parts
    try:
        rate = float(rate_s.rstrip("%"))
        if rate < 0 or rate > 100:
            raise ValueError
    except ValueError:
        bot.reply_to(message, "\u274c Rate must be 0-100.", parse_mode="HTML")
        return
    kind = "app_country"
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("INSERT INTO traffic_rates (kind, name, rate_pct) VALUES (?, ?, ?) "
                  "ON CONFLICT(kind, name) DO UPDATE SET rate_pct=excluded.rate_pct",
                  (kind, f"{app}|{country}", rate))
        conn.commit()
        conn.close()
        bot.reply_to(message, f"\u2705 Traffic rate saved: <b>{app}</b> ({country}) at <b>{rate}%</b>", parse_mode="HTML")
    except Exception as e:
        bot.reply_to(message, f"\u274c Error: {e}", parse_mode="HTML")

def get_traffic_rate(app_name, country):
    """Return % rate for app|country, then app-only, then None."""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT rate_pct FROM traffic_rates WHERE kind='app_country' AND name=?", (f"{app_name}|{country}",))
        r = c.fetchone()
        if not r:
            c.execute("SELECT rate_pct FROM traffic_rates WHERE kind='app_country' AND name LIKE ?", (f"{app_name}|%",))
            r = c.fetchone()
        conn.close()
        return r[0] if r else None
    except Exception:
        return None

@bot.message_handler(func=lambda msg: get_state(msg) == "add_otp_group" and is_admin(msg.from_user.id))
def add_otp_group_handler(message):
    gid = message.text.strip()
    if not gid.startswith("-"):
        gid = "-" + gid.lstrip("-")
    groups = json.loads(get_setting('otp_groups') or '[]')
    if gid not in groups:
        groups.append(gid)
        set_setting('otp_groups', json.dumps(groups))
        bot.reply_to(message, f"✅ Group <code>{gid}</code> added.", parse_mode="HTML")
    else:
        bot.reply_to(message, "ℹ️ Already exists.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "ban_user" and is_admin(msg.from_user.id))
def ban_user_handler(message):
    try:
        uid = int(message.text.strip())
        ban_user(uid)
        bot.reply_to(message, f"✅ User {uid} banned.", parse_mode="HTML")
    except:
        bot.reply_to(message, "❌ Invalid ID.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "unban_user" and is_admin(msg.from_user.id))
def unban_user_handler(message):
    try:
        uid = int(message.text.strip())
        unban_user(uid)
        bot.reply_to(message, f"✅ User {uid} unbanned.", parse_mode="HTML")
    except:
        bot.reply_to(message, "❌ Invalid ID.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), str) and get_state(msg).startswith("admin_add_bal_to|") and is_admin(msg.from_user.id))
def admin_quick_add_bal_handler(message):
    """Quick add balance from user detail view."""
    try:
        uid = int(get_state(message).split("|")[1])
        amt = float(message.text.strip())
        user = get_user(uid)
        if not user:
            bot.reply_to(message, "❌ User not found.", parse_mode="HTML")
            clear_state(message)
            return
        new_bal = credit_user_balance(uid, amt, reason="admin_add")
        clear_state(message)
        bot.reply_to(message, f"✅ Added ${amt:.2f} to <code>{uid}</code>. New balance: ${new_bal:.2f}", parse_mode="HTML")
        try:
            bot.send_message(uid, f"{pe('wallet', '💰')} <b>Balance Updated</b>\n+${amt:.2f}\nNew balance: ${new_bal:.2f}", parse_mode="HTML")
        except Exception:
            pass
    except (ValueError, IndexError):
        bot.reply_to(message, "❌ Send a valid number (e.g. 10)", parse_mode="HTML")
        clear_state(message)


@bot.message_handler(func=lambda msg: isinstance(get_state(msg), str) and get_state(msg).startswith("admin_deduct_from|") and is_admin(msg.from_user.id))
def admin_quick_deduct_handler(message):
    """Quick deduct balance from user detail view."""
    try:
        uid = int(get_state(message).split("|")[1])
        amt = float(message.text.strip())
        user = get_user(uid)
        if not user:
            bot.reply_to(message, "❌ User not found.", parse_mode="HTML")
            clear_state(message)
            return
        ok, new_bal = debit_user_balance(uid, amt, reason="admin_deduct")
        if not ok:
            bot.reply_to(message, f"❌ User has only ${new_bal:.2f}.", parse_mode="HTML")
            clear_state(message)
            return
        clear_state(message)
        bot.reply_to(message, f"✅ Deducted ${amt:.2f} from <code>{uid}</code>. New balance: ${new_bal:.2f}", parse_mode="HTML")
        try:
            bot.send_message(uid, f"{pe('wallet', '💰')} <b>Balance Updated</b>\n-${amt:.2f}\nNew balance: ${new_bal:.2f}", parse_mode="HTML")
        except Exception:
            pass
    except (ValueError, IndexError):
        bot.reply_to(message, "❌ Send a valid number (e.g. 10)", parse_mode="HTML")
        clear_state(message)


@bot.message_handler(func=lambda msg: get_state(msg) == "add_balance" and is_admin(msg.from_user.id))
def add_balance_handler(message):
    parts = message.text.strip().split()
    if len(parts) != 2:
        bot.reply_to(message, "❌ Use: user_id amount", parse_mode="HTML")
        return
    try:
        uid = int(parts[0])
        amt = float(parts[1])
        user = get_user(uid)
        if not user:
            bot.reply_to(message, "❌ User not found.", parse_mode="HTML")
            return
        new_bal = credit_user_balance(uid, amt, reason="admin_add")
        bot.reply_to(message, f"✅ Added ${amt} to user {uid}. New balance: ${new_bal}", parse_mode="HTML")
        try:
            bot.send_message(uid, f"💰 <b>Balance Updated</b>\n+${amt}\nNew balance: ${new_bal}", parse_mode="HTML")
        except:
            pass
    except:
        bot.reply_to(message, "❌ Invalid input.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "deduct_balance" and is_admin(msg.from_user.id))
def deduct_balance_handler(message):
    parts = message.text.strip().split()
    if len(parts) != 2:
        bot.reply_to(message, "❌ Use: user_id amount", parse_mode="HTML")
        return
    try:
        uid = int(parts[0])
        amt = float(parts[1])
        user = get_user(uid)
        if not user:
            bot.reply_to(message, "❌ User not found.", parse_mode="HTML")
            return
        ok, new_bal = debit_user_balance(uid, amt, reason="admin_deduct")
        if not ok:
            bot.reply_to(message, f"❌ User has only ${new_bal:.2f}.", parse_mode="HTML")
            return
        bot.reply_to(message, f"✅ Deducted ${amt} from user {uid}. New balance: ${new_bal}", parse_mode="HTML")
        try:
            bot.send_message(uid, f"💰 <b>Balance Updated</b>\n-${amt}\nNew balance: ${new_bal}", parse_mode="HTML")
        except:
            pass
    except:
        bot.reply_to(message, "❌ Invalid input.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), str) and get_state(msg).startswith("set_any:") and is_admin(msg.from_user.id))
def set_any_setting_handler(message):
    state = get_state(message)
    key = state.split(":", 1)[1]
    clear_state(message)
    if key not in EDITABLE_SETTINGS:
        bot.reply_to(message, "❌ Unknown setting.")
        return
    label, kind = EDITABLE_SETTINGS[key]
    raw = (message.text or "").strip()
    try:
        if kind == 'int':
            val = int(raw)
        elif kind == 'float':
            val = float(raw.replace("$", ""))
            if val < 0:
                raise ValueError
        else:
            val = raw
        set_setting(key, str(val))
        logger.info(f"Admin settings: '{key}' changed to {val}")
        bot.reply_to(message, f"✅ <b>{label}</b> set to: <code>{val}</code>", parse_mode="HTML")
    except ValueError:
        bot.reply_to(message, f"❌ Invalid value for <b>{label}</b>. Expected {'a number' if kind in ('int','float') else 'text'}.", parse_mode="HTML")


@bot.message_handler(func=lambda msg: get_state(msg) == "set_botlink" and is_admin(msg.from_user.id))
def set_botlink_handler(message):
    link = message.text.strip()
    set_setting('bot_link', link)
    bot.reply_to(message, f"✅ Bot link set to: {link}", parse_mode="HTML")
    clear_state(message)


@bot.message_handler(func=lambda msg: get_state(msg) == "set_cooldown" and is_admin(msg.from_user.id))
def set_cooldown_handler(message):
    try:
        val = int(message.text.strip())
        set_setting('cooldown', str(val))
        bot.reply_to(message, f"✅ Cooldown set to {val}s.", parse_mode="HTML")
    except:
        bot.reply_to(message, "❌ Invalid number.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "set_num_req" and is_admin(msg.from_user.id))
def set_num_req_handler(message):
    try:
        val = int(message.text.strip())
        set_setting('num_per_request', str(val))
        bot.reply_to(message, f"✅ Num per request set to {val}.", parse_mode="HTML")
    except:
        bot.reply_to(message, "❌ Invalid number.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "set_support" and is_admin(msg.from_user.id))
def set_support_handler(message):
    link = message.text.strip()
    set_setting('support_link', link)
    bot.reply_to(message, "✅ Support link updated.", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "set_watermark" and is_admin(msg.from_user.id))
def set_watermark_handler(message):
    text = message.text.strip()
    set_setting('watermark', text)
    bot.reply_to(message, f"✅ Watermark set to: {text}", parse_mode="HTML")
    clear_state(message)

@bot.message_handler(func=lambda msg: get_state(msg) == "add_force_channel" and is_admin(msg.from_user.id))
def add_force_channel_handler(message):
    url = message.text.strip()
    if not url.startswith("https://t.me/") and not url.startswith("@"):
        bot.reply_to(message, "❌ Invalid URL.", parse_mode="HTML")
        return
    if add_force_sub_channel(url, "Channel"):
        bot.reply_to(message, "✅ Channel added.", parse_mode="HTML")
    else:
        bot.reply_to(message, "❌ Already exists.", parse_mode="HTML")
    clear_state(message)


# ======================== BROADCAST ========================
def _broadcast_send_one(uid, message, caption):
    """Send one broadcast item to one user, with 429 back-off and a plain-text
    retry. Returns (ok, error).

    Two things this fixes: Telegram's flood limit used to kill the whole run
    after ~30 users, and a single HTML/premium-emoji rejection used to count as
    a failure for every remaining user instead of falling back to plain text.
    """
    def _send_media(send_fn, *args, use_caption=True, plain=False):
        cap = None
        if use_caption and caption:
            cap = strip_html_tags(caption) if plain else caption
        if cap:
            send_fn(uid, *args, caption=cap, parse_mode=None if plain else "HTML")
        else:
            send_fn(uid, *args)

    def _text(plain=False):
        body = strip_html_tags(caption) if plain else caption
        bot.send_message(uid, body, parse_mode=None if plain else "HTML",
                         disable_web_page_preview=True)

    senders = []
    if message.text:
        senders.append(lambda plain=False: _text(plain))
    elif message.photo:
        senders.append(lambda plain=False: _send_media(bot.send_photo, message.photo[-1].file_id, plain=plain))
    elif message.video:
        senders.append(lambda plain=False: _send_media(bot.send_video, message.video.file_id, plain=plain))
    elif message.video_note:
        senders.append(lambda plain=False: _send_media(bot.send_video_note, message.video_note.file_id, use_caption=False))
    elif message.voice:
        senders.append(lambda plain=False: _send_media(bot.send_voice, message.voice.file_id, plain=plain))
    elif message.audio:
        senders.append(lambda plain=False: _send_media(bot.send_audio, message.audio.file_id, plain=plain))
    elif message.document:
        senders.append(lambda plain=False: _send_media(bot.send_document, message.document.file_id, plain=plain))
    elif message.sticker:
        senders.append(lambda plain=False: _send_media(bot.send_sticker, message.sticker.file_id, use_caption=False))
    elif message.animation:
        senders.append(lambda plain=False: _send_media(bot.send_animation, message.animation.file_id, plain=plain))
    if not senders:
        return False, "no sendable content"

    send = senders[0]
    last = "unknown error"
    for attempt in range(3):
        try:
            send()
            return True, ""
        except Exception as e:
            last = str(e)[:200]
            low = last.lower()
            if '429' in last or 'retry after' in low or 'too many requests' in low:
                wait = _retry_after(last)
                logger.warning(f"[BROADCAST] 429 for {uid}, waiting {wait}s")
                time.sleep(wait)
                continue
            if 'parse' in low or 'entit' in low or 'emoji' in low or 'button' in low:
                # Markup was refused - resend the same content as plain text so
                # the user still receives the message.
                try:
                    send(plain=True)
                    return True, ""
                except Exception as e2:
                    last = str(e2)[:200]
            break
    return False, last


@bot.message_handler(func=lambda msg: get_state(msg) == "admin_broadcast_msg" and is_admin(msg.from_user.id),
                     content_types=['text', 'photo', 'video', 'video_note', 'voice', 'audio', 'document', 'sticker', 'animation'])
def broadcast_handler(message):
    """Admin broadcasts ANY content type (text/photo/video/file/etc) to all users.

    Rewritten so a broadcast actually reaches everyone: Telegram's flood limit
    used to stop the loop after ~30 users and every remaining send just failed,
    so the admin saw "Sent: 30, Failed: 400". Now every user gets up to three
    attempts with a real retry_after wait, sends are throttled, and the report
    carries the first genuine error instead of only a count.
    """
    clear_state(message)
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT user_id FROM users WHERE COALESCE(is_banned, 0)=0")
        users = c.fetchall()
        conn.close()
    except Exception as e:
        logger.error(f"broadcast user fetch failed: {e}")
        users = []
    if not users:
        bot.reply_to(message, "\u274c No users to broadcast to.", parse_mode="HTML")
        return

    sent = 0
    failed = 0
    first_err = ""
    caption = ""
    if message.caption:
        caption = "\U0001F4E2 <b>" + html_mod.escape(message.caption) + "</b>"
    if message.text:
        caption = "\U0001F4E2 <b>" + html_mod.escape(message.text.strip()) + "</b>"

    total = len(users)
    logger.info(f"[BROADCAST] starting admin broadcast to {total} users")

    for (uid,) in users:
        ok, err = _broadcast_send_one(uid, message, caption)
        if ok:
            sent += 1
        else:
            failed += 1
            if not first_err and err:
                first_err = err
            logger.warning(f"[BROADCAST] user {uid} failed: {err}")
        # Throttle: Telegram allows ~30 messages/second across the bot.
        time.sleep(0.05)

    logger.info(f"[BROADCAST] done sent={sent} failed={failed} total={total} "
                f"first_error={first_err}")
    report = (pe('checkmark', '\u2705') + " <b>Broadcast Finished</b>\n\n"
              f"Delivered: <b>{sent}</b>/{total}\n"
              f"Failed: <b>{failed}</b>")
    if first_err:
        report += f"\nFirst error: <code>{html_mod.escape(first_err)}</code>"
        if 'blocked' in first_err.lower() or 'chat not found' in first_err.lower():
            report += "\n<i>Those users blocked the bot or never started it.</i>"
    bot.reply_to(message, report, parse_mode="HTML")


# ======================== SMS PANEL ADD HANDLERS ========================
# Admin "Add Panel" wizard — all 4 formats from all_formats.py:
#   captcha | nocaptcha (web login) → api (auto-detected style) → socket (wss)
# Flow: name → format → format-specific fields → config built → panel saved.

def _finish_add_panel(message, password=""):
    """Build the chosen format's config, save the panel, start its forwarder."""
    state = get_state(message) or {}
    name = state.get("panel_name", "Unnamed")
    url = state.get("panel_url", "")
    fmt = (state.get("format") or "captcha").lower()
    login_type = state.get("login_type") or "client"
    username = state.get("panel_username", "")
    if not ALL_FORMATS_OK:
        clear_state(message)
        bot.reply_to(message, "❌ all_formats missing — panel builder unavailable.", parse_mode="HTML")
        return
    if fmt == "api" and not username:
        clear_state(message)
        bot.reply_to(message, "❌ API token missing — restart wizard", parse_mode="HTML")
        return
    try:
        # all_formats.py builds the per-format config
        if fmt == "api":
            _, format_cfg = build_api_panel_config(name, url, username)
            login_type = "api"
            url = format_cfg.get("api_url") or url
        elif fmt == "socket":
            _, format_cfg = build_socket_panel_config(name, url)
            login_type = "socket"
            username = ""
            password = ""
        else:
            _, format_cfg = build_login_panel_config(
                name, url, username, password, no_captcha=(fmt == "nocaptcha"))
        # 7.5 - prove the API credentials work before the panel is persisted.
        if fmt == "api":
            _style = format_cfg.get("api_style")
            _tok = (format_cfg.get("api_token") or username or "").strip()
            _aurl = (format_cfg.get("api_url") or url or "").strip()
            _verr = None
            if not _style or not _aurl:
                _verr = "API style/URL could not be detected"
            else:
                try:
                    import requests as _req
                    _p = dict(api_request_params(_style, _tok))
                    _p["limit"] = "1"
                    _r = _req.get(_aurl, headers=api_auth_headers(_style, _tok),
                                  params=_p, timeout=15)
                    if _r.status_code in (401, 403):
                        _verr = f"auth failed ({_r.status_code}) — check token"
                    elif _r.status_code >= 400:
                        _verr = f"{_style} returned {_r.status_code}"
                except Exception as _ve:
                    _verr = str(_ve)[:80]
            if _verr:
                clear_state(message)
                bot.reply_to(message, "❌ API validation failed: " + _verr + "\nPanel NOT saved.", parse_mode="HTML")
                return
        save_panel_format_config(name, format_cfg)
        # 7.3 - read the config back: a silent write failure would leave the
        # panel listed but its forwarder unable to log in.
        if not get_panel_format_config(name):
            logger.warning(f"[PANEL ADD] {name}: format config read-back EMPTY after save")
        panel_id = save_sms_panel(name, url, login_type, username, password)
        # 7.6 - socket panels must prove the handshake before they survive.
        if fmt == "socket":
            _sok, _serr = False, ""
            try:
                import websocket as _ws
                _wsurl = (format_cfg.get("ws_url") or url or "").strip()
                _wc = _ws.create_connection(_wsurl, timeout=8)
                try:
                    _wc.close()
                except Exception:
                    pass
                _sok = True
            except TypeError:
                _serr = "websocket-client not installed"
            except Exception as _se:
                _serr = str(_se)[:80]
            if not _sok:
                try:
                    delete_sms_panel(panel_id)
                except Exception:
                    pass
                clear_state(message)
                bot.reply_to(message, "❌ socket handshake failed: " + _serr, parse_mode="HTML")
                return
        # 7.4 - re-fetch and start, then record whether it is actually alive.
        panel = get_sms_panel(panel_id)
        if panel and panel[6]:
            try:
                start_panel_forwarder(panel_id)
            except Exception as start_err:
                logger.error(f"Failed to auto-start panel {name}: {start_err}")
        _th = _panel_forwarder_threads.get(panel_id)
        logger.info(f"[PANEL ADD] {name} → forwarder_alive={bool(_th and _th.is_alive())}")
        clear_state(message)
        style_line = ""
        if fmt == "api":
            style_line = pe("info_bw", "ℹ") + " Style: <b>" + str(format_cfg.get("api_style", "")) + "</b>\n"
        markup = types.InlineKeyboardMarkup()
        markup.add(ibtn("View Panels", callback_data="admin_sms_panels", style="success", icon="list"))
        markup.add(ibtn("Back", callback_data="admin_panel", style="primary", icon="back"))
        bot.reply_to(message,
            pe("checkmark", "✅") + " <b>PANEL ADDED!</b>\n\n"
            + pe("info_bw", "ℹ") + " Name: " + name + "\n"
            + pe("link", "🔗") + " URL: <code>" + url + "</code>\n"
            + pe("profile", "👤") + " Type: " + login_type.upper() + "\n"
            + pe("key", "🔑") + " Format: " + fmt.upper() + "\n"
            + style_line
            + (pe("key", "🔑") + " User: <code>" + username + "</code>\n" if username else "")
            + "\nPanel is now active and monitoring for new OTPs.",
            parse_mode="HTML", reply_markup=markup)
    except Exception as e:
        clear_state(message)
        bot.reply_to(message, "❌ Error saving panel: " + str(e), parse_mode="HTML")

@bot.message_handler(func=lambda msg: get_state(msg) == "add_sms_panel_name" and is_admin(msg.from_user.id))
def sms_panel_name_handler(message):
    name = (message.text or "").strip()
    if not name:
        bot.reply_to(message, "❌ Name cannot be empty.", parse_mode="HTML")
        return
    set_state(message.chat.id, {"add_sms_panel_step": "format", "panel_name": name})
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(ibtn("Auto Captcha", callback_data="panel_format|captcha", style="primary", icon="plus"))
    markup.add(ibtn("No Captcha", callback_data="panel_format|nocaptcha", style="success", icon="key"))
    if ALL_FORMATS_OK:
        markup.add(ibtn("API Panel", callback_data="panel_format|api", style="success", icon="key"))
        markup.add(ibtn("Live Socket", callback_data="panel_format|socket", style="primary", icon="link"))
    markup.add(ibtn("Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
    bot.reply_to(message,
        pe("plus", "➕") + " <b>ADD PANEL</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Name: <b>" + html_mod.escape(name) + "</b>\n\n"
        "Step 2: Choose the panel format:",
        parse_mode="HTML", reply_markup=markup)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("add_sms_panel_step") == "login_url" and is_admin(msg.from_user.id))
def sms_panel_login_url_handler(message):
    """captcha / nocaptcha formats: the full login link."""
    state = get_state(message)
    login_url = (message.text or "").strip()
    if not login_url:
        bot.reply_to(message, "❌ Login URL cannot be empty.", parse_mode="HTML")
        return
    if "://" not in login_url:
        login_url = "http://" + login_url
    state["panel_url"] = login_url
    # Resolve the POST target with the same helper the reference wizard uses
    state["signin_url"] = resolve_signin_url(login_url)
    state["add_sms_panel_step"] = "role"
    set_state(message.chat.id, state)
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(ibtn("Agent", callback_data="sms_panel_type|agent", style="primary", icon="admin"))
    markup.add(ibtn("Client", callback_data="sms_panel_type|client", style="primary", icon="profile"))
    markup.add(ibtn("Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
    bot.reply_to(message, pe("info_bw", "ℹ") + " Is this an <b>Agent</b> or <b>Client</b> panel?", parse_mode="HTML", reply_markup=markup)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("add_sms_panel_step") == "api_url" and is_admin(msg.from_user.id))
def sms_panel_api_url_handler(message):
    """api format: the endpoint URL; the style is auto-detected from it."""
    state = get_state(message)
    api_url = (message.text or "").strip()
    if not api_url:
        bot.reply_to(message, "❌ API URL cannot be empty.", parse_mode="HTML")
        return
    if "://" not in api_url:
        api_url = "http://" + api_url
    style = detect_api_style(api_url)
    state["panel_url"] = api_url
    state["api_style"] = style
    state["login_type"] = "api"
    state["add_sms_panel_step"] = "token"
    set_state(message.chat.id, state)
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
    bot.reply_to(message,
        pe("info_bw", "ℹ") + " Detected API style: <b>" + style + "</b>\n\n"
        + pe("key", "🔑") + " Send the API token:",
        parse_mode="HTML", reply_markup=markup)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("add_sms_panel_step") == "ws_url" and is_admin(msg.from_user.id))
def sms_panel_ws_url_handler(message):
    """socket format: the live wss:// endpoint (no credentials needed)."""
    state = get_state(message)
    ws_url = (message.text or "").strip()
    if not ws_url:
        bot.reply_to(message, "❌ WebSocket URL cannot be empty.", parse_mode="HTML")
        return
    if not ws_url.startswith(("ws://", "wss://")):
        if "://" in ws_url:
            bot.reply_to(message, "❌ Send a <b>ws://</b> or <b>wss://</b> URL.", parse_mode="HTML")
            return
        ws_url = "wss://" + ws_url
    state["panel_url"] = ws_url
    state["login_type"] = "socket"
    set_state(message.chat.id, state)
    _finish_add_panel(message, password="")

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("add_sms_panel_step") == "url" and is_admin(msg.from_user.id))
def sms_panel_url_handler(message):
    url = message.text.strip().rstrip("/")
    state = get_state(message)
    state["panel_url"] = url
    state["add_sms_panel_step"] = "type"
    set_state(message.chat.id, state)
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(ibtn("Agent", callback_data="sms_panel_type|agent", style="primary", icon="admin"))
    markup.add(ibtn("Client", callback_data="sms_panel_type|client", style="primary", icon="profile"))
    markup.add(ibtn("API (Dream SMS)", callback_data="sms_panel_type|api", style="success", icon="key"))
    markup.add(ibtn("Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
    bot.reply_to(message, pe("info_bw", "ℹ") + " Is this an Agent, Client, or API panel?", parse_mode="HTML", reply_markup=markup)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("add_sms_panel_step") == "token" and is_admin(msg.from_user.id))
def sms_panel_token_handler(message):
    """API panels: the token IS the username; no password needed."""
    state = get_state(message)
    token = (message.text or "").strip()
    if not token:
        bot.reply_to(message, "❌ Token cannot be empty. Send the API token:", parse_mode="HTML")
        return
    state.setdefault("format", "api")
    state["panel_username"] = token
    state["panel_password"] = ""  # not used by API panels
    set_state(message.chat.id, state)
    _finish_add_panel(message, password="")

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("add_sms_panel_step") == "username" and is_admin(msg.from_user.id))
def sms_panel_username_handler(message):
    state = get_state(message)
    state["panel_username"] = message.text.strip()
    state["add_sms_panel_step"] = "password"
    set_state(message.chat.id, state)
    if state.get("login_type") == "api":
        # API panels: no password needed — go straight to save
        state.setdefault("format", "api")
        _finish_add_panel(message, password="")
        return
    markup = types.InlineKeyboardMarkup()
    markup.add(ibtn("Cancel", callback_data="admin_sms_panels", style="danger", icon="back"))
    bot.reply_to(message, pe("lock", "🔐") + " Send the panel password:", parse_mode="HTML", reply_markup=markup)

@bot.message_handler(func=lambda msg: isinstance(get_state(msg), dict) and get_state(msg).get("add_sms_panel_step") == "password" and is_admin(msg.from_user.id))
def sms_panel_password_handler(message):
    _finish_add_panel(message, password=(message.text or "").strip())

# ======================== ADD ADMIN HANDLER ========================
@bot.message_handler(func=lambda msg: get_state(msg) == "add_new_admin" and is_admin(msg.from_user.id))
def add_admin_handler(message):
    try:
        uid = int(message.text.strip())
        if uid == message.from_user.id:
            bot.reply_to(message, "❌ You are already an admin.", parse_mode="HTML")
            clear_state(message)
            return
        if add_admin(uid):
            markup = types.InlineKeyboardMarkup()
            markup.add(ibtn("View Admins", callback_data="admin_manage_admins", style="success", icon="admin"))
            markup.add(ibtn("Back", callback_data="admin_panel", style="primary", icon="back"))
            bot.reply_to(message,
                pe("checkmark", "✅") + " <b>Admin Added!</b>\n\n"
                + pe("admin", "🛡") + " User <code>" + str(uid) + "</code> is now an admin.",
                parse_mode="HTML", reply_markup=markup)
            try:
                bot.send_message(uid,
                    pe("admin", "🛡") + " <b>You are now an admin!</b>\n\n"
                    "Use /start to access the admin panel.",
                    parse_mode="HTML")
            except:
                pass
        else:
            bot.reply_to(message, "❌ User " + str(uid) + " is already an admin.", parse_mode="HTML")
    except ValueError:
        bot.reply_to(message, "❌ Invalid user ID. Send a numeric ID.", parse_mode="HTML")
    clear_state(message)


# ======================== CHECK USER ========================
def get_otp_count_for_user(user_id):
    """Count OTPs where assigned_to matches user_id."""
    conn = sqlite3.connect(DB_PATH)
    try:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM otp_logs WHERE assigned_to=?", (user_id,))
        return c.fetchone()[0] or 0
    finally:
        conn.close()


def get_user_activity_logs(user_id, limit=20):
    """Fetch recent activity logs for a user."""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute(
            "SELECT action, details, timestamp FROM user_activity WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, limit)
        )
        rows = c.fetchall()
        conn.close()
        return rows
    except Exception as e:
        logger.warning(f"get_user_activity_logs error: {e}")
        return []


def get_user_otp_logs(user_id, limit=10):
    """Fetch recent OTP logs for a user."""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute(
            "SELECT timestamp, number, otp, service FROM otp_logs WHERE assigned_to=? ORDER BY id DESC LIMIT ?",
            (user_id, limit)
        )
        rows = c.fetchall()
        conn.close()
        return rows
    except Exception as e:
        logger.warning(f"get_user_otp_logs error: {e}")
        return []


@bot.message_handler(func=lambda msg: msg.text and msg.text.strip().lower().startswith('/checkuser') and is_admin(msg.from_user.id))
def checkuser_handler(message):
    """Admin command: /checkuser <user_id> — shows balance and OTP count."""
    parts = message.text.strip().split()
    if len(parts) < 2:
        bot.reply_to(message, "❌ Usage: /checkuser <user_id>", parse_mode="HTML")
        return
    try:
        uid = int(parts[1])
    except ValueError:
        bot.reply_to(message, "❌ Invalid user ID.", parse_mode="HTML")
        return

    user = get_user(uid)
    if not user:
        bot.reply_to(message, f"❌ User {uid} not found.", parse_mode="HTML")
        return

    # Extract fields by index: 0=user_id,1=username,2=first_name,3=last_name,
    # 4=country_code,5=assigned_number,6=is_banned,7=private_combo_country,
    # 8=join_date,9=last_active,10=balance,11=remove_cc
    username = user[1] or ""
    first_name = user[2] or ""
    country_code = user[4] or "N/A"
    assigned_number = user[5] or "None"
    is_banned = "Yes" if user[6] else "No"
    balance = user[10] if user[10] is not None else 0.0
    otp_count = get_otp_count_for_user(uid)

    display_name = first_name if first_name else (f"@{username}" if username else str(uid))
    username_display = f"@{username}" if username else "N/A"

    text = (
        f"👤 <b>User Info</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"📛 Name: {display_name}\n"
        f"👤 Username: {username_display}\n"
        f"{country_flag(country_code)} Country: {html_mod.escape(str(country_code))}\n"
        f"📱 Number: {assigned_number}\n"
        f"💰 Balance: ${balance}\n"
        f"📊 OTPs Received: {otp_count}\n"
        f"🚫 Banned: {is_banned}\n"
        f"━━━━━━━━━━━━━━━"
    )

    bot.reply_to(message, text, parse_mode="HTML")


def send_otp_to_admin(timestamp, number, otp, service="", country="", full_msg=""):
    """Forward one incoming SMS to admin(s) in real-time with premium emojis.

    Code-less messages are forwarded too (labelled as such) instead of showing
    an empty <code></code> tag. The body is quoted, trimmed to fit one message.
    """
    if get_setting('realtime_otp_admin') != '1':
        return
    admins = get_all_admins()
    if not admins:
        return
    has_code = has_otp_code(otp)
    otp_display = str(otp or "").strip()
    if has_code and len(otp_display) == 6 and '-' not in otp_display:
        otp_display = f"{otp_display[:3]}-{otp_display[3:]}"
    service_upper = html_mod.escape(str(service or "UNKNOWN").upper())
    owner_line = ""
    try:
        pd = re.sub(r'\D', '', str(number))
        if len(pd) >= 7:
            mu = get_user_by_number(pd)
            if mu:
                owner_line = pe('people', '\U0001F465') + " <b>User:</b> " + html_mod.escape(get_user_display(mu)) + "\n"
    except Exception:
        pass
    body = re.sub(r'\s+', ' ', str(full_msg or '')).strip()
    if len(body) > 700:
        body = body[:700].rstrip() + '...'
    code_line = (f"{pe('key', '🔑')} <b>Code:</b> <code>{html_mod.escape(otp_display)}</code>"
                 if has_code else
                 f"{pe('envelope', '✉️')} <b>Code:</b> none (message without a code)")
    body_block = (f"\n{pe('envelope', '✉️')} <b>SMS:</b>\n<blockquote>{html_mod.escape(body)}</blockquote>"
                  if body else "")
    rt_msg = (
        f"{pe('fire', '🔥')} <b>LIVE OTP {pe('fire', '🔥')}</b>\n"
        f"\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n"
        f"{pe('phone', '📞')} <b>Number:</b> <code>{html_mod.escape(str(number or ''))}</code>\n"
        f"{owner_line}"
        f"{pe('star', '⭐')} <b>Service:</b> {service_upper}\n"
        f"{pe('earth', '🌍')} <b>Country:</b> {country_flag(country)} {html_mod.escape(str(country or 'Unknown'))}\n"
        f"{code_line}\n"
        f"{pe('calendar', '📅')} <b>Time:</b> {html_mod.escape(str(timestamp or ''))}"
        f"{body_block}"
    )
    for admin_id in admins:
        try:
            bot.send_message(admin_id, rt_msg, parse_mode="HTML")
        except Exception as send_err:
            logger.debug(f"[ADMIN OTP] send failed to {admin_id}: {send_err}")

# =========================== MAIN ===========================
def periodic_cleanup():
    """Background thread that cleans up old seen_otps every 6 hours."""
    while True:
        try:
            time.sleep(6 * 3600)  # 6 hours
            cleanup_old_seen_otps(days=7)
            count = seen_otps_count()
            logger.info(f"Periodic cleanup done. seen_otps table: {count} entries")
        except Exception as e:
            logger.error(f"Periodic cleanup error: {e}")

def _run_label_backfill_once():
    """Repair legacy "unknown" app names once, in the background."""
    try:
        if str(get_setting('app_labels_v2_done') or '') == '1':
            return
        st = backfill_app_labels()
        set_setting('app_labels_v2_done', '1')
        logger.info(f"[LABELS] one-time repair finished: {st}")
    except Exception as e:
        logger.warning(f"[LABELS] one-time repair skipped: {e}")


def main():
    # Log DB status on startup
    try:
        otp_count = get_total_otp_count()
        seen_count = seen_otps_count()
        logger.info(f"Startup DB status: {otp_count} OTP logs, {seen_count} seen hashes in DB")
    except Exception as e:
        logger.warning(f"Startup DB check failed: {e}")

    threading.Thread(target=_run_label_backfill_once, daemon=True).start()
    threading.Thread(target=monitor_loop, daemon=True).start()
    threading.Thread(target=start_choice_sms, daemon=True).start()
    threading.Thread(target=periodic_cleanup, daemon=True).start()
    threading.Thread(target=temp_email_watcher_loop, daemon=True).start()
    # Temp Numbers API forwarder (token API -> OTP groups). Import-safe: no
    # network at import, validation happens inside run().
    # Skipped when the admin added a panel for the same endpoint: the panel
    # forwarder already polls it, and both posting would double every OTP.
    try:
        from temp_numbers_api_forwarder import API_URL as _TEMP_API_URL, run as temp_api_forwarder_run
        if _endpoint_covered_by_panel(_TEMP_API_URL):
            logger.info("Temp Numbers API forwarder not started: an admin-added "
                        "panel already covers %s", _TEMP_API_URL)
        else:
            threading.Thread(target=temp_api_forwarder_run, daemon=True,
                             name="temp-api-forwarder").start()
    except Exception as e:
        logger.error(f"Temp Numbers API forwarder failed to start: {e}")
    # Konekta API forwarder (token API -> OTP groups). Import-safe: no
    # network at import, validation happens inside run().
    try:
        from konekta_api_forwarder import run as konekta_forwarder_run
        threading.Thread(target=konekta_forwarder_run, daemon=True,
                         name="konekta-forwarder").start()
    except Exception as e:
        logger.error(f"Konekta forwarder failed to start: {e}")
    # Start forwarders for all admin-added SMS panels
    try:
        start_all_panel_forwarders()
    except Exception as e:
        logger.error(f"Failed to start panel forwarders: {e}")
    logger.info("Forwarders started (IVASMS + Choice SMS + Panels + cleanup)")
    logger.info("Bot polling started.")
    bot.infinity_polling()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Bot stopped.")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        traceback.print_exc()
        sys.exit(1)
