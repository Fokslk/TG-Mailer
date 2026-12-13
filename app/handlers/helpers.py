from __future__ import annotations

from contextlib import suppress
from typing import Any

from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.exceptions import TelegramBadRequest

from app.db import Database
from app.services.broadcast import BroadcastService
from app.utils.text import escape


def display_name(account: Any) -> str:
    return str(account["first_name"] or account["username"] or account["phone"])


def account_telegram(account: Any) -> str:
    if account["username"]:
        return f"@{account['username']}"
    if account["tg_user_id"]:
        return f"ID {account['tg_user_id']}"
    return "—"


def status_label(status: str) -> str:
    return {
        "active": "✅ активен",
        "error": "⚠️ ошибка авторизации",
        "inactive": "⏸ отключён",
    }.get(status, status)


async def account_card_text(
    db: Database,
    account: Any,
    broadcast: BroadcastService,
) -> str:
    account_id = int(account["id"])
    owner_id = int(account["owner_id"])
    number = await db.get_account_number(account_id, owner_id) or account_id
    groups_count = await db.count_groups(account_id)
    templates_count = await db.count_templates(account_id)
    account_settings = await db.get_account_settings(account_id)
    if account_settings is None:
        cooldown = "—"
    else:
        low = int(account_settings["cooldown_min"])
        high = int(account_settings["cooldown_max"])
        cooldown = f"{low} сек." if low == high else f"{low}–{high} сек."

    running = "▶️ идёт" if broadcast.is_running(account_id) else "⏹ остановлена"
    return (
        f"<b>👤 Аккаунт #{number}</b>\n"
        f"Телефон: <code>{escape(account['phone'])}</code>\n"
        f"Telegram: {escape(account_telegram(account))}\n"
        f"Статус: {status_label(str(account['status']))}\n\n"
        f"Групп: <b>{groups_count}</b>\n"
        f"Шаблонов: <b>{templates_count}</b>\n"
        f"КД между сообщениями: <b>{escape(cooldown)}</b>\n"
        f"Рассылка: <b>{running}</b>"
    )


async def send_or_edit(
    event: Message | CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    if isinstance(event, CallbackQuery):
        with suppress(Exception):
            await event.answer()
        try:
            await event.message.edit_text(
                text,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
            await event.message.answer(
                text,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
        return

    await event.answer(
        text,
        reply_markup=reply_markup,
        disable_web_page_preview=True,
    )


def account_not_found_text() -> str:
    return "Аккаунт не найден. Обновите список аккаунтов."
