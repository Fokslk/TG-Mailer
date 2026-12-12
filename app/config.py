from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Не задана переменная {name}. Скопируйте .env.example в .env и заполните его."
        )
    return value


def _parse_admin_ids(raw: str) -> tuple[int, ...]:
    ids: list[int] = []
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            ids.append(int(chunk))
        except ValueError as exc:
            raise RuntimeError(f"ADMIN_IDS: «{chunk}» не является числом.") from exc
    if not ids:
        raise RuntimeError("ADMIN_IDS пуст. Укажите хотя бы один Telegram user ID.")
    return tuple(ids)


def _resolve_path(raw: str, default: str) -> Path:
    path = Path(raw.strip() or default)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    api_id: int
    api_hash: str
    admin_ids: tuple[int, ...]
    db_path: Path
    session_dir: Path
    log_dir: Path
    default_timezone: str

    @property
    def admins(self) -> tuple[int, ...]:
        return self.admin_ids


def load_settings() -> Settings:
    token = _required("BOT_TOKEN")
    api_id_raw = _required("API_ID")
    api_hash = _required("API_HASH")
    admins_raw = _required("ADMIN_IDS")

    try:
        api_id = int(api_id_raw)
    except ValueError as exc:
        raise RuntimeError("API_ID должен быть числом.") from exc

    settings = Settings(
        bot_token=token,
        api_id=api_id,
        api_hash=api_hash,
        admin_ids=_parse_admin_ids(admins_raw),
        db_path=_resolve_path(os.getenv("DB_PATH", ""), "data/bot.db"),
        session_dir=_resolve_path(os.getenv("SESSION_DIR", ""), "sessions"),
        log_dir=_resolve_path(os.getenv("LOG_DIR", ""), "logs"),
        default_timezone=os.getenv("DEFAULT_TIMEZONE", "Europe/Moscow").strip()
        or "Europe/Moscow",
    )

    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.session_dir.mkdir(parents=True, exist_ok=True)
    settings.log_dir.mkdir(parents=True, exist_ok=True)

    return settings
