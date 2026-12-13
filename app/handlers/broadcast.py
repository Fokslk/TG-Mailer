from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db import Database
from app.handlers.helpers import (
    account_card_text,
    account_not_found_text,
    display_name,
    send_or_edit,
)
from app.keyboards import account_card_keyboard
from app.services.broadcast import BroadcastService
from app.utils.text import escape
from app.utils.time import format_dt

router = Router()


def _id_from_callback(data: str) -> int:
    return int(data.rsplit(":", 1)[1])


async def _render_account(
    event: CallbackQuery,
    db: Database,
    broadcast: BroadcastService,
    account_id: int,
    owner_id: int,
) -> None:
    account = await db.get_account(account_id, owner_id)
    if account is None:
        await send_or_edit(event, account_not_found_text())
        return
    text = await account_card_text(db, account, broadcast)
    await send_or_edit(event, text, account_card_keyboard(account_id))


@router.callback_query(F.data.startswith("bc:start:"))
async def broadcast_start(
    callback: CallbackQuery,
    db: Database,
    broadcast: BroadcastService,
) -> None:
    account_id = _id_from_callback(callback.data or "")
    if await db.get_account(account_id, callback.from_user.id) is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        return
    ok, message = await broadcast.start(account_id)
    await callback.answer(message, show_alert=not ok)
    if ok:
        await _render_account(callback, db, broadcast, account_id, callback.from_user.id)


@router.callback_query(F.data.startswith("bc:stop:"))
async def broadcast_stop(
    callback: CallbackQuery,
    db: Database,
    broadcast: BroadcastService,
) -> None:
    account_id = _id_from_callback(callback.data or "")
    if await db.get_account(account_id, callback.from_user.id) is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        return
    stopped = await broadcast.stop(account_id)
    await callback.answer(
        "Рассылка остановлена." if stopped else "Рассылка уже не идёт.",
        show_alert=not stopped,
    )
    await _render_account(callback, db, broadcast, account_id, callback.from_user.id)


@router.callback_query(F.data.startswith("bc:stats:"))
async def broadcast_stats(callback: CallbackQuery, db: Database) -> None:
    account_id = _id_from_callback(callback.data or "")
    account = await db.get_account(account_id, callback.from_user.id)
    if account is None:
        await send_or_edit(callback, account_not_found_text())
        return
    tz_name = await db.get_timezone()
    runs, sent, failed = await db.get_broadcast_totals(account_id)
    recent = await db.get_recent_broadcasts(account_id, limit=5)

    lines = [
        f"<b>📊 Статистика аккаунта {escape(display_name(account))}</b>",
        "",
        f"Кругов рассылки: <b>{runs}</b>",
        f"Отправлено: <b>{sent}</b>",
        f"Ошибок: <b>{failed}</b>",
    ]
    if recent:
        lines.append("")
        lines.append("<b>Последние круги:</b>")
        for item in recent:
            started = format_dt(item["started_at"], tz_name, "%d.%m %H:%M")
            status = {
                "running": "идёт",
                "done": "завершена",
                "stopped": "остановлена",
                "error": "ошибка",
            }.get(str(item["status"]), str(item["status"]))
            lines.append(
                f"• {started} — {status}: отправлено {item['sent']}, ошибок {item['failed']}"
            )
    else:
        lines.append("")
        lines.append("Рассылок ещё не было.")

    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ К аккаунту", callback_data=f"acc:view:{account_id}")
    builder.adjust(1)
    keyboard: InlineKeyboardMarkup = builder.as_markup()
    await send_or_edit(callback, "\n".join(lines), keyboard)
