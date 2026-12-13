from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.db import Database
from app.handlers.helpers import (
    account_card_text,
    account_not_found_text,
    display_name,
    send_or_edit,
)
from app.keyboards import (
    account_card_keyboard,
    cancel_reply_keyboard,
    cooldown_keyboard,
    main_reply_keyboard,
)
from app.services.broadcast import BroadcastService
from app.states import Cooldown
from app.utils.text import escape, parse_cooldown

router = Router()


def _id_from_callback(data: str) -> int:
    return int(data.rsplit(":", 1)[1])


def _format(low: int, high: int) -> str:
    return f"{low} сек." if low == high else f"{low}–{high} сек."


async def _render_cooldown(
    event: Message | CallbackQuery,
    db: Database,
    account_id: int,
    owner_id: int,
) -> None:
    account = await db.get_account(account_id, owner_id)
    settings = await db.get_account_settings(account_id)
    if account is None or settings is None:
        await send_or_edit(event, account_not_found_text())
        return
    low = int(settings["cooldown_min"])
    high = int(settings["cooldown_max"])
    await send_or_edit(
        event,
        f"<b>⏱ КД</b>\n\n"
        f"Аккаунт: <b>{escape(display_name(account))}</b>\n"
        f"Текущий КД: <b>{_format(low, high)}</b>\n\n"
        "Это пауза между сообщениями при рассылке. Укажите одно число или "
        "диапазон — тогда пауза выбирается случайно.",
        cooldown_keyboard(account_id),
    )


@router.callback_query(F.data.startswith("cd:menu:"))
async def cooldown_menu(callback: CallbackQuery, db: Database) -> None:
    await _render_cooldown(
        callback,
        db,
        _id_from_callback(callback.data or ""),
        callback.from_user.id,
    )


@router.callback_query(F.data.startswith("cd:set:"))
async def cooldown_start(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    account_id = _id_from_callback(callback.data or "")
    account = await db.get_account(account_id, callback.from_user.id)
    settings = await db.get_account_settings(account_id)
    if account is None or settings is None:
        await send_or_edit(callback, account_not_found_text())
        return
    low = int(settings["cooldown_min"])
    high = int(settings["cooldown_max"])
    await callback.answer()
    await state.set_state(Cooldown.value)
    await state.update_data(account_id=account_id)
    await callback.message.answer(
        "<b>Изменение КД</b>\n\n"
        f"Сейчас: <b>{_format(low, high)}</b>\n"
        "Отправьте паузу в секундах: <code>30</code> или диапазон "
        "<code>30-90</code>.",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(StateFilter(Cooldown.value))
async def cooldown_value(
    message: Message,
    state: FSMContext,
    db: Database,
    broadcast: BroadcastService,
    is_admin: bool = False,
) -> None:
    data = await state.get_data()
    account_id = int(data.get("account_id", 0))
    if await db.get_account(account_id, message.from_user.id) is None:
        await state.clear()
        await message.answer(account_not_found_text())
        return
    parsed = parse_cooldown(message.text or "")
    if parsed is None:
        await message.answer(
            "Неверный формат. Отправьте <code>30</code> или <code>30-90</code>.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    low, high = parsed
    await db.update_cooldown(account_id, low, high)
    await state.clear()
    await message.answer(
        f"✅ КД обновлён: {_format(low, high)}.",
        reply_markup=main_reply_keyboard(is_admin),
    )
    account = await db.get_account(account_id, message.from_user.id)
    if account is not None:
        text = await account_card_text(db, account, broadcast)
        await message.answer(text, reply_markup=account_card_keyboard(account_id))
