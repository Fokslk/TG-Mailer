from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from telethon.errors import FloodWaitError

from app.db import Database
from app.handlers.helpers import account_not_found_text, send_or_edit
from app.keyboards import (
    cancel_reply_keyboard,
    group_delete_keyboard,
    groups_keyboard,
    main_reply_keyboard,
)
from app.services.session_manager import SessionManager
from app.services.telegram_utils import (
    GroupResolveError,
    describe_telegram_error,
    resolve_group,
)
from app.states import AddGroup
from app.utils.text import escape, short

logger = logging.getLogger(__name__)
router = Router()


def _id_from_callback(data: str) -> int:
    return int(data.rsplit(":", 1)[1])


async def _render_groups(
    event: Message | CallbackQuery,
    db: Database,
    account_id: int,
    owner_id: int,
) -> None:
    account = await db.get_account(account_id, owner_id)
    if account is None:
        await send_or_edit(event, account_not_found_text())
        return
    groups = await db.get_groups(account_id)
    if groups:
        text = (
            f"<b>👥 Группы аккаунта {escape(account['first_name'] or account['phone'])}</b>\n\n"
            "Нажмите на группу, чтобы удалить её из списка."
        )
    else:
        text = (
            f"<b>👥 Группы аккаунта {escape(account['first_name'] or account['phone'])}</b>\n\n"
            "Список пуст. Добавьте группу по @username, ссылке или ID."
        )
    await send_or_edit(event, text, groups_keyboard(account_id, groups))


@router.callback_query(F.data.startswith("grp:list:"))
async def groups_list(callback: CallbackQuery, db: Database) -> None:
    await _render_groups(
        callback,
        db,
        _id_from_callback(callback.data or ""),
        callback.from_user.id,
    )


@router.callback_query(F.data.startswith("grp:add:"))
async def group_add_start(
    callback: CallbackQuery,
    state: FSMContext,
    db: Database,
) -> None:
    account_id = _id_from_callback(callback.data or "")
    account = await db.get_account(account_id, callback.from_user.id)
    if account is None:
        await send_or_edit(callback, account_not_found_text())
        return
    await callback.answer()
    await state.set_state(AddGroup.value)
    await state.update_data(account_id=account_id)
    await callback.message.answer(
        "<b>Добавление группы</b>\n\n"
        "Отправьте одно из:\n"
        "• <code>@username</code>\n"
        "• <code>https://t.me/username</code>\n"
        "• invite-ссылку <code>https://t.me/+...</code>\n"
        "• ID группы, который видит аккаунт\n\n"
        "Аккаунт должен состоять в группе или иметь возможность в неё вступить.",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(StateFilter(AddGroup.value))
async def group_add_value(
    message: Message,
    state: FSMContext,
    db: Database,
    sessions: SessionManager,
    is_admin: bool = False,
) -> None:
    data = await state.get_data()
    account_id = int(data.get("account_id", 0))
    account = await db.get_account(account_id, message.from_user.id)
    if account is None:
        await state.clear()
        await message.answer(account_not_found_text())
        return

    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Отправьте ссылку или @username группы.", reply_markup=cancel_reply_keyboard())
        return

    try:
        client = await sessions.get_client(account)
        resolved = await resolve_group(client, raw)
    except GroupResolveError as exc:
        await message.answer(f"⚠️ {escape(exc)}", reply_markup=cancel_reply_keyboard())
        return
    except FloodWaitError as exc:
        await message.answer(
            f"Telegram просит подождать {exc.seconds} сек. Попробуйте позже.",
            reply_markup=cancel_reply_keyboard(),
        )
        return
    except Exception as exc:
        logger.exception("Ошибка получения группы %s", raw)
        await message.answer(
            f"Не удалось добавить группу: {escape(describe_telegram_error(exc))}",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    ok, result = await db.safe_add_group(
        account_id=account_id,
        chat_id=resolved.chat_id,
        title=resolved.title,
        username=resolved.username,
        access_hash=resolved.access_hash,
        peer_type=resolved.peer_type,
    )
    if not ok:
        await message.answer(f"⚠️ {escape(result)}", reply_markup=cancel_reply_keyboard())
        return

    await state.clear()
    extra = "\nАккаунт вступил в группу." if resolved.joined else ""
    await message.answer(
        f"✅ Группа «{escape(short(resolved.title, 100))}» добавлена.{extra}",
        reply_markup=main_reply_keyboard(is_admin),
    )
    await _render_groups(message, db, account_id, message.from_user.id)


@router.callback_query(F.data.startswith("grp:del:"))
async def group_delete_ask(callback: CallbackQuery, db: Database) -> None:
    group_id = _id_from_callback(callback.data or "")
    group = await db.get_group(group_id)
    if group is None or await db.get_account(
        int(group["account_id"]), callback.from_user.id
    ) is None:
        await send_or_edit(callback, "Группа не найдена.")
        return
    await send_or_edit(
        callback,
        f"Удалить группу «<b>{escape(short(group['title'], 100))}</b>» из списка аккаунта?",
        group_delete_keyboard(group_id, int(group["account_id"])),
    )


@router.callback_query(F.data.startswith("grp:del_confirm:"))
async def group_delete_confirm(callback: CallbackQuery, db: Database) -> None:
    group_id = _id_from_callback(callback.data or "")
    group = await db.get_group(group_id)
    if group is None or await db.get_account(
        int(group["account_id"]), callback.from_user.id
    ) is None:
        await send_or_edit(callback, "Группа не найдена.")
        return
    account_id = int(group["account_id"])
    await db.delete_group(group_id)
    await _render_groups(callback, db, account_id, callback.from_user.id)
