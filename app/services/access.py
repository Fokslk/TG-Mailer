from __future__ import annotations

from app.utils.time import format_dt, from_iso, utc_now

PAYWALL_TEXT = (
    "Доступ к боту — <b>50 ⭐ за день</b>.\n\n"
    "Оформите подписку, чтобы подключать аккаунты и запускать рассылку. "
    "После оплаты дни начислятся автоматически."
)

STARS_PER_DAY = 50
SUBSCRIPTION_PACKAGES = (1, 7, 30)


def subscription_active(value: str | None) -> bool:
    if not value:
        return False
    try:
        return from_iso(value) > utc_now()
    except Exception:
        return False


def subscription_label(value: str | None, tz_name: str) -> str:
    if not value:
        return "не активна"
    try:
        moment = from_iso(value)
    except Exception:
        return "не активна"
    if moment <= utc_now():
        return f"истекла {format_dt(moment, tz_name)}"
    return f"активна до {format_dt(moment, tz_name)}"


def package_price(days: int) -> int:
    return days * STARS_PER_DAY


def package_label(days: int) -> str:
    return {1: "1 день", 7: "7 дней", 30: "30 дней"}.get(days, f"{days} дн.")
