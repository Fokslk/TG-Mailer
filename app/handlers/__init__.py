from __future__ import annotations

from aiogram import Dispatcher

from app.handlers import accounts, broadcast, common, cooldown, groups, settings, templates


def setup_routers(dp: Dispatcher) -> None:
    dp.include_router(common.router)
    dp.include_router(accounts.router)
    dp.include_router(groups.router)
    dp.include_router(templates.router)
    dp.include_router(cooldown.router)
    dp.include_router(settings.router)
    dp.include_router(broadcast.router)
