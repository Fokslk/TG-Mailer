from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

from app.db import Database
from app.handlers.helpers import send_or_edit
from app.keyboards import main_reply_keyboard, payment_keyboard
from app.services.access import (
    STARS_PER_DAY,
    SUBSCRIPTION_PACKAGES,
    package_label,
    package_price,
    subscription_active,
    subscription_label,
)

logger = logging.getLogger(__name__)
router = Router()


def validate_payload(
    payload: str,
    user_id: int,
    amount: int,
    currency: str,
) -> tuple[int | None, str | None]:
    parts = payload.split(":")
    if len(parts) != 3 or parts[0] != "sub":
        return None, "Неверный счёт."
    try:
        target_id = int(parts[1])
        days = int(parts[2])
    except ValueError:
        return None, "Неверный счёт."
    if target_id != user_id:
        return None, "Счёт принадлежит другому пользователю."
    if days not in SUBSCRIPTION_PACKAGES:
        return None, "Неверный срок подписки."
    if currency != "XTR":
        return None, "Неверная валюта."
    if amount != package_price(days):
        return None, "Неверная сумма."
    return days, None


async def _render_subscription(
    event: Message | CallbackQuery,
    db: Database,
    user_id: int,
    is_admin: bool,
) -> None:
    user = await db.get_user(user_id)
    until = None
    if user is not None and user["subscription_until"]:
        until = str(user["subscription_until"])
    tz_name = await db.get_timezone()
    active = subscription_active(until)
    text = (
        "<b>💫 Подписка</b>\n\n"
        f"Статус: <b>{subscription_label(until, tz_name)}</b>\n\n"
        f"Стоимость: <b>{STARS_PER_DAY} ⭐ за день</b>.\n"
        "Оплата проходит через Telegram Stars, дни начисляются автоматически."
    )
    if is_admin:
        text += "\n\nДля администратора подписка не требуется."
    await send_or_edit(event, text, payment_keyboard(show_back=is_admin or active))


@router.message(F.text == "💫 Подписка")
async def subscription_from_keyboard(
    message: Message,
    db: Database,
    is_admin: bool = False,
) -> None:
    await _render_subscription(message, db, message.from_user.id, is_admin)


@router.callback_query(F.data == "pay:menu")
async def subscription_menu(
    callback: CallbackQuery,
    db: Database,
    is_admin: bool = False,
) -> None:
    await _render_subscription(callback, db, callback.from_user.id, is_admin)


@router.callback_query(F.data.startswith("pay:buy:"))
async def subscription_buy(callback: CallbackQuery) -> None:
    raw = (callback.data or "").rsplit(":", 1)[-1]
    try:
        days = int(raw)
    except ValueError:
        await callback.answer("Неверный срок подписки.", show_alert=True)
        return
    if days not in SUBSCRIPTION_PACKAGES:
        await callback.answer("Неверный срок подписки.", show_alert=True)
        return
    await callback.answer()
    await callback.bot.send_invoice(
        chat_id=callback.from_user.id,
        title=f"Подписка на {package_label(days)}",
        description=(
            f"Доступ к боту на {package_label(days)}. "
            f"Стоимость — {package_price(days)} ⭐."
        ),
        payload=f"sub:{callback.from_user.id}:{days}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=package_label(days), amount=package_price(days))],
    )


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery) -> None:
    days, error = validate_payload(
        query.invoice_payload,
        query.from_user.id,
        query.total_amount,
        query.currency,
    )
    if error is not None or days is None:
        await query.answer(ok=False, error_message=error or "Неверный счёт.")
        return
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def payment_success(
    message: Message,
    db: Database,
    is_admin: bool = False,
) -> None:
    payment = message.successful_payment
    if payment is None:
        return
    user_id = message.from_user.id
    days, error = validate_payload(
        payment.invoice_payload,
        user_id,
        payment.total_amount,
        payment.currency,
    )
    if error is not None or days is None:
        logger.error(
            "Некорректный платёж %s: %s",
            payment.telegram_payment_charge_id,
            error,
        )
        await message.answer(
            "Платёж получен, но не удалось начислить дни. Напишите администратору."
        )
        return
    try:
        charged = await db.apply_payment(
            payment.telegram_payment_charge_id,
            user_id,
            days,
            payment.total_amount,
        )
    except Exception:
        logger.exception("Не удалось учесть платёж %s", payment.telegram_payment_charge_id)
        await message.answer(
            "Платёж получен, но не удалось начислить дни. Напишите администратору."
        )
        return
    user = await db.get_user(user_id)
    until = None
    if user is not None and user["subscription_until"]:
        until = str(user["subscription_until"])
    tz_name = await db.get_timezone()
    if charged:
        text = (
            "✅ Оплата получена.\n\n"
            f"Подписка: <b>{subscription_label(until, tz_name)}</b>."
        )
    else:
        text = "ℹ️ Этот платёж уже учтён."
    await message.answer(text, reply_markup=main_reply_keyboard(is_admin))
