from aiogram.fsm.state import State, StatesGroup


class AddAccount(StatesGroup):
    phone = State()
    code = State()
    password = State()


class AddGroup(StatesGroup):
    value = State()


class AddTemplate(StatesGroup):
    text = State()


class EditTemplate(StatesGroup):
    text = State()


class Cooldown(StatesGroup):
    value = State()


class DefaultCooldown(StatesGroup):
    value = State()


class AdminGrant(StatesGroup):
    user = State()
    days = State()
