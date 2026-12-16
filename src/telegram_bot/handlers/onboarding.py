"""Authorized onboarding presentation; provider instructions are static; checks follow later."""
import asyncio
from src.athletes import onboarding_manager as state
from src.telegram_bot.identity import trusted_telegram_id
from src.telegram_bot.source_instructions import get_source_instruction
from src.telegram_bot.keyboards import (
    SOURCE_BUTTONS, BTN_ALL_CONNECTED, BTN_SETUP_LATER,
    build_onboarding_menu, build_main_menu, build_source_instruction_menu,
)

ONBOARDING_TEXT = ('🚴 Настройка AI Cycling Coach\n\nТвой профиль подключён!\n\n'
                   'Настроим источники тренировочных данных и восстановления. '
                   'Выбери сервис, которым пользуешься. Можно подключить несколько сервисов последовательно.')
DIAGNOSTICS_PENDING = ('Автоматическая проверка данных пока недоступна. '
                       'Она появится на этапе 20.3.3. Подключение ещё не проверено.')
SKIPPED_TEXT = 'Настройка отложена. Вернуться к ней можно через «⚙️ Настройки».'


async def open_state(message, identity, *, force=False):
    return await asyncio.to_thread(state.start_onboarding, identity.athlete_id,
                                   trusted_telegram_id(message), force=force)


async def selection(message, identity, label):
    """Called only after fresh authorization by the start router."""
    if label == BTN_SETUP_LATER:
        await asyncio.to_thread(state.skip_onboarding, identity.athlete_id,
                                trusted_telegram_id(message))
        return SKIPPED_TEXT, build_main_menu()
    await open_state(message, identity, force=True)
    if label == BTN_ALL_CONNECTED:
        return DIAGNOSTICS_PENDING, build_onboarding_menu()
    if label in SOURCE_BUTTONS:
        return get_source_instruction(label), build_source_instruction_menu()
    raise ValueError('Unknown onboarding action')
