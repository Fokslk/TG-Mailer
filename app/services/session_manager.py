from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from telethon import TelegramClient

from app.config import Settings
from app.db import Database

logger = logging.getLogger(__name__)


class AccountNotAuthorized(RuntimeError):
    pass


class SessionManager:
    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db
        self._clients: dict[int, TelegramClient] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    def session_path(self, session_name: str) -> Path:
        return self.settings.session_dir / f"{session_name}.session"

    def _lock(self, account_id: int) -> asyncio.Lock:
        return self._locks.setdefault(account_id, asyncio.Lock())

    async def get_client(self, account: Any) -> TelegramClient:
        account_id = int(account["id"])
        async with self._lock(account_id):
            current = self._clients.get(account_id)
            if current is not None and current.is_connected():
                try:
                    me = await current.get_me()
                except Exception as exc:
                    logger.warning(
                        "Не удалось проверить сессию аккаунта %s: %s", account_id, exc
                    )
                    raise RuntimeError(
                        f"Не удалось проверить сессию аккаунта: {exc}"
                    ) from exc
                if me is not None:
                    return current
                try:
                    await current.disconnect()
                except Exception:
                    pass
                self._clients.pop(account_id, None)
                await self.db.update_account_status(account_id, "error")
                logger.warning("Сессия аккаунта %s завершена", account_id)
                raise AccountNotAuthorized(
                    "Сессия аккаунта завершена. Удалите аккаунт и добавьте заново по номеру и коду."
                )
            if current is not None:
                try:
                    await current.disconnect()
                except Exception:
                    pass
                self._clients.pop(account_id, None)

            path = self.session_path(str(account["session_name"]))
            if not path.exists():
                await self.db.update_account_status(account_id, "error")
                raise AccountNotAuthorized(
                    "Файл сессии не найден. Подключите аккаунт заново."
                )

            client = TelegramClient(
                str(path),
                self.settings.api_id,
                self.settings.api_hash,
                connection_retries=5,
                retry_delay=2,
                timeout=20,
                request_retries=3,
                receive_updates=False,
            )
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise AccountNotAuthorized(
                        "Аккаунт не авторизован: сессия завершена. Удалите его и добавьте заново по номеру и коду."
                    )
                me = await client.get_me()
                if me is not None:
                    await self.db.update_account_profile(
                        account_id, me.id, me.username, me.first_name
                    )
                await self.db.update_account_status(account_id, "active")
                self._clients[account_id] = client
                logger.info("Аккаунт %s подключён (%s)", account_id, account["phone"])
                return client
            except AccountNotAuthorized:
                await self.db.update_account_status(account_id, "error")
                try:
                    await client.disconnect()
                except Exception:
                    pass
                raise
            except Exception as exc:
                await self.db.update_account_status(account_id, "error")
                try:
                    await client.disconnect()
                except Exception:
                    pass
                logger.exception("Ошибка подключения аккаунта %s", account_id)
                raise RuntimeError(f"Не удалось подключить аккаунт: {exc}") from exc

    async def connect_all(self) -> None:
        accounts = await self.db.get_all_accounts()
        for account in accounts:
            try:
                await self.get_client(account)
            except Exception as exc:
                logger.warning(
                    "Аккаунт %s не подключён при старте: %s", account["id"], exc
                )

    async def disconnect(self, account_id: int) -> None:
        client = self._clients.pop(account_id, None)
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                logger.exception("Ошибка отключения аккаунта %s", account_id)

    async def delete_session(self, account_id: int, session_name: str) -> None:
        await self.disconnect(account_id)
        path = self.session_path(session_name)
        for suffix in ("", "-journal"):
            candidate = Path(str(path) + suffix)
            try:
                if candidate.exists():
                    candidate.unlink()
            except OSError:
                logger.exception("Не удалось удалить файл сессии %s", candidate)

    async def close_all(self) -> None:
        for account_id in list(self._clients):
            await self.disconnect(account_id)
