from __future__ import annotations

from typing import Iterable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder

from app.services.access import SUBSCRIPTION_PACKAGES, package_label, package_price
from app.utils.text import short

TIMEZONES = [
    ("Europe/Moscow", "Москва (UTC+3)"),
    ("Europe/Kyiv", "Киев (UTC+2/3)"),
    ("Europe/Minsk", "Минск (UTC+3)"),
    ("Asia/Yekaterinburg", "Екатеринбург (UTC+5)"),
    ("Asia/Novosibirsk", "Новосибирск (UTC+7)"),
    ("Asia/Almaty", "Алматы (UTC+5)"),
    ("UTC", "UTC"),
]


def main_reply_keyboard(is_admin: bool = False) -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    builder.button(text="👤 Аккаунты")
    builder.button(text="💫 Подписка")
    if is_admin:
        builder.button(text="⚙️ Настройки")
        builder.button(text="🛠 Админка")
    builder.button(text="ℹ️ Помощь")
    if is_admin:
        builder.adjust(2, 2, 1)
    else:
        builder.adjust(2, 1)
    return builder.as_markup(resize_keyboard=True)


def cancel_reply_keyboard() -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    builder.button(text="Отмена")
    return builder.as_markup(resize_keyboard=True)


def code_keypad() -> InlineKeyboardMarkup:
    def digit(value: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=value, callback_data=f"code:digit:{value}")

    rows = [
        [digit("1"), digit("2"), digit("3")],
        [digit("4"), digit("5"), digit("6")],
        [digit("7"), digit("8"), digit("9")],
        [
            InlineKeyboardButton(text="⌫", callback_data="code:back"),
            digit("0"),
            InlineKeyboardButton(text="✅", callback_data="code:submit"),
        ],
        [InlineKeyboardButton(text="🔄 Отправить код заново", callback_data="acc:resend")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def main_inline_keyboard(is_admin: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="👤 Аккаунты", callback_data="acc:list")
    builder.button(text="💫 Подписка", callback_data="pay:menu")
    if is_admin:
        builder.button(text="⚙️ Настройки", callback_data="set:menu")
        builder.button(text="🛠 Админка", callback_data="adm:menu")
        builder.adjust(2, 2)
    else:
        builder.adjust(2)
    return builder.as_markup()


def payment_keyboard(show_back: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for days in SUBSCRIPTION_PACKAGES:
        builder.button(
            text=f"{package_label(days)} — {package_price(days)} ⭐",
            callback_data=f"pay:buy:{days}",
        )
    if show_back:
        builder.button(text="⬅️ Главное меню", callback_data="back:main")
    builder.adjust(1)
    return builder.as_markup()


def admin_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Выдать дни", callback_data="adm:grant")
    builder.button(text="👥 Пользователи", callback_data="adm:users")
    builder.button(text="⬅️ Главное меню", callback_data="back:main")
    builder.adjust(2, 1)
    return builder.as_markup()


def admin_users_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Выдать дни", callback_data="adm:grant")
    builder.button(text="⬅️ Назад", callback_data="adm:menu")
    builder.adjust(2)
    return builder.as_markup()


def accounts_keyboard(accounts: Iterable) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for account in accounts:
        status = "✅" if account["status"] == "active" else "⚠️"
        name = account["first_name"] or account["username"] or account["phone"]
        builder.button(
            text=f"{status} {short(str(name), 36)}",
            callback_data=f"acc:view:{account['id']}",
        )
    builder.button(text="➕ Добавить аккаунт", callback_data="acc:add")
    builder.button(text="⬅️ Главное меню", callback_data="back:main")
    builder.adjust(1)
    return builder.as_markup()


def account_card_keyboard(account_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="👥 Группы", callback_data=f"grp:list:{account_id}")
    builder.button(text="📝 Шаблоны", callback_data=f"tpl:list:{account_id}")
    builder.button(text="⏱ КД", callback_data=f"cd:menu:{account_id}")
    builder.button(text="📊 Статистика", callback_data=f"bc:stats:{account_id}")
    builder.button(text="▶️ Запустить", callback_data=f"bc:start:{account_id}")
    builder.button(text="⏹ Остановить", callback_data=f"bc:stop:{account_id}")
    builder.button(text="🗑 Удалить аккаунт", callback_data=f"acc:delete:{account_id}")
    builder.button(text="⬅️ К аккаунтам", callback_data="acc:list")
    builder.adjust(2, 2, 2, 1, 1)
    return builder.as_markup()


def groups_keyboard(account_id: int, groups: Iterable) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for group in groups:
        title = short(str(group["title"]), 32)
        builder.button(text=f"❌ {title}", callback_data=f"grp:del:{group['id']}")
    builder.button(text="➕ Добавить группу", callback_data=f"grp:add:{account_id}")
    builder.button(text="⬅️ К аккаунту", callback_data=f"acc:view:{account_id}")
    builder.adjust(1)
    return builder.as_markup()


def group_delete_keyboard(group_id: int, account_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🗑 Удалить", callback_data=f"grp:del_confirm:{group_id}")
    builder.button(text="⬅️ Отмена", callback_data=f"grp:list:{account_id}")
    builder.adjust(2)
    return builder.as_markup()


def templates_keyboard(account_id: int, templates: Iterable) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for template in templates:
        preview = short(str(template["text"]), 30)
        builder.button(text=f"✏️ {preview}", callback_data=f"tpl:edit:{template['id']}")
        builder.button(text="🗑", callback_data=f"tpl:del:{template['id']}")
    builder.button(text="➕ Добавить шаблон", callback_data=f"tpl:add:{account_id}")
    builder.button(text="⬅️ К аккаунту", callback_data=f"acc:view:{account_id}")
    builder.adjust(2)
    return builder.as_markup()


def template_delete_keyboard(template_id: int, account_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🗑 Удалить", callback_data=f"tpl:del_confirm:{template_id}")
    builder.button(text="⬅️ Отмена", callback_data=f"tpl:list:{account_id}")
    builder.adjust(2)
    return builder.as_markup()


def cooldown_keyboard(account_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Изменить КД", callback_data=f"cd:set:{account_id}")
    builder.button(text="⬅️ К аккаунту", callback_data=f"acc:view:{account_id}")
    builder.adjust(1)
    return builder.as_markup()


def settings_keyboard(current_timezone: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🌍 Часовой пояс", callback_data="set:tz")
    builder.button(text="⏱ КД по умолчанию", callback_data="set:cd")
    builder.button(text="⬅️ Главное меню", callback_data="back:main")
    builder.adjust(1)
    return builder.as_markup()


def timezones_keyboard(current: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for zone, label in TIMEZONES:
        mark = "✅ " if zone == current else ""
        builder.button(text=f"{mark}{label}", callback_data=f"set:tz:{zone}")
    builder.button(text="⬅️ Назад", callback_data="set:menu")
    builder.adjust(1)
    return builder.as_markup()


def delete_account_keyboard(account_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🗑 Удалить", callback_data=f"acc:delete_confirm:{account_id}")
    builder.button(text="⬅️ Отмена", callback_data=f"acc:view:{account_id}")
    builder.adjust(2)
    return builder.as_markup()


def back_to_main_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Главное меню", callback_data="back:main")
    return builder.as_markup()
