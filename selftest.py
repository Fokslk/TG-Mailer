from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.db import Database
from app.handlers import accounts as accounts_handlers
from app.handlers import cooldown as cooldown_handlers
from app.handlers import groups as groups_handlers
from app.handlers import settings as settings_handlers
from app.handlers import templates as templates_handlers
from app.handlers.helpers import account_card_text
from app.keyboards import (
    account_card_keyboard,
    accounts_keyboard,
    code_keypad,
    cooldown_keyboard,
    groups_keyboard,
    main_inline_keyboard,
    main_reply_keyboard,
    settings_keyboard,
    templates_keyboard,
    timezones_keyboard,
)
from app.utils.text import extract_code, normalize_phone, parse_cooldown, short


class FakeBroadcast:
    async def start(self, account_id: int) -> tuple[bool, str]:
        return True, "ok"

    def is_running(self, account_id: int) -> bool:
        return False


async def main() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="mailer_selftest_"))
    db = Database(tmp_dir / "test.db", default_timezone="Europe/Moscow")
    await db.connect()

    account_id = await db.add_account(
        phone="+79990000000",
        session_name="acc_selftest",
        tg_user_id=123456789,
        username="selftest",
        first_name="Self Test",
    )
    assert await db.get_account(account_id) is not None

    await db.add_group(account_id, -1001234567890, "Test Group", "testgroup", 999, "channel")
    await db.add_template(account_id, "Привет!")
    assert await db.count_groups(account_id) == 1
    assert await db.count_templates(account_id) == 1

    account_settings = await db.get_account_settings(account_id)
    assert account_settings is not None
    assert account_settings["cooldown_min"] == 30

    await db.update_cooldown(account_id, 10, 20)
    assert (await db.get_account_settings(account_id))["cooldown_max"] == 20

    broadcast_id = await db.create_broadcast(account_id, 1)
    await db.log_broadcast(broadcast_id, account_id, 1, "Test Group", "sent", None)
    await db.finish_broadcast(broadcast_id, "done", 1, 0)
    runs, sent, failed = await db.get_broadcast_totals(account_id)
    assert (runs, sent, failed) == (1, 1, 0)
    assert len(await db.get_recent_broadcasts(account_id)) == 1

    assert normalize_phone("8 (999) 000-00-00") == "+79990000000"
    assert extract_code("64351") == "64351"
    assert extract_code("Login code: 12345. Do not give this code to anyone.") == "12345"
    progress = accounts_handlers._code_progress("Введите код", "64351")
    assert "64351" not in progress
    assert "●●●●●" in progress
    assert parse_cooldown("30-90") == (30, 90)
    assert parse_cooldown("45") == (45, 45)
    assert short("a" * 50, 10).endswith("…")

    accounts = await db.get_accounts()
    card = await account_card_text(
        db,
        await db.get_account(account_id),
        FakeBroadcast(),
    )
    assert "Аккаунт #" in card
    assert "Test Group" not in card

    main_inline_keyboard()
    main_reply_keyboard()
    code_keypad()
    cooldown_keyboard(account_id)
    accounts_keyboard(accounts)
    account_card_keyboard(account_id)
    groups_keyboard(account_id, await db.get_groups(account_id))
    templates_keyboard(account_id, await db.get_templates(account_id))
    settings_keyboard("Europe/Moscow")
    timezones_keyboard("Europe/Moscow")

    fake_message = SimpleNamespace(answer=AsyncMock())
    await accounts_handlers._render_accounts(fake_message, db)
    assert "Аккаунты" in fake_message.answer.await_args.args[0]

    await accounts_handlers._render_account(
        fake_message, db, FakeBroadcast(), account_id
    )
    assert "Аккаунт #" in fake_message.answer.await_args.args[0]

    await groups_handlers._render_groups(fake_message, db, account_id)
    await templates_handlers._render_templates(fake_message, db, account_id)
    await cooldown_handlers._render_cooldown(fake_message, db, account_id)
    await settings_handlers._render_settings(fake_message, db)

    await db.delete_account(account_id)
    readded_id = await db.add_account(
        phone="+79990000001",
        session_name="acc_selftest_2",
        tg_user_id=None,
        username=None,
        first_name="Readded",
    )
    assert readded_id != account_id
    readded_card = await account_card_text(
        db,
        await db.get_account(readded_id),
        FakeBroadcast(),
    )
    assert "Аккаунт #1" in readded_card

    await db.close()
    print("SELFTEST OK")
    print(f"temp db: {tmp_dir}")


if __name__ == "__main__":
    asyncio.run(main())
