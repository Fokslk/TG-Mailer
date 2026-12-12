from __future__ import annotations

import asyncio
import logging
import random
from contextlib import suppress
from typing import Any

from aiogram import Bot
from telethon import TelegramClient, errors
from telethon.tl.types import InputPeerChannel, InputPeerChat

from app.config import Settings
from app.db import Database
from app.services.notify import notify_admins
from app.services.session_manager import SessionManager
from app.services.telegram_utils import describe_telegram_error
from app.utils.text import escape

logger = logging.getLogger(__name__)


def _format_cooldown(low: int, high: int) -> str:
    return f"{low} сек." if low == high else f"{low}–{high} сек."


class BroadcastService:
    def __init__(
        self,
        db: Database,
        sessions: SessionManager,
        bot: Bot,
        settings: Settings,
    ) -> None:
        self.db = db
        self.sessions = sessions
        self.bot = bot
        self.settings = settings
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    def _lock(self, account_id: int) -> asyncio.Lock:
        lock = self._locks.get(account_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[account_id] = lock
        return lock

    def is_running(self, account_id: int) -> bool:
        task = self._tasks.get(account_id)
        return task is not None and not task.done()

    def running_accounts(self) -> list[int]:
        return [account_id for account_id in self._tasks if self.is_running(account_id)]

    async def start(self, account_id: int) -> tuple[bool, str]:
        async with self._lock(account_id):
            if self.is_running(account_id):
                return False, "Рассылка этого аккаунта уже идёт."

            account = await self.db.get_account(account_id)
            if account is None:
                return False, "Аккаунт не найден."
            if account["status"] != "active":
                return False, "Аккаунт не активен. Удалите его и добавьте заново."

            groups = await self.db.get_groups(account_id)
            templates = await self.db.get_templates(account_id)
            if not groups:
                return False, "У аккаунта нет групп для рассылки."
            if not templates:
                return False, "У аккаунта нет шаблонов сообщений."

            account_settings = await self.db.get_account_settings(account_id)
            if account_settings is None:
                return False, "Настройки аккаунта не найдены."

            try:
                client = await self.sessions.get_client(account)
            except Exception as exc:
                logger.warning(
                    "Не удалось получить клиент аккаунта %s: %s", account_id, exc
                )
                return False, f"Аккаунт недоступен: {exc}"

            task = asyncio.create_task(
                self._run(account, client),
                name=f"broadcast:{account_id}",
            )
            self._tasks[account_id] = task
            low = int(account_settings["cooldown_min"])
            high = int(account_settings["cooldown_max"])
            return True, (
                f"Рассылка запущена: групп {len(groups)}, "
                f"КД {_format_cooldown(low, high)}. "
                "Идёт по кругу до кнопки «Остановить»."
            )

    async def stop(self, account_id: int) -> bool:
        async with self._lock(account_id):
            task = self._tasks.get(account_id)
            if task is None or task.done():
                return False
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            return True

    async def stop_all(self) -> None:
        for account_id in list(self._tasks):
            with suppress(Exception):
                await self.stop(account_id)

    async def _run(self, account: Any, client: TelegramClient) -> None:
        account_id = int(account["id"])
        name = escape(account["first_name"] or account["username"] or account["phone"])
        total_sent = 0
        total_failed = 0
        rounds = 0
        current_id: int | None = None
        current_sent = 0
        current_failed = 0
        status = "stopped"

        await notify_admins(
            self.bot,
            self.settings.admin_ids,
            f"▶️ <b>Рассылка запущена</b>\n"
            f"Аккаунт: {name}\n"
            "Сообщения идут по кругу с паузой КД. Остановить — кнопка «Остановить».",
        )

        try:
            while True:
                groups = list(await self.db.get_groups(account_id))
                templates = list(await self.db.get_templates(account_id))
                account_settings = await self.db.get_account_settings(account_id)
                if not groups or not templates or account_settings is None:
                    await notify_admins(
                        self.bot,
                        self.settings.admin_ids,
                        "⏹ <b>Рассылка остановлена</b>\n"
                        f"Аккаунт: {name}\n"
                        "У аккаунта не осталось групп или шаблонов.",
                    )
                    return

                random.shuffle(groups)
                current_id = await self.db.create_broadcast(account_id, len(groups))
                current_sent = 0
                current_failed = 0
                rounds += 1

                for group in groups:
                    text = str(random.choice(templates)["text"])
                    ok, error = await self._send_one(client, group, text)
                    if ok:
                        current_sent += 1
                        total_sent += 1
                        await self.db.log_broadcast(
                            current_id,
                            account_id,
                            group["id"],
                            group["title"],
                            "sent",
                            None,
                        )
                    else:
                        current_failed += 1
                        total_failed += 1
                        await self.db.log_broadcast(
                            current_id,
                            account_id,
                            group["id"],
                            group["title"],
                            "failed",
                            error,
                        )
                        logger.warning(
                            "Ошибка отправки в группу %s (%s): %s",
                            group["title"],
                            group["id"],
                            error,
                        )
                    await self.db.update_broadcast_progress(
                        current_id, current_sent, current_failed
                    )

                    fresh = await self.db.get_account_settings(account_id)
                    low = int(fresh["cooldown_min"]) if fresh else 30
                    high = int(fresh["cooldown_max"]) if fresh else 90
                    delay = random.randint(low, high) if high > low else low
                    if delay > 0:
                        await asyncio.sleep(delay)

                await self.db.finish_broadcast(
                    current_id, "done", current_sent, current_failed
                )
                current_id = None
        except asyncio.CancelledError:
            status = "stopped"
            if current_id is not None:
                with suppress(Exception):
                    await self.db.finish_broadcast(
                        current_id, "stopped", current_sent, current_failed
                    )
            raise
        except Exception as exc:
            status = "error"
            logger.exception("Критическая ошибка рассылки аккаунта %s", account_id)
            if current_id is not None:
                with suppress(Exception):
                    await self.db.finish_broadcast(
                        current_id, "error", current_sent, current_failed
                    )
            await notify_admins(
                self.bot,
                self.settings.admin_ids,
                f"⚠️ <b>Ошибка рассылки</b>\nАккаунт: {name}\n{escape(exc)}",
            )
        finally:
            if self._tasks.get(account_id) is asyncio.current_task():
                self._tasks.pop(account_id, None)
            if status == "stopped":
                title = "⏹ <b>Рассылка остановлена</b>"
            else:
                title = "⚠️ <b>Рассылка остановлена из-за ошибки</b>"
            await notify_admins(
                self.bot,
                self.settings.admin_ids,
                f"{title}\n"
                f"Аккаунт: {name}\n"
                f"Кругов: {rounds}\n"
                f"Отправлено: {total_sent}\n"
                f"Ошибок: {total_failed}",
            )

    async def _send_one(
        self, client: TelegramClient, group: Any, text: str
    ) -> tuple[bool, str | None]:
        try:
            peer = await self._peer(client, group)
            await client.send_message(peer, text)
            return True, None
        except errors.FloodWaitError as exc:
            await notify_admins(
                self.bot,
                self.settings.admin_ids,
                f"⏳ FloodWait: ждём {exc.seconds} сек. "
                f"(группа «{escape(group['title'])}»)",
            )
            await asyncio.sleep(exc.seconds + 1)
            try:
                peer = await self._peer(client, group)
                await client.send_message(peer, text)
                return True, None
            except Exception as retry_exc:
                return False, describe_telegram_error(retry_exc)
        except errors.SlowModeWaitError as exc:
            await asyncio.sleep(exc.seconds + 1)
            try:
                peer = await self._peer(client, group)
                await client.send_message(peer, text)
                return True, None
            except Exception as retry_exc:
                return False, describe_telegram_error(retry_exc)
        except Exception as exc:
            return False, describe_telegram_error(exc)

    @staticmethod
    async def _peer(client: TelegramClient, group: Any) -> Any:
        peer_type = str(group["peer_type"])
        if peer_type == "channel":
            access_hash = group["access_hash"]
            if access_hash is not None:
                return InputPeerChannel(int(group["chat_id"]), int(access_hash))
            return await client.get_input_entity(int(group["chat_id"]))
        if peer_type == "chat":
            return InputPeerChat(int(group["chat_id"]))
        return await client.get_input_entity(int(group["chat_id"]))
