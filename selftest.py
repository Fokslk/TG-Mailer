from __future__ import annotations

import asyncio
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.db import Database
from app.handlers import accounts as accounts_handlers
from app.handlers import cooldown as cooldown_handlers
from app.handlers import groups as groups_handlers
from app.handlers import payment as payment_handlers
from app.handlers import settings as settings_handlers
from app.handlers import templates as templates_handlers
from app.handlers.helpers import account_card_text
from app.keyboards import (
    account_card_keyboard,
    accounts_keyboard,
    admin_keyboard,
    admin_users_keyboard,
    code_keypad,
    cooldown_keyboard,
    groups_keyboard,
    main_inline_keyboard,
    main_reply_keyboard,
    payment_keyboard,
    settings_keyboard,
    templates_keyboard,
    timezones_keyboard,
)
from app.services.access import (
    subscription_active,
    subscription_label,
)
from app.utils.text import extract_code, normalize_phone, parse_cooldown, short
from app.utils.time import from_iso, to_iso, utc_now


class FakeBroadcast:
    async def start(self, account_id: int) -> tuple[bool, str]:
        return True, "ok"

    def is_running(self, account_id: int) -> bool:
        return False


async def main() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="mailer_selftest_"))
    db = Database(tmp_dir / "test.db", default_timezone="Europe/Moscow")
    await db.connect()

    await db.upsert_user(1001, "owner_one", "Owner One")
    await db.upsert_user(1002, "owner_two", "Owner Two")
    assert await db.find_user("@OWNER_ONE") is not None
    assert await db.find_user("1002") is not None
    assert await db.get_user_by_username("missing") is None

    first_id = await db.add_account(
        owner_id=1001,
        phone="+79990000000",
        session_name="acc_selftest",
        tg_user_id=123456789,
        username="selftest",
        first_name="Self Test",
    )
    second_id = await db.add_account(
        owner_id=1001,
        phone="+79990000002",
        session_name="acc_selftest_second",
        tg_user_id=None,
        username=None,
        first_name="Second",
    )
    other_id = await db.add_account(
        owner_id=1002,
        phone="+79990000003",
        session_name="acc_selftest_other",
        tg_user_id=None,
        username=None,
        first_name="Other",
    )
    assert len(await db.get_accounts(1001)) == 2
    assert len(await db.get_accounts(1002)) == 1
    assert await db.get_account(other_id, 1001) is None
    assert await db.get_account(first_id, 1002) is None
    assert await db.get_account_number(second_id, 1001) == 2
    assert await db.get_account_number(other_id, 1002) == 1

    orphan_id = await db.add_account(
        owner_id=0,
        phone="+79990000004",
        session_name="acc_selftest_orphan",
        tg_user_id=None,
        username=None,
        first_name="Orphan",
    )
    assert await db.claim_orphan_accounts(9999) == 1
    assert await db.get_account(orphan_id, 9999) is not None

    await db.add_group(first_id, -1001234567890, "Test Group", "testgroup", 999, "channel")
    await db.add_template(first_id, "Привет!")
    assert await db.count_groups(first_id) == 1
    assert await db.count_templates(first_id) == 1

    account_settings = await db.get_account_settings(first_id)
    assert account_settings is not None
    assert account_settings["cooldown_min"] == 30

    await db.update_cooldown(first_id, 10, 20)
    assert (await db.get_account_settings(first_id))["cooldown_max"] == 20

    broadcast_id = await db.create_broadcast(first_id, 1)
    await db.log_broadcast(broadcast_id, first_id, 1, "Test Group", "sent", None)
    await db.finish_broadcast(broadcast_id, "done", 1, 0)
    runs, sent, failed = await db.get_broadcast_totals(first_id)
    assert (runs, sent, failed) == (1, 1, 0)
    assert len(await db.get_recent_broadcasts(first_id)) == 1

    until = await db.add_subscription_days(1001, 2)
    assert subscription_active(until)
    assert subscription_label(until, "Europe/Moscow").startswith("активна до")
    assert subscription_label(None, "Europe/Moscow") == "не активна"
    before = from_iso(until)
    assert await db.apply_payment("charge-1", 1001, 1, 50) is True
    assert await db.apply_payment("charge-1", 1001, 1, 50) is False
    user = await db.get_user(1001)
    assert user is not None
    assert from_iso(str(user["subscription_until"])) > before
    assert await db.apply_payment("charge-2", 1003, 1, 50) is True
    assert await db.get_user(1003) is not None

    expired = to_iso(utc_now() - timedelta(days=1))
    await db.conn.execute(
        "UPDATE users SET subscription_until = ? WHERE user_id = ?",
        (expired, 1002),
    )
    await db.conn.commit()
    assert subscription_active(expired) is False
    assert subscription_label(expired, "Europe/Moscow").startswith("истекла")

    days, error = payment_handlers.validate_payload("sub:1001:7", 1001, 350, "XTR")
    assert days == 7 and error is None
    assert payment_handlers.validate_payload("sub:1002:7", 1001, 350, "XTR")[0] is None
    assert payment_handlers.validate_payload("sub:1001:7", 1001, 300, "XTR")[0] is None
    assert payment_handlers.validate_payload("sub:1001:3", 1001, 150, "XTR")[0] is None

    assert normalize_phone("8 (999) 000-00-00") == "+79990000000"
    assert extract_code("64351") == "64351"
    assert extract_code("Login code: 12345. Do not give this code to anyone.") == "12345"
    progress = accounts_handlers._code_progress("Введите код", "64351")
    assert "64351" not in progress
    assert "●●●●●" in progress
    assert parse_cooldown("30-90") == (30, 90)
    assert parse_cooldown("45") == (45, 45)
    assert short("a" * 50, 10).endswith("…")

    accounts = await db.get_accounts(1001)
    card = await account_card_text(
        db,
        await db.get_account(first_id, 1001),
        FakeBroadcast(),
    )
    assert "Аккаунт #1" in card
    assert "Test Group" not in card
    other_card = await account_card_text(
        db,
        await db.get_account(other_id, 1002),
        FakeBroadcast(),
    )
    assert "Аккаунт #1" in other_card

    main_inline_keyboard()
    main_inline_keyboard(True)
    main_reply_keyboard()
    main_reply_keyboard(True)
    payment_keyboard()
    payment_keyboard(True)
    admin_keyboard()
    admin_users_keyboard()
    code_keypad()
    cooldown_keyboard(first_id)
    accounts_keyboard(accounts)
    account_card_keyboard(first_id)
    groups_keyboard(first_id, await db.get_groups(first_id))
    templates_keyboard(first_id, await db.get_templates(first_id))
    settings_keyboard("Europe/Moscow")
    timezones_keyboard("Europe/Moscow")

    fake_message = SimpleNamespace(answer=AsyncMock())
    await accounts_handlers._render_accounts(fake_message, db, 1001)
    assert "Аккаунты" in fake_message.answer.await_args.args[0]

    await accounts_handlers._render_account(
        fake_message, db, FakeBroadcast(), second_id, 1001
    )
    assert "Аккаунт #2" in fake_message.answer.await_args.args[0]

    await accounts_handlers._render_account(
        fake_message, db, FakeBroadcast(), other_id, 1001
    )
    assert "не найден" in fake_message.answer.await_args.args[0]

    await groups_handlers._render_groups(fake_message, db, first_id, 1001)
    await templates_handlers._render_templates(fake_message, db, first_id, 1001)
    await cooldown_handlers._render_cooldown(fake_message, db, first_id, 1001)
    await settings_handlers._render_settings(fake_message, db)

    assert await db.count_users() >= 3
    assert await db.count_active_users(to_iso(utc_now())) >= 2
    assert await db.count_accounts() >= 4

    await db.delete_account(second_id, 1001)
    assert await db.get_account(second_id, 1001) is None
    fresh_id = await db.add_account(
        owner_id=1004,
        phone="+79990000005",
        session_name="acc_selftest_fresh",
        tg_user_id=None,
        username=None,
        first_name="Fresh",
    )
    await db.delete_account(fresh_id, 1004)
    readded_id = await db.add_account(
        owner_id=1004,
        phone="+79990000006",
        session_name="acc_selftest_readded",
        tg_user_id=None,
        username=None,
        first_name="Readded",
    )
    readded_card = await account_card_text(
        db,
        await db.get_account(readded_id, 1004),
        FakeBroadcast(),
    )
    assert "Аккаунт #1" in readded_card

    await db.close()
    print("SELFTEST OK")
    print(f"temp db: {tmp_dir}")


if __name__ == "__main__":
    asyncio.run(main())
