from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from telethon.errors import (
    ApiIdInvalidError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberBannedError,
    PhoneNumberInvalidError,
)

from app.db import Database
from app.handlers.helpers import (
    account_card_text,
    account_not_found_text,
    display_name,
    send_or_edit,
)
from app.keyboards import (
    account_card_keyboard,
    accounts_keyboard,
    cancel_reply_keyboard,
    code_keypad,
    delete_account_keyboard,
    main_reply_keyboard,
)
from app.services.broadcast import BroadcastService
from app.services.login_manager import AlreadyAuthorized, LoginExpired, LoginManager
from app.services.session_manager import SessionManager
from app.states import AddAccount
from app.utils.text import escape, normalize_phone

logger = logging.getLogger(__name__)
router = Router()


def _id_from_callback(data: str) -> int:
    return int(data.rsplit(":", 1)[1])


async def _render_accounts(
    event: Message | CallbackQuery,
    db: Database,
    owner_id: int,
) -> None:
    accounts = await db.get_accounts(owner_id)
    if accounts:
        text = (
            "<b>👤 Аккаунты</b>\n"
            "Выберите аккаунт, чтобы открыть его настройки.\n"
            "У каждого аккаунта свои группы, шаблоны и КД."
        )
    else:
        text = (
            "<b>👤 Аккаунты</b>\n"
            "Пока нет подключённых аккаунтов.\n"
            "Нажмите «Добавить аккаунт»."
        )
    await send_or_edit(event, text, accounts_keyboard(accounts))


async def _render_account(
    event: Message | CallbackQuery,
    db: Database,
    broadcast: BroadcastService,
    account_id: int,
    owner_id: int,
) -> None:
    account = await db.get_account(account_id, owner_id)
    if account is None:
        await send_or_edit(
            event,
            account_not_found_text(),
            accounts_keyboard(await db.get_accounts(owner_id)),
        )
        return
    text = await account_card_text(db, account, broadcast)
    await send_or_edit(event, text, account_card_keyboard(account_id))


@router.message(F.text == "👤 Аккаунты")
async def accounts_from_keyboard(message: Message, db: Database) -> None:
    await _render_accounts(message, db, message.from_user.id)


@router.callback_query(F.data == "acc:list")
async def accounts_callback(callback: CallbackQuery, db: Database) -> None:
    await _render_accounts(callback, db, callback.from_user.id)


@router.callback_query(F.data.startswith("acc:view:"))
async def account_view(
    callback: CallbackQuery,
    db: Database,
    broadcast: BroadcastService,
) -> None:
    await _render_account(
        callback,
        db,
        broadcast,
        _id_from_callback(callback.data or ""),
        callback.from_user.id,
    )


@router.callback_query(F.data == "acc:add")
async def add_account_start(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.set_state(AddAccount.phone)
    await callback.message.answer(
        "<b>Добавление аккаунта</b>\n\n"
        "Отправьте номер телефона в формате <code>+79991234567</code>.\n"
        "Код придёт в Telegram или SMS.",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(StateFilter(AddAccount.phone))
async def add_account_phone(
    message: Message,
    state: FSMContext,
    logins: LoginManager,
) -> None:
    phone = normalize_phone(message.text or "")
    if phone is None:
        await message.answer(
            "Неверный номер. Отправьте номер в формате <code>+79991234567</code>.",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    try:
        pending = await logins.start(message.from_user.id, phone)
    except AlreadyAuthorized:
        await message.answer(
            "Эта сессия уже авторизована. Начните добавление заново.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    except PhoneNumberInvalidError:
        await message.answer(
            "Telegram считает номер неверным. Проверьте формат и попробуйте снова.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    except PhoneNumberBannedError:
        await message.answer(
            "Этот номер заблокирован в Telegram. Используйте другой аккаунт.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    except ApiIdInvalidError:
        await message.answer(
            "Неверные API_ID/API_HASH в .env. Проверьте данные приложения на my.telegram.org.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    except FloodWaitError as exc:
        await message.answer(
            f"Telegram просит подождать {exc.seconds} сек. Попробуйте позже.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    except Exception as exc:
        logger.exception("Ошибка запроса кода для %s", phone)
        await message.answer(
            f"Не удалось отправить код: {escape(exc)}",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    await state.set_state(AddAccount.code)
    await state.update_data(
        phone=pending.phone,
        code_buffer="",
        code_submitting=False,
    )
    if pending.fresh:
        prompt = (
            f"Код отправлен {escape(pending.code_hint)} на <code>{escape(phone)}</code>."
            "\n\n<b>Введите код ниже</b>"
        )
    else:
        prompt = (
            f"Код отправлен {escape(pending.code_hint)} на <code>{escape(phone)}</code> "
            "и ещё действует.\n\n"
            "<b>Введите код ниже</b>"
        )
    await state.update_data(code_prompt=prompt)
    await message.answer(prompt, reply_markup=code_keypad())


def _code_progress(prompt: str, buffer: str, note: str = "") -> str:
    dots = "●" * len(buffer) if buffer else "—"
    text = f"{prompt}\n\nВведено: {dots}"
    if note:
        text += f"\n\n{note}"
    return text


async def _edit_code_message(message: Message, text: str) -> None:
    try:
        await message.edit_text(text, reply_markup=code_keypad())
    except TelegramBadRequest:
        pass


@router.callback_query(StateFilter(AddAccount.code), F.data == "acc:resend")
async def add_account_resend(
    callback: CallbackQuery, state: FSMContext, logins: LoginManager
) -> None:
    try:
        pending = await logins.resend_code(callback.from_user.id)
    except LoginExpired:
        await callback.answer(
            "Сессия входа истекла. Начните добавление аккаунта заново.",
            show_alert=True,
        )
        return
    except FloodWaitError as exc:
        await callback.answer(
            f"Telegram просит подождать {exc.seconds} сек.", show_alert=True
        )
        return
    except Exception as exc:
        logger.exception("Ошибка повторной отправки кода")
        await callback.answer(f"Не удалось отправить код: {exc}", show_alert=True)
        return

    await callback.answer("Новый код отправлен")
    if callback.message is not None:
        prompt = (
            f"Новый код отправлен {escape(pending.code_hint)} на "
            f"<code>{escape(pending.phone)}</code>.\n\n"
            "<b>Введите код ниже</b>"
        )
        await state.update_data(
            code_buffer="",
            code_submitting=False,
            code_prompt=prompt,
        )
        await callback.message.answer(prompt, reply_markup=code_keypad())


@router.callback_query(StateFilter(AddAccount.code), F.data.startswith("code:"))
async def add_account_code_keypad(
    callback: CallbackQuery,
    state: FSMContext,
    logins: LoginManager,
    db: Database,
    sessions: SessionManager,
    broadcast: BroadcastService,
    is_admin: bool = False,
) -> None:
    parts = (callback.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    data = await state.get_data()
    buffer = str(data.get("code_buffer", ""))
    prompt = str(data.get("code_prompt", "Введите код ниже"))

    if action == "digit":
        digit = parts[2] if len(parts) > 2 else ""
        if digit and len(buffer) < 6:
            buffer += digit
            await state.update_data(code_buffer=buffer)
        await callback.answer()
        await _edit_code_message(callback.message, _code_progress(prompt, buffer))
        return

    if action == "back":
        buffer = buffer[:-1]
        await state.update_data(code_buffer=buffer)
        await callback.answer()
        await _edit_code_message(callback.message, _code_progress(prompt, buffer))
        return

    if action != "submit":
        await callback.answer()
        return

    if len(buffer) < 4:
        await callback.answer("Введите код полностью.", show_alert=True)
        return
    if data.get("code_submitting"):
        await callback.answer("Проверяю…")
        return

    await callback.answer("Проверяю код…")
    await state.update_data(code_submitting=True)
    try:
        await callback.message.edit_text("Проверяю код…")
    except TelegramBadRequest:
        pass

    try:
        me, need_password = await logins.submit_code(callback.from_user.id, buffer)
    except LoginExpired:
        await state.clear()
        await callback.message.answer(
            "Сессия входа истекла. Начните добавление аккаунта заново.",
            reply_markup=main_reply_keyboard(is_admin),
        )
        return
    except PhoneCodeInvalidError:
        logger.warning(
            "Неверный код входа (админ %s, длина %s)",
            callback.from_user.id,
            len(buffer),
        )
        await state.update_data(code_buffer="", code_submitting=False)
        await _edit_code_message(
            callback.message,
            _code_progress(prompt, "", "Неверный код. Попробуйте ещё раз."),
        )
        return
    except PhoneCodeExpiredError:
        logger.warning(
            "Код истёк (админ %s, длина %s)",
            callback.from_user.id,
            len(buffer),
        )
        await state.update_data(code_buffer="", code_submitting=False)
        await _edit_code_message(
            callback.message,
            _code_progress(
                prompt,
                "",
                "Код отменён или истёк. Нажмите «Отправить код заново» и введите "
                "новый код кнопками, не отправляя его сообщением.",
            ),
        )
        return
    except FloodWaitError as exc:
        await state.update_data(code_submitting=False)
        await _edit_code_message(
            callback.message,
            _code_progress(
                prompt,
                buffer,
                f"Telegram просит подождать {exc.seconds} сек. Попробуйте позже.",
            ),
        )
        return
    except Exception as exc:
        logger.exception("Ошибка входа по коду")
        await state.update_data(code_submitting=False)
        await callback.message.answer(
            f"Не удалось войти: {escape(exc)}",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    if need_password:
        await state.set_state(AddAccount.password)
        try:
            await callback.message.edit_text(
                "✅ Код принят. Введите пароль 2FA.", reply_markup=None
            )
        except TelegramBadRequest:
            pass
        await callback.message.answer(
            "На аккаунте включена двухфакторная аутентификация.\n"
            "Введите пароль 2FA.",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    try:
        await callback.message.edit_text("✅ Код принят.", reply_markup=None)
    except TelegramBadRequest:
        pass
    await _finalize_login(
        callback.message,
        state,
        logins,
        db,
        sessions,
        broadcast,
        me,
        callback.from_user.id,
        is_admin,
    )


@router.message(StateFilter(AddAccount.code))
async def add_account_code(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    prompt = str(data.get("code_prompt", "Введите код ниже"))
    await message.answer(
        "Код не принят: отправлять его сообщением нельзя — Telegram сразу отменяет "
        "код, отправленный текстом в чат.\n"
        "Нажмите «Отправить код заново» и введите новый код кнопками.\n\n"
        + _code_progress(prompt, str(data.get("code_buffer", ""))),
        reply_markup=code_keypad(),
    )


@router.message(StateFilter(AddAccount.password))
async def add_account_password(
    message: Message,
    state: FSMContext,
    logins: LoginManager,
    db: Database,
    sessions: SessionManager,
    broadcast: BroadcastService,
    is_admin: bool = False,
) -> None:
    password = message.text or ""
    if not password:
        await message.answer("Введите пароль 2FA.", reply_markup=cancel_reply_keyboard())
        return

    try:
        me = await logins.submit_password(message.from_user.id, password)
    except LoginExpired:
        await state.clear()
        await message.answer(
            "Сессия входа истекла. Начните добавление аккаунта заново.",
            reply_markup=main_reply_keyboard(is_admin),
        )
        return
    except PasswordHashInvalidError:
        await message.answer("Неверный пароль 2FA. Попробуйте ещё раз.", reply_markup=cancel_reply_keyboard())
        return
    except FloodWaitError as exc:
        await message.answer(
            f"Telegram просит подождать {exc.seconds} сек. Попробуйте позже.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    except Exception as exc:
        logger.exception("Ошибка входа по паролю 2FA")
        await message.answer(
            f"Не удалось войти: {escape(exc)}",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    await _finalize_login(
        message,
        state,
        logins,
        db,
        sessions,
        broadcast,
        me,
        message.from_user.id,
        is_admin,
    )


async def _finalize_login(
    message: Message,
    state: FSMContext,
    logins: LoginManager,
    db: Database,
    sessions: SessionManager,
    broadcast: BroadcastService,
    me: object,
    owner_id: int,
    is_admin: bool,
) -> None:
    try:
        pending = await logins.finish(message.from_user.id)
    except LoginExpired:
        await state.clear()
        await message.answer(
            "Сессия входа истекла. Начните заново.",
            reply_markup=main_reply_keyboard(is_admin),
        )
        return

    phone = pending.phone
    if not phone:
        raw_phone = getattr(me, "phone", None)
        phone = f"+{raw_phone}" if raw_phone else ""

    try:
        account_id = await db.add_account(
            owner_id=owner_id,
            phone=phone,
            session_name=pending.session_name,
            tg_user_id=getattr(me, "id", None),
            username=getattr(me, "username", None),
            first_name=getattr(me, "first_name", None),
        )
    except Exception:
        logger.exception("Не удалось сохранить аккаунт")
        await sessions.delete_session(0, pending.session_name)
        await state.clear()
        await message.answer(
            "Не удалось сохранить аккаунт в базе. Попробуйте добавить его заново.",
            reply_markup=main_reply_keyboard(is_admin),
        )
        return

    await state.clear()
    await message.answer(
        "✅ Аккаунт подключён.",
        reply_markup=main_reply_keyboard(is_admin),
    )
    await _render_account(message, db, broadcast, account_id, owner_id)


@router.callback_query(F.data.startswith("acc:delete:"))
async def delete_account_ask(callback: CallbackQuery, db: Database) -> None:
    account_id = _id_from_callback(callback.data or "")
    owner_id = callback.from_user.id
    account = await db.get_account(account_id, owner_id)
    if account is None:
        await send_or_edit(
            callback,
            account_not_found_text(),
            accounts_keyboard(await db.get_accounts(owner_id)),
        )
        return
    await send_or_edit(
        callback,
        f"Удалить аккаунт <b>{escape(display_name(account))}</b>?\n\n"
        "Его сессия, группы, шаблоны и статистика будут удалены.",
        delete_account_keyboard(account_id),
    )


@router.callback_query(F.data.startswith("acc:delete_confirm:"))
async def delete_account_confirm(
    callback: CallbackQuery,
    db: Database,
    sessions: SessionManager,
    broadcast: BroadcastService,
) -> None:
    account_id = _id_from_callback(callback.data or "")
    owner_id = callback.from_user.id
    account = await db.get_account(account_id, owner_id)
    if account is None:
        await send_or_edit(
            callback,
            account_not_found_text(),
            accounts_keyboard(await db.get_accounts(owner_id)),
        )
        return

    await broadcast.stop(account_id)
    await sessions.delete_session(account_id, str(account["session_name"]))
    await db.delete_account(account_id, owner_id)
    await _render_accounts(callback, db, owner_id)
