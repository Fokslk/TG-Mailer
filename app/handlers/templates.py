from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.db import Database
from app.handlers.helpers import account_not_found_text, send_or_edit
from app.keyboards import (
    cancel_reply_keyboard,
    main_reply_keyboard,
    template_delete_keyboard,
    templates_keyboard,
)
from app.states import AddTemplate, EditTemplate
from app.utils.text import escape, short

logger = logging.getLogger(__name__)
router = Router()

MAX_TEMPLATE_LENGTH = 4096


def _id_from_callback(data: str) -> int:
    return int(data.rsplit(":", 1)[1])


async def _render_templates(
    event: Message | CallbackQuery,
    db: Database,
    account_id: int,
    owner_id: int,
) -> None:
    account = await db.get_account(account_id, owner_id)
    if account is None:
        await send_or_edit(event, account_not_found_text())
        return
    templates = await db.get_templates(account_id)
    name = escape(account["first_name"] or account["phone"])
    if templates:
        text = (
            f"<b>📝 Шаблоны аккаунта {name}</b>\n\n"
            "При каждой отправке выбирается один случайный шаблон.\n"
            "Нажмите на шаблон, чтобы изменить его."
        )
    else:
        text = (
            f"<b>📝 Шаблоны аккаунта {name}</b>\n\n"
            "Шаблонов пока нет. Добавьте хотя бы один."
        )
    await send_or_edit(event, text, templates_keyboard(account_id, templates))


@router.callback_query(F.data.startswith("tpl:list:"))
async def templates_list(callback: CallbackQuery, db: Database) -> None:
    await _render_templates(
        callback,
        db,
        _id_from_callback(callback.data or ""),
        callback.from_user.id,
    )


@router.callback_query(F.data.startswith("tpl:add:"))
async def template_add_start(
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
    await state.set_state(AddTemplate.text)
    await state.update_data(account_id=account_id)
    await callback.message.answer(
        "<b>Новый шаблон</b>\n\n"
        "Отправьте текст сообщения одним сообщением.\n"
        f"Максимум {MAX_TEMPLATE_LENGTH} символов.",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(StateFilter(AddTemplate.text))
async def template_add_text(
    message: Message,
    state: FSMContext,
    db: Database,
    is_admin: bool = False,
) -> None:
    data = await state.get_data()
    account_id = int(data.get("account_id", 0))
    if await db.get_account(account_id, message.from_user.id) is None:
        await state.clear()
        await message.answer(account_not_found_text())
        return
    text = (message.text or "").strip()
    if not text:
        await message.answer("Отправьте текст шаблона.", reply_markup=cancel_reply_keyboard())
        return
    if len(text) > MAX_TEMPLATE_LENGTH:
        await message.answer(
            f"Слишком длинный текст: {len(text)} символов. Максимум {MAX_TEMPLATE_LENGTH}.",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    await db.add_template(account_id, text)
    await state.clear()
    await message.answer("✅ Шаблон добавлен.", reply_markup=main_reply_keyboard(is_admin))
    await _render_templates(message, db, account_id, message.from_user.id)


@router.callback_query(F.data.startswith("tpl:edit:"))
async def template_edit_start(
    callback: CallbackQuery,
    state: FSMContext,
    db: Database,
) -> None:
    template_id = _id_from_callback(callback.data or "")
    template = await db.get_template(template_id)
    if template is None or await db.get_account(
        int(template["account_id"]), callback.from_user.id
    ) is None:
        await send_or_edit(callback, "Шаблон не найден.")
        return
    await callback.answer()
    await state.set_state(EditTemplate.text)
    await state.update_data(template_id=template_id, account_id=int(template["account_id"]))
    await callback.message.answer(
        "<b>Редактирование шаблона</b>\n\n"
        f"Текущий текст:\n<blockquote>{escape(short(template['text'], 800))}</blockquote>\n\n"
        "Отправьте новый текст. Он заменит текущий.",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(StateFilter(EditTemplate.text))
async def template_edit_text(
    message: Message,
    state: FSMContext,
    db: Database,
    is_admin: bool = False,
) -> None:
    data = await state.get_data()
    template_id = int(data.get("template_id", 0))
    account_id = int(data.get("account_id", 0))
    if await db.get_account(account_id, message.from_user.id) is None:
        await state.clear()
        await message.answer(account_not_found_text())
        return
    text = (message.text or "").strip()
    if not text:
        await message.answer("Отправьте новый текст шаблона.", reply_markup=cancel_reply_keyboard())
        return
    if len(text) > MAX_TEMPLATE_LENGTH:
        await message.answer(
            f"Слишком длинный текст: {len(text)} символов. Максимум {MAX_TEMPLATE_LENGTH}.",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    await db.update_template(template_id, text)
    await state.clear()
    await message.answer("✅ Шаблон обновлён.", reply_markup=main_reply_keyboard(is_admin))
    await _render_templates(message, db, account_id, message.from_user.id)


@router.callback_query(F.data.startswith("tpl:del:"))
async def template_delete_ask(callback: CallbackQuery, db: Database) -> None:
    template_id = _id_from_callback(callback.data or "")
    template = await db.get_template(template_id)
    if template is None or await db.get_account(
        int(template["account_id"]), callback.from_user.id
    ) is None:
        await send_or_edit(callback, "Шаблон не найден.")
        return
    await send_or_edit(
        callback,
        f"Удалить шаблон?\n\n<blockquote>{escape(short(template['text'], 500))}</blockquote>",
        template_delete_keyboard(template_id, int(template["account_id"])),
    )


@router.callback_query(F.data.startswith("tpl:del_confirm:"))
async def template_delete_confirm(callback: CallbackQuery, db: Database) -> None:
    template_id = _id_from_callback(callback.data or "")
    template = await db.get_template(template_id)
    if template is None or await db.get_account(
        int(template["account_id"]), callback.from_user.id
    ) is None:
        await send_or_edit(callback, "Шаблон не найден.")
        return
    account_id = int(template["account_id"])
    await db.delete_template(template_id)
    await _render_templates(callback, db, account_id, callback.from_user.id)
