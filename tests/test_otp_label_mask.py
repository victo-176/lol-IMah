#!/usr/bin/env python3
"""Regression coverage for stock-folder labels, long app names, and OTP masks."""
import json
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot
import premium_emoji

tmp = tempfile.mkdtemp()
bot.DB_PATH = os.path.join(tmp, "bot.db")
bot.init_db()
conn = sqlite3.connect(bot.DB_PATH)
conn.execute(
    "INSERT INTO combos (country_code, combo_index, numbers, app_name, folder_name) "
    "VALUES ('NG', 1, ?, ?, ?)",
    (json.dumps(["2348012345678"]), "VeryLongAppNameThatShouldBeShortened", "All In One"),
)
conn.commit()
conn.close()
bot.invalidate_app_lookup()

expected_app = "VeryLongAppNameThatShou…"
label = bot.normalize_app_label("All In One", number="+2348012345678")
if label != expected_app:
    raise SystemExit(f"folder label not replaced with shortened app name: {label!r}")

numeric_sender = bot.normalize_app_label(
    "Unknown", number="+591612345678", service_hint="14154981865"
)
if numeric_sender != "14154981865":
    raise SystemExit(f"numeric sender ID was not preserved: {numeric_sender!r}")

folder_without_matching_number = bot.normalize_app_label(
    "All In One",
    sms_text="WhatsApp verification code: 123456",
    number="+591612345678",
)
if folder_without_matching_number != "WhatsApp":
    raise SystemExit(
        "stock folder name was shown instead of the service from the SMS: "
        f"{folder_without_matching_number!r}"
    )

bot.log_traffic("14154981865", "Nigeria")
traffic_rows, _traffic_total = bot.get_traffic_rows()
if not traffic_rows or traffic_rows[0][0] != "14154981865":
    raise SystemExit(
        "numeric sender ID was collapsed to SMS in traffic: "
        f"{traffic_rows!r}"
    )

dm_text, _ = bot.build_otp_card(
    "+2348012345678", "123456", "All In One", "NG", price=0.1, balance=5.0
)
if expected_app not in dm_text:
    raise SystemExit(f"DM card did not display shortened app name: {dm_text!r}")
if dm_text.count('emoji-id="5411225014148014586">🔴</tg-emoji>') != 4:
    raise SystemExit(f"DM card does not use four premium red dots: {dm_text!r}")

group_text, keyboard = premium_emoji.build_otp_group_message(
    "+2348012345678", "123456", "A" * 100, "NG"
)
if group_text.count('emoji-id="5411225014148014586">🔴</tg-emoji>') != 4:
    raise SystemExit(f"group number does not use four premium red dots: {group_text!r}")

copy_label = keyboard["inline_keyboard"][0][0]["text"]
if len(copy_label) > 64 or not copy_label.endswith(" | 123456"):
    raise SystemExit(f"long app name was not shortened safely: {copy_label!r}")

print("PASS: folder labels resolve to shortened stock app names")
print("PASS: numeric sender IDs are preserved and folder names are not shown as services")
print("PASS: traffic screen displays numeric sender IDs instead of SMS")
print("PASS: bot DM and shared group number masks use premium red dots")
print("PASS: long group app names are shortened within Telegram button limits")
