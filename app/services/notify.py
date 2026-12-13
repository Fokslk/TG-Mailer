from __future__ import annotations

import logging
from typing import Iterable

from aiogram import Bot

logger = logging.getLogger(__name__)


async def notify_admins(
    bot: Bot,
    admin_ids: Iterable[int],
    text: str,
    disable_web_page_preview: bool = True,
) -> None:
    for admin_id in admin_ids:
        try:
            await bot.send_message(
                admin_id,
                text,
                disable_web_page_preview=disable_web_page_preview,
            )
        except Exception:
            logger.exception("Не удалось отправить уведомление администратору %s", admin_id)


async def notify_user(
    bot: Bot,
    user_id: int,
    text: str,
    disable_web_page_preview: bool = True,
) -> None:
    if user_id <= 0:
        return
    try:
        await bot.send_message(
            user_id,
            text,
            disable_web_page_preview=disable_web_page_preview,
        )
    except Exception:
        logger.exception("Не удалось отправить уведомление пользователю %s", user_id)
