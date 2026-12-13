from __future__ import annotations

import asyncio
import contextlib
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent

from app.config import load_settings
from app.db import Database
from app.handlers import setup_routers
from app.logging_setup import setup_logging
from app.middlewares import AccessMiddleware
from app.services.boot import prepare_runtime
from app.services.broadcast import BroadcastService
from app.services.login_manager import LoginManager
from app.services.notify import notify_admins
from app.services.session_manager import SessionManager
from app.utils.text import escape

logger = logging.getLogger(__name__)


async def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_dir)

    db = Database(settings.db_path, default_timezone=settings.default_timezone)
    await db.connect()
    await db.claim_orphan_accounts(settings.admin_ids[0])

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    sessions = SessionManager(settings, db)
    logins = LoginManager(settings)
    broadcast = BroadcastService(db, sessions, bot, settings.admin_ids)
    dp["settings"] = settings
    dp["db"] = db
    dp["sessions"] = sessions
    dp["logins"] = logins
    dp["broadcast"] = broadcast

    dp.message.middleware(AccessMiddleware(settings.admin_ids, db))
    dp.callback_query.middleware(AccessMiddleware(settings.admin_ids, db))

    setup_routers(dp)

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        logger.exception("Необработанная ошибка: %s", event.exception, exc_info=event.exception)
        await notify_admins(
            bot,
            settings.admin_ids,
            f"⚠️ <b>Ошибка бота</b>\n<code>{escape(event.exception)}</code>",
        )
        return True

    async def connect_accounts_safe() -> None:
        try:
            await sessions.connect_all()
        except Exception:
            logger.exception("Ошибка фонового подключения аккаунтов")

    connect_task: asyncio.Task[None] | None = None
    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Главное меню"),
                BotCommand(command="cancel", description="Отменить текущий ввод"),
                BotCommand(command="help", description="Помощь"),
            ]
        )
        try:
            await prepare_runtime(bot)
        except Exception:
            logger.exception("Не удалось выполнить стартовую задачу")
        await bot.delete_webhook(drop_pending_updates=True)
        connect_task = asyncio.create_task(connect_accounts_safe(), name="connect-all")
        logger.info("Бот запущен. Админы: %s", settings.admin_ids)
        await dp.start_polling(bot)
    finally:
        if connect_task is not None and not connect_task.done():
            connect_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await connect_task
        await broadcast.stop_all()
        await logins.close_all()
        await sessions.close_all()
        await db.close()
        await bot.session.close()
        logger.info("Бот остановлен.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
    except TelegramUnauthorizedError as exc:
        logger.error("Telegram отклонил BOT_TOKEN: %s", exc)
        print(
            "Ошибка: Telegram отклонил токен бота. Проверьте BOT_TOKEN в .env — "
            "он должен быть от @BotFather и не отозван.",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc
    except Exception as exc:
        logger.exception("Ошибка запуска")
        print(f"Ошибка запуска: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
