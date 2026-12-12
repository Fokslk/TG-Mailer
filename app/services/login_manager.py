from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from app.config import Settings

logger = logging.getLogger(__name__)


class LoginError(RuntimeError):
    pass


class LoginExpired(LoginError):
    pass


class AlreadyAuthorized(LoginError):
    pass


def describe_code_delivery(code_type: object) -> str:
    name = type(code_type).__name__
    if name == "SentCodeTypeApp":
        return "в чат Telegram"
    if name in {"SentCodeTypeSms", "SentCodeTypeSmsWord", "SentCodeTypeSmsPhrase", "SentCodeTypeFirebaseSms"}:
        return "по SMS"
    if name == "SentCodeTypeCall":
        return "звонком — код продиктуют"
    if name == "SentCodeTypeFlashCall":
        return "входящим звонком"
    if name == "SentCodeTypeMissedCall":
        return "пропущенным звонком"
    if name == "SentCodeTypeEmailCode":
        pattern = getattr(code_type, "email_pattern", "")
        return f"на email {pattern}".strip()
    if name == "SentCodeTypeFragmentSms":
        return "через Fragment"
    if name == "SentCodeTypeSetUpEmailRequired":
        return "в Telegram, но сначала нужно привязать email к аккаунту"
    return "в Telegram"


@dataclass(slots=True)
class PendingLogin:
    admin_id: int
    client: TelegramClient
    phone: str
    phone_code_hash: str
    session_name: str
    session_path: Path
    code_hint: str = "в Telegram"
    created_at: float = 0.0
    fresh: bool = True


class LoginManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._pending: dict[int, PendingLogin] = {}
        self._lock = asyncio.Lock()

    def get(self, admin_id: int) -> PendingLogin | None:
        return self._pending.get(admin_id)

    async def _drop_pending(self, admin_id: int) -> None:
        old = self._pending.pop(admin_id, None)
        if old is not None:
            await self._cleanup(old)

    async def start(self, admin_id: int, phone: str) -> PendingLogin:
        async with self._lock:
            existing = self._pending.get(admin_id)
            if (
                existing is not None
                and existing.phone == phone
                and existing.client.is_connected()
                and time.monotonic() - existing.created_at < 180
            ):
                existing.fresh = False
                logger.info(
                    "Повторно используется код для %s (админ %s), hash: %s…",
                    phone,
                    admin_id,
                    existing.phone_code_hash[:8],
                )
                return existing

            await self._drop_pending(admin_id)

            session_name = f"acc_{uuid4().hex}"
            session_path = self.settings.session_dir / f"{session_name}.session"
            client = TelegramClient(
                str(session_path),
                self.settings.api_id,
                self.settings.api_hash,
                connection_retries=3,
                retry_delay=2,
                timeout=20,
                receive_updates=False,
            )
            try:
                await client.connect()
                if await client.is_user_authorized():
                    raise AlreadyAuthorized(
                        "Эта сессия уже авторизована. Начните добавление заново."
                    )
                sent = await client.send_code_request(phone)
                pending = PendingLogin(
                    admin_id=admin_id,
                    client=client,
                    phone=phone,
                    phone_code_hash=sent.phone_code_hash,
                    session_name=session_name,
                    session_path=session_path,
                    code_hint=describe_code_delivery(sent.type),
                    created_at=time.monotonic(),
                )
                self._pending[admin_id] = pending
                logger.info(
                    "Запрошен код для %s (админ %s), тип: %s, hash: %s…, повтор: %s",
                    phone,
                    admin_id,
                    type(sent.type).__name__,
                    sent.phone_code_hash[:8],
                    type(sent.next_type).__name__ if sent.next_type else "-",
                )
                return pending
            except Exception:
                await self._cleanup_client(client, session_path)
                raise

    async def resend_code(self, admin_id: int) -> PendingLogin:
        pending = self._pending.get(admin_id)
        if pending is None:
            raise LoginExpired("Сессия входа истекла. Начните добавление аккаунта заново.")
        sent = await pending.client.send_code_request(pending.phone)
        pending.phone_code_hash = sent.phone_code_hash
        pending.code_hint = describe_code_delivery(sent.type)
        pending.created_at = time.monotonic()
        pending.fresh = True
        logger.info(
            "Код запрошен повторно для %s (админ %s), hash: %s…",
            pending.phone,
            admin_id,
            sent.phone_code_hash[:8],
        )
        return pending

    async def submit_code(
        self, admin_id: int, code: str
    ) -> tuple[object | None, bool]:
        pending = self._pending.get(admin_id)
        if pending is None:
            raise LoginExpired("Сессия входа истекла. Начните добавление аккаунта заново.")
        logger.info(
            "Проверка кода: админ %s, длина %s, hash: %s…",
            admin_id,
            len(code),
            pending.phone_code_hash[:8],
        )
        try:
            await pending.client.sign_in(
                phone=pending.phone,
                code=code,
                phone_code_hash=pending.phone_code_hash,
            )
        except SessionPasswordNeededError:
            return None, True
        me = await pending.client.get_me()
        return me, False

    async def submit_password(self, admin_id: int, password: str) -> object:
        pending = self._pending.get(admin_id)
        if pending is None:
            raise LoginExpired("Сессия входа истекла. Начните добавление аккаунта заново.")
        await pending.client.sign_in(password=password)
        me = await pending.client.get_me()
        if me is None:
            raise LoginError("Не удалось получить данные аккаунта после входа.")
        return me

    async def finish(self, admin_id: int) -> PendingLogin:
        pending = self._pending.pop(admin_id, None)
        if pending is None:
            raise LoginExpired("Сессия входа истекла.")
        try:
            await pending.client.disconnect()
        except Exception:
            logger.exception("Ошибка отключения временного клиента")
        return pending

    async def cancel(self, admin_id: int) -> None:
        pending = self._pending.pop(admin_id, None)
        if pending is not None:
            await self._cleanup(pending)

    async def close_all(self) -> None:
        for admin_id in list(self._pending):
            await self.cancel(admin_id)

    async def _cleanup(self, pending: PendingLogin) -> None:
        await self._cleanup_client(pending.client, pending.session_path)

    @staticmethod
    async def _cleanup_client(client: TelegramClient, session_path: Path) -> None:
        try:
            await client.disconnect()
        except Exception:
            pass
        for suffix in ("", "-journal"):
            candidate = Path(str(session_path) + suffix)
            try:
                if candidate.exists():
                    candidate.unlink()
            except OSError:
                logger.exception("Не удалось удалить временную сессию %s", candidate)
