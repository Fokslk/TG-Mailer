from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config import Settings
from app.db import Database
from app.handlers.helpers import send_or_edit
from app.keyboards import (
    cancel_reply_keyboard,
    main_reply_keyboard,
    settings_keyboard,
    timezones_keyboard,
)
from app.states import DefaultCooldown
from app.utils.text import escape, parse_cooldown

router = Router()


def _is_admin(user_id: int, settings: Settings) -> bool:
    return user_id in settings.admin_ids


async def _render_settings(event: Message | CallbackQuery, db: Database) -> None:
    tz_name = await db.get_timezone()
    low, high = await db.get_default_cooldown()
    cooldown = f"{low} сек." if low == high else f"{low}–{high} сек."
    text = (
        "<b>⚙️ Настройки</b>\n\n"
        f"Часовой пояс: <b>{escape(tz_name)}</b>\n"
        f"КД по умолчанию для новых аккаунтов: <b>{escape(cooldown)}</b>\n\n"
        "КД у каждого аккаунта настраивается отдельно в его карточке."
    )
    await send_or_edit(event, text, settings_keyboard(tz_name))


@router.message(F.text == "⚙️ Настройки")
async def settings_from_keyboard(
    message: Message,
    db: Database,
    settings: Settings,
) -> None:
    if not _is_admin(message.from_user.id, settings):
        await message.answer(
            "Раздел доступен только администратору.",
            reply_markup=main_reply_keyboard(),
        )
        return
    await _render_settings(message, db)


@router.callback_query(F.data == "set:menu")
async def settings_menu(
    callback: CallbackQuery,
    db: Database,
    settings: Settings,
) -> None:
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Только для администратора.", show_alert=True)
        return
    await _render_settings(callback, db)


@router.callback_query(F.data == "set:tz")
async def timezone_menu(
    callback: CallbackQuery,
    db: Database,
    settings: Settings,
) -> None:
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Только для администратора.", show_alert=True)
        return
    tz_name = await db.get_timezone()
    await send_or_edit(
        callback,
        "<b>🌍 Часовой пояс</b>\n\n"
        "Он используется для отображения времени в статистике.",
        timezones_keyboard(tz_name),
    )


@router.callback_query(F.data.startswith("set:tz:"))
async def timezone_set(
    callback: CallbackQuery,
    db: Database,
    settings: Settings,
) -> None:
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Только для администратора.", show_alert=True)
        return
    zone = (callback.data or "")[len("set:tz:") :]
    if not zone:
        await callback.answer("Не выбран часовой пояс.", show_alert=True)
        return
    await db.set_setting("timezone", zone)
    await callback.answer("Часовой пояс обновлён.")
    await _render_settings(callback, db)


@router.callback_query(F.data == "set:cd")
async def default_cooldown_start(
    callback: CallbackQuery,
    state: FSMContext,
    db: Database,
    settings: Settings,
) -> None:
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Только для администратора.", show_alert=True)
        return
    low, high = await db.get_default_cooldown()
    await callback.answer()
    await state.set_state(DefaultCooldown.value)
    await callback.message.answer(
        "<b>КД по умолчанию</b>\n\n"
        f"Сейчас: <b>{low}–{high} сек.</b>\n"
        "Отправьте значение в секундах: <code>30</code> или диапазон <code>30-90</code>.\n\n"
        "Применяется к новым аккаунтам; у существующих КД свой.",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(StateFilter(DefaultCooldown.value))
async def default_cooldown_value(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
) -> None:
    if not _is_admin(message.from_user.id, settings):
        await state.clear()
        await message.answer(
            "Раздел доступен только администратору.",
            reply_markup=main_reply_keyboard(),
        )
        return
    parsed = parse_cooldown(message.text or "")
    if parsed is None:
        await message.answer(
            "Неверный формат. Отправьте <code>30</code> или <code>30-90</code>.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    low, high = parsed
    await db.set_setting("default_cooldown_min", str(low))
    await db.set_setting("default_cooldown_max", str(high))
    await state.clear()
    await message.answer(
        f"✅ КД по умолчанию: {low}–{high} сек.",
        reply_markup=main_reply_keyboard(True),
    )
    await _render_settings(message, db)
