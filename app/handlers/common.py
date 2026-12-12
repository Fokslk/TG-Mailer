from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.keyboards import main_inline_keyboard, main_reply_keyboard
from app.services.boot import footer
from app.services.login_manager import LoginManager

router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "<b>Бот для рассылки с нескольких аккаунтов</b>\n\n"
        "Один бот — независимые аккаунты. Каждый аккаунт подключается вручную, "
        "после чего у него свои группы, шаблоны и КД.\n\n"
        "Начните с кнопки «Аккаунты».\n\n"
        + footer(),
        reply_markup=main_reply_keyboard(),
    )


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Помощь")
async def cmd_help(message: Message) -> None:
    await message.answer(
        "<b>Как пользоваться</b>\n\n"
        "1. «Аккаунты» → «Добавить аккаунт» → номер и код кнопками.\n"
        "2. Откройте аккаунт → добавьте группы и шаблоны.\n"
        "3. Настройте КД — паузу между сообщениями.\n"
        "4. Нажмите «Запустить»: рассылка идёт по кругу, пока вы её не остановите.",
        reply_markup=main_reply_keyboard(),
    )


@router.message(Command("cancel"))
@router.message(F.text == "Отмена")
async def cmd_cancel(message: Message, state: FSMContext, logins: LoginManager) -> None:
    await logins.cancel(message.from_user.id)
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=main_reply_keyboard())


@router.callback_query(F.data == "back:main")
async def back_to_main(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    try:
        await callback.message.edit_text(
            "<b>Главное меню</b>\nВыберите раздел.",
            reply_markup=main_inline_keyboard(),
        )
    except Exception:
        await callback.message.answer(
            "<b>Главное меню</b>\nВыберите раздел.",
            reply_markup=main_inline_keyboard(),
        )
