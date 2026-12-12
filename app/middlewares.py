from __future__ import annotations

import logging
from contextlib import suppress
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject

logger = logging.getLogger(__name__)


class AdminMiddleware(BaseMiddleware):
    def __init__(self, admin_ids: tuple[int, ...]) -> None:
        self.admin_ids = set(admin_ids)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            user = getattr(event, "from_user", None)
        if user is None or user.id not in self.admin_ids:
            if isinstance(event, CallbackQuery):
                with suppress(Exception):
                    await event.answer("Нет доступа.", show_alert=True)
            return None
        return await handler(event, data)
