from __future__ import annotations

import html
import re


def escape(value: object) -> str:
    return html.escape(str(value), quote=False)


def short(value: str, limit: int = 40) -> str:
    clean = " ".join(value.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def extract_code(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    match = re.search(r"(?<!\d)(\d{4,6})(?!\d)", text)
    if match:
        return match.group(1)
    digits = re.sub(r"\D", "", text)
    return digits or None


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    if not 10 <= len(digits) <= 15:
        return None
    return "+" + digits


def parse_cooldown(raw: str) -> tuple[int, int] | None:
    match = re.fullmatch(r"\s*(\d{1,6})\s*(?:-\s*(\d{1,6}))?\s*", raw)
    if not match:
        return None
    first = int(match.group(1))
    second = int(match.group(2)) if match.group(2) else first
    low, high = sorted((first, second))
    if high > 86_400:
        return None
    return low, high


def parse_tg_identifier(raw: str) -> str:
    value = raw.strip()
    value = re.sub(r"^https?://", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^t\.me/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^telegram\.me/", "", value, flags=re.IGNORECASE)
    value = value.split("?", 1)[0].split("#", 1)[0].strip().strip("/")
    return value
