#!/usr/bin/env python3
"""Verify OTP credit deduplication is scoped and atomic."""
import os
import sqlite3
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot  # noqa: E402


def main():
    with tempfile.TemporaryDirectory(prefix="otp-credit-test-") as tmp:
        bot.DB_PATH = os.path.join(tmp, "test.db")
        bot.init_db()
        user_id = 781234
        otp = "111111"
        bot.credit_otp_for_user(user_id, "263771111111", "WhatsApp", otp, price=0.01)
        bot.credit_otp_for_user(user_id, "+263771111111", "WhatsApp", otp, price=0.01)
        bot.credit_otp_for_user(user_id, "+263772222222", "WhatsApp", otp, price=0.01)
        assert abs(bot.get_balance(user_id) - 0.02) < 1e-8

        errors = []

        def credit_duplicate():
            try:
                bot.credit_otp_for_user(
                    user_id, "+263773333333", "WhatsApp", "222222", price=0.01)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=credit_duplicate) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors, errors
        assert abs(bot.get_balance(user_id) - 0.03) < 1e-8
        with sqlite3.connect(bot.DB_PATH) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM balance_ledger WHERE user_id=? AND otp='222222'",
                (user_id,),
            ).fetchone()[0]
        assert count == 1, count
    print("PASS: number-scoped and concurrent OTP credit deduplication")


if __name__ == "__main__":
    main()
