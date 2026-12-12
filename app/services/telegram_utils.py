from __future__ import annotations

import re
from dataclasses import dataclass

from telethon import TelegramClient
from telethon.errors import (
    ChannelPrivateError,
    ChatAdminRequiredError,
    FloodWaitError,
    InviteHashExpiredError,
    InviteHashInvalidError,
    UserAlreadyParticipantError,
    UsernameNotOccupiedError,
)
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import Channel, Chat, ChatInviteAlready, User

from app.utils.text import parse_tg_identifier


class GroupResolveError(RuntimeError):
    pass


@dataclass(slots=True)
class ResolvedGroup:
    chat_id: int
    title: str
    username: str | None
    access_hash: int | None
    peer_type: str
    joined: bool = False


async def resolve_group(client: TelegramClient, raw: str) -> ResolvedGroup:
    value = parse_tg_identifier(raw)
    if not value:
        raise GroupResolveError("Пустая ссылка или username.")

    joined = False
    entity = None

    invite_hash = _extract_invite_hash(value)
    if invite_hash:
        try:
            invite = await client(CheckChatInviteRequest(invite_hash))
        except InviteHashExpiredError as exc:
            raise GroupResolveError("Срок действия invite-ссылки истёк.") from exc
        except InviteHashInvalidError as exc:
            raise GroupResolveError("Неверная invite-ссылка.") from exc

        if isinstance(invite, ChatInviteAlready):
            entity = invite.chat
        else:
            try:
                updates = await client(ImportChatInviteRequest(invite_hash))
                if not updates.chats:
                    raise GroupResolveError("Не удалось получить данные группы после входа.")
                entity = updates.chats[0]
                joined = True
            except UserAlreadyParticipantError:
                invite = await client(CheckChatInviteRequest(invite_hash))
                entity = invite.chat
    else:
        try:
            if re.fullmatch(r"-?\d+", value):
                entity = await client.get_entity(int(value))
            else:
                entity = await client.get_entity(value)
        except UsernameNotOccupiedError as exc:
            raise GroupResolveError("Группа с таким username не найдена.") from exc
        except ChannelPrivateError as exc:
            raise GroupResolveError(
                "Группа приватная. Добавьте её по invite-ссылке."
            ) from exc
        except (ValueError, TypeError) as exc:
            raise GroupResolveError(
                "Не удалось найти группу. Укажите @username, invite-ссылку или ID, "
                "который видит этот аккаунт."
            ) from exc

    if isinstance(entity, User):
        raise GroupResolveError("Это пользователь, а не группа. Укажите группу или канал.")
    if isinstance(entity, Channel):
        return ResolvedGroup(
            chat_id=int(entity.id),
            title=entity.title or value,
            username=entity.username,
            access_hash=entity.access_hash,
            peer_type="channel",
            joined=joined,
        )
    if isinstance(entity, Chat):
        return ResolvedGroup(
            chat_id=int(entity.id),
            title=entity.title or value,
            username=None,
            access_hash=None,
            peer_type="chat",
            joined=joined,
        )
    raise GroupResolveError("Telegram вернул неизвестный тип чата.")


def _extract_invite_hash(value: str) -> str | None:
    if value.startswith("+"):
        return value[1:]
    if value.startswith("joinchat/"):
        return value.split("/", 1)[1]
    return None


def describe_telegram_error(exc: Exception) -> str:
    if isinstance(exc, FloodWaitError):
        return f"Telegram просит подождать {exc.seconds} сек. Повторите позже."
    if isinstance(exc, ChatAdminRequiredError):
        return "Нужны права администратора в этой группе."
    if isinstance(exc, ChannelPrivateError):
        return "Группа приватная или аккаунт не состоит в ней."
    return str(exc)
