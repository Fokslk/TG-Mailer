from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config import Settings
from app.db import Database
from app.handlers.helpers import send_or_edit
from app.keyboards import admin_keyboard, admin_users_keyboard, main_reply_keyboard
from app.services.access import subscription_label
from app.states import AdminGrant
from app.utils.text import escape
from app.utils.time import format_dt, to_iso, utc_now

router = Router()


def _user_label(user: object) -> str:
    username = user["username"]
    if username:
        return f"@{username}"
    first_name = user["first_name"]
    if first_name:
        return str(first_name)
    return str(user["user_id"])


async def _render_admin(event: Message | CallbackQuery, db: Database) -> None:
    users = await db.count_users()
    active = await db.count_active_users(to_iso(utc_now()))
    accounts = await db.count_accounts()
    text = (
        "<b>🛠 Админ-панель</b>\n\n"
        f"Пользователей: <b>{users}</b>\n"
        f"С активной подпиской: <b>{active}</b>\n"
        f"Подключённых аккаунтов: <b>{accounts}</b>"
    )
    await send_or_edit(event, text, admin_keyboard())


@router.message(Command("admin"))
@router.message(F.text == "🛠 Админка")
async def admin_menu(
    message: Message,
    db: Database,
    settings: Settings,
    is_admin: bool = False,
) -> None:
    if not is_admin and message.from_user.id not in settings.admin_ids:
        await message.answer(
            "Раздел доступен только администратору.",
            reply_markup=main_reply_keyboard(),
        )
        return
    await _render_admin(message, db)


@router.callback_query(F.data == "adm:menu")
async def admin_menu_callback(
    callback: CallbackQuery,
    db: Database,
    settings: Settings,
) -> None:
    if callback.from_user.id not in settings.admin_ids:
        await callback.answer("Только для администратора.", show_alert=True)
        return
    await _render_admin(callback, db)


@router.callback_query(F.data == "adm:grant")
async def grant_start(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
) -> None:
    if callback.from_user.id not in settings.admin_ids:
        await callback.answer("Только для администратора.", show_alert=True)
        return
    await callback.answer()
    await state.set_state(AdminGrant.user)
    await callback.message.answer(
        "<b>Выдача дней</b>\n\n"
        "Отправьте ID пользователя или @username.\n"
        "Если пользователь ещё не запускал бота, укажите числовой ID."
    )


@router.message(StateFilter(AdminGrant.user))
async def grant_user(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
) -> None:
    if message.from_user.id not in settings.admin_ids:
        await state.clear()
        await message.answer(
            "Раздел доступен только администратору.",
            reply_markup=main_reply_keyboard(),
        )
        return
    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Отправьте ID пользователя или @username.")
        return
    user = None
    if raw.isdigit():
        target_id = int(raw)
        user = await db.ensure_user(target_id)
    else:
        user = await db.get_user_by_username(raw.lstrip("@"))
    if user is None:
        await message.answer(
            "Пользователь не найден. Он должен хотя бы раз запустить бота, "
            "либо укажите числовой ID."
        )
        return
    target_id = int(user["user_id"])
    label = _user_label(user)
    await state.update_data(target_id=target_id, target_label=label)
    await state.set_state(AdminGrant.days)
    await message.answer(
        f"Пользователь: <b>{escape(label)}</b>\n"
        f"ID: <code>{target_id}</code>\n\n"
        "Сколько дней выдать?"
    )


@router.message(StateFilter(AdminGrant.days))
async def grant_days(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
) -> None:
    if message.from_user.id not in settings.admin_ids:
        await state.clear()
        await message.answer(
            "Раздел доступен только администратору.",
            reply_markup=main_reply_keyboard(),
        )
        return
    raw = (message.text or "").strip()
    try:
        days = int(raw)
    except ValueError:
        await message.answer("Отправьте целое число дней, например <code>30</code>.")
        return
    if days < 1 or days > 3650:
        await message.answer("Количество дней должно быть от 1 до 3650.")
        return
    data = await state.get_data()
    target_id = int(data.get("target_id", 0))
    label = str(data.get("target_label", target_id))
    if target_id <= 0:
        await state.clear()
        await message.answer("Пользователь не выбран. Начните заново.", reply_markup=admin_keyboard())
        return
    until = await db.add_subscription_days(target_id, days)
    tz_name = await db.get_timezone()
    await state.clear()
    await message.answer(
        f"✅ Выдано <b>{days}</b> дн. пользователю <b>{escape(label)}</b>.\n"
        f"Подписка активна до <b>{format_dt(until, tz_name)}</b>.",
        reply_markup=admin_keyboard(),
    )


@router.callback_query(F.data == "adm:users")
async def users_list(
    callback: CallbackQuery,
    db: Database,
    settings: Settings,
) -> None:
    if callback.from_user.id not in settings.admin_ids:
        await callback.answer("Только для администратора.", show_alert=True)
        return
    users = await db.get_users(30)
    tz_name = await db.get_timezone()
    if not users:
        await send_or_edit(
            callback,
            "<b>👥 Пользователи</b>\n\nПользователей пока нет.",
            admin_users_keyboard(),
        )
        return
    lines = ["<b>👥 Пользователи</b>", ""]
    for user in users:
        until = user["subscription_until"]
        status = subscription_label(str(until) if until else None, tz_name)
        lines.append(
            f"• <b>{escape(_user_label(user))}</b> — "
            f"<code>{int(user['user_id'])}</code> — {status}"
        )
    await send_or_edit(callback, "\n".join(lines), admin_users_keyboard())
