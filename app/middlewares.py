from __future__ import annotations

import logging
from contextlib import suppress
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, PreCheckoutQuery, TelegramObject

from app.db import Database
from app.keyboards import payment_keyboard
from app.services.access import PAYWALL_TEXT, subscription_active

logger = logging.getLogger(__name__)


class AccessMiddleware(BaseMiddleware):
    def __init__(self, admin_ids: tuple[int, ...], db: Database) -> None:
        self.admin_ids = set(admin_ids)
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            user = getattr(event, "from_user", None)
        if user is None or user.is_bot:
            return None

        is_admin = user.id in self.admin_ids
        await self.db.upsert_user(user.id, user.username, user.first_name)
        row = await self.db.get_user(user.id)
        until = None
        if row is not None and row["subscription_until"]:
            until = str(row["subscription_until"])
        data["is_admin"] = is_admin
        data["subscription_until"] = until

        if is_admin or subscription_active(until):
            return await handler(event, data)
        if isinstance(event, PreCheckoutQuery):
            return await handler(event, data)
        if isinstance(event, Message):
            if event.successful_payment is not None:
                return await handler(event, data)
            text = (event.text or "").strip()
            if text.startswith("/start") or text == "💫 Подписка":
                return await handler(event, data)
            if text.startswith("/cancel") or text == "Отмена":
                return await handler(event, data)
            await event.answer(PAYWALL_TEXT, reply_markup=payment_keyboard())
            return None
        if isinstance(event, CallbackQuery):
            payload = event.data or ""
            if payload.startswith("pay:") or payload.startswith("bc:stop:"):
                return await handler(event, data)
            with suppress(Exception):
                await event.answer("Нужна активная подписка.", show_alert=True)
            if event.message is not None:
                with suppress(Exception):
                    await event.message.answer(PAYWALL_TEXT, reply_markup=payment_keyboard())
            return None
        return None
