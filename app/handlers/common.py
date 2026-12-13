from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.db import Database
from app.keyboards import main_inline_keyboard, main_reply_keyboard, payment_keyboard
from app.services.access import PAYWALL_TEXT, subscription_active, subscription_label
from app.services.login_manager import LoginManager

router = Router()


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    db: Database,
    is_admin: bool = False,
) -> None:
    await state.clear()
    user = await db.get_user(message.from_user.id)
    until = None
    if user is not None and user["subscription_until"]:
        until = str(user["subscription_until"])
    if not is_admin and not subscription_active(until):
        await message.answer(PAYWALL_TEXT, reply_markup=payment_keyboard())
        return
    text = (
        "<b>Бот для рассылки с нескольких аккаунтов</b>\n\n"
        "Один бот — независимые аккаунты. Каждый аккаунт подключается вручную, "
        "после чего у него свои группы, шаблоны и КД.\n\n"
        "Начните с кнопки «Аккаунты»."
    )
    if not is_admin:
        tz_name = await db.get_timezone()
        text += f"\n\nПодписка: <b>{subscription_label(until, tz_name)}</b>"
    await message.answer(text, reply_markup=main_reply_keyboard(is_admin))


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Помощь")
async def cmd_help(message: Message, is_admin: bool = False) -> None:
    await message.answer(
        "<b>Как пользоваться</b>\n\n"
        "1. «Аккаунты» → «Добавить аккаунт» → номер и код кнопками.\n"
        "2. Откройте аккаунт → добавьте группы и шаблоны.\n"
        "3. Настройте КД — паузу между сообщениями.\n"
        "4. Нажмите «Запустить»: рассылка идёт по кругу, пока вы её не остановите.\n"
        "5. «Подписка» — оплата Stars, 50 ⭐ за день.",
        reply_markup=main_reply_keyboard(is_admin),
    )


@router.message(Command("cancel"))
@router.message(F.text == "Отмена")
async def cmd_cancel(
    message: Message,
    state: FSMContext,
    logins: LoginManager,
    is_admin: bool = False,
) -> None:
    await logins.cancel(message.from_user.id)
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=main_reply_keyboard(is_admin))


@router.callback_query(F.data == "back:main")
async def back_to_main(
    callback: CallbackQuery,
    state: FSMContext,
    is_admin: bool = False,
) -> None:
    await state.clear()
    await callback.answer()
    try:
        await callback.message.edit_text(
            "<b>Главное меню</b>\nВыберите раздел.",
            reply_markup=main_inline_keyboard(is_admin),
        )
    except Exception:
        await callback.message.answer(
            "<b>Главное меню</b>\nВыберите раздел.",
            reply_markup=main_inline_keyboard(is_admin),
        )
