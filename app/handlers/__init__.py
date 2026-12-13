from __future__ import annotations

from aiogram import Dispatcher

from app.handlers import (
    accounts,
    admin,
    broadcast,
    common,
    cooldown,
    groups,
    payment,
    settings,
    templates,
)


def setup_routers(dp: Dispatcher) -> None:
    dp.include_router(common.router)
    dp.include_router(payment.router)
    dp.include_router(admin.router)
    dp.include_router(accounts.router)
    dp.include_router(groups.router)
    dp.include_router(templates.router)
    dp.include_router(cooldown.router)
    dp.include_router(settings.router)
    dp.include_router(broadcast.router)
