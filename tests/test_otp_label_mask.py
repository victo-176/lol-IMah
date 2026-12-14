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
print("PASS: bot DM and shared group number masks use premium red dots")
print("PASS: long group app names are shortened within Telegram button limits")
