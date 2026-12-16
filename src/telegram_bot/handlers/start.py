from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, ReplyKeyboardRemove
from src.telegram_bot.identity import AccessStatus, resolve_identity
from src.telegram_bot.handlers.registration import handle_id
from src.telegram_bot.handlers import onboarding
from src.athletes.onboarding_manager import IN_PROGRESS
from src.telegram_bot.text_navigation import resolve_label, looks_like_secret
from src.telegram_bot.keyboards import (
    BTN_LAST_WORKOUT, BTN_RECOVERY, BTN_TODAY, BTN_TRAINING_PLAN,
    BTN_TRAINING_FORM, BTN_GOALS, BTN_ASK_COACH, BTN_SETTINGS,
    MAIN_MENU_BUTTONS, build_main_menu,
    BTN_CONNECT, BTN_LINK, BTN_HELP, GUEST_MENU_BUTTONS, build_guest_menu,
    BTN_BACK, build_connection_menu, ONBOARDING_BUTTONS, build_onboarding_menu,
)

WELCOME_TEXT = (
    '🚴 Добро пожаловать в AI Cycling Coach!\n\n'
    'Я твой персональный ИИ-велотренер.\n\n'
    'Для анализа тренировок, восстановления и планирования нагрузки '
    'необходимо подключить профиль Intervals.icu.\n\n'
    'Если профиль уже существует, выбери привязку к Telegram. '
    'На персональной Alpha подключение выполняет локальный администратор. '
    'Не отправляй API-ключи в чат.'
)
HELP_TEXT = (
    '🚴 AI Cycling Coach — помощь\n\n'
    '/start — открыть меню\n/help — показать справку\n/id — узнать свой Telegram ID\n\n'
    'Бот работает только в личных сообщениях. '
    'Персональные разделы доступны после привязки профиля. '
    'Не отправляй API-ключи в чат.'
)
ACCESS_REQUIRED = '🔒 Сначала необходимо привязать профиль спортсмена.'
ACCESS_UNAVAILABLE = 'Не удалось проверить доступ. Попробуй /start позже.'
LINK_PENDING = ('🔗 Привязка существующего профиля\n\n'
                '1. Отправь /id в этом чате.\n'
                '2. Локальный администратор сверит твой Telegram ID и привяжет профиль.\n'
                '3. После подтверждения отправь /start.\n\n'
                'Повторно вводить ключ Intervals.icu не нужно. Не отправляй API-ключи в чат.')
CONNECT_INSTRUCTIONS = (
    '🔗 Подключение Intervals.icu\n\n'
    '1. Открой https://intervals.icu.\n'
    '2. Войди в аккаунт или зарегистрируйся.\n'
    '3. Перейди в Settings (Настройки): https://intervals.icu/settings\n'
    '4. Прокрути страницу до Developer Settings (Настройки разработчика).\n'
    '5. Найди пункт API Key.\n'
    '6. Создай ключ через Generate или открой существующий через View, если доступно.\n'
    '7. Скопируй API-ключ для безопасной локальной регистрации.\n\n'
    '8. Отправь /id для получения своего Telegram ID.\n'
    '9. Выполни регистрацию через локальный CLI администратора.\n'
    '10. После завершения отправь /start.\n\n'
    '🔒 Не отправляй ключ в Telegram или другие чаты. '
    'Ключ вводится только в локальном терминале.'
)
UNKNOWN_TEXT = 'Не удалось распознать запрос. Выбери раздел меню или отправь /help.'
SECRET_WARNING = ('🔒 Не отправляй API-ключи и токены в чат. '
                  'Если ты уже отправил настоящий ключ, отзови его и создай новый в сервисе.')
SECTION_INFO = {
    BTN_LAST_WORKOUT: (BTN_LAST_WORKOUT, 'Анализ выполненной тренировки и сравнение с предыдущими тренировками.'),
    BTN_RECOVERY: (BTN_RECOVERY, 'Оценка сна, HRV, пульса покоя и тренировочной готовности.'),
    BTN_TODAY: (BTN_TODAY, 'Персональная рекомендация на сегодня с учётом восстановления и доступного времени.'),
    BTN_TRAINING_PLAN: (BTN_TRAINING_PLAN, 'Адаптивное планирование и синхронизация календаря Intervals.icu.'),
    BTN_TRAINING_FORM: (BTN_TRAINING_FORM, 'Анализ нагрузки, регулярности и тренировочной динамики.'),
    BTN_GOALS: (BTN_GOALS, 'Управление тренировочными целями и подготовкой к соревнованиям.'),
    BTN_ASK_COACH: (BTN_ASK_COACH, 'Диалог с персональным ИИ-велотренером.'),
    BTN_SETTINGS: (BTN_SETTINGS, 'Управление профилем, источниками данных и тренировочными предпочтениями.'),
}

async def _reply(message: Message, text: str, markup) -> None:
    # Explicit plain text even if a future Bot default uses HTML/Markdown.
    await message.answer(text, reply_markup=markup, parse_mode=None)


async def _deny(message: Message, status: AccessStatus) -> None:
    if status == AccessStatus.UNLINKED:
        await _reply(message, ACCESS_REQUIRED, build_guest_menu())
    elif status == AccessStatus.UNAVAILABLE:
        await _reply(message, ACCESS_UNAVAILABLE, ReplyKeyboardRemove())
    # Invalid senders and non-private chats are ignored.


def greeting(name: str) -> str:
    # Remove control characters/newlines and bound the display name.
    safe_name = ' '.join(''.join(c for c in name if c.isprintable()).split())[:100]
    return f'🚴 Привет, {safe_name or "спортсмен"}!\n\nТвой профиль привязан.\nЧем займёмся сегодня?'


async def handle_start(message: Message) -> bool:
    identity = await resolve_identity(message)
    if identity.status == AccessStatus.AUTHORIZED:
        try:
            status = await onboarding.open_state(message, identity)
        except Exception:
            await _deny(message, AccessStatus.UNAVAILABLE)
            return False
        if status == IN_PROGRESS:
            await _reply(message, onboarding.ONBOARDING_TEXT, build_onboarding_menu())
        else:
            await _reply(message, greeting(identity.name or ''), build_main_menu())
        return True
    elif identity.status == AccessStatus.UNLINKED:
        await _reply(message, WELCOME_TEXT, build_guest_menu())
    else:
        await _deny(message, identity.status)
    return False


async def handle_help(message: Message) -> None:
    identity = await resolve_identity(message)
    if identity.status == AccessStatus.AUTHORIZED:
        await _reply(message, HELP_TEXT, build_main_menu())
    elif identity.status == AccessStatus.UNLINKED:
        await _reply(message, HELP_TEXT, build_guest_menu())
    else:
        await _deny(message, identity.status)


async def handle_menu_selection(message: Message) -> None:
    section = SECTION_INFO.get(resolve_label(message.text))
    if section is None:
        return
    identity = await resolve_identity(message)
    if identity.status != AccessStatus.AUTHORIZED:
        await _deny(message, identity.status)
        return
    if resolve_label(message.text) == BTN_SETTINGS:
        try:
            await onboarding.open_state(message, identity, force=True)
        except Exception:
            await _deny(message, AccessStatus.UNAVAILABLE)
            return
        await _reply(message, f"{BTN_SETTINGS}\n\n{onboarding.ONBOARDING_TEXT}", build_onboarding_menu())
        return
    title, description = section
    await _reply(message, f'{title}\n\n{description}\n\n🚧 Раздел пока находится в разработке.', build_main_menu())


async def handle_guest_selection(message: Message) -> None:
    label = resolve_label(message.text)
    if label not in GUEST_MENU_BUTTONS:
        return
    if label == BTN_HELP:
        await handle_help(message)
        return
    identity = await resolve_identity(message)
    if identity.status == AccessStatus.AUTHORIZED:
        await _reply(message, 'Твой профиль уже привязан.', build_main_menu())
    elif identity.status == AccessStatus.UNLINKED:
        await _reply(message, CONNECT_INSTRUCTIONS if label == BTN_CONNECT else LINK_PENDING,
                     build_connection_menu() if label == BTN_CONNECT else build_guest_menu())
    else:
        await _deny(message, identity.status)


async def handle_text_navigation(message: Message) -> None:
    if not isinstance(message.text, str):
        return
    label = resolve_label(message.text)
    if label in MAIN_MENU_BUTTONS:
        await handle_menu_selection(message)
    elif label in GUEST_MENU_BUTTONS:
        await handle_guest_selection(message)
    elif label in ONBOARDING_BUTTONS:
        identity = await resolve_identity(message)
        if identity.status != AccessStatus.AUTHORIZED:
            await _deny(message, identity.status)
            return
        try:
            text, markup = await onboarding.selection(message, identity, label)
        except Exception:
            await _deny(message, AccessStatus.UNAVAILABLE)
            return
        await _reply(message, text, markup)
    elif label == BTN_BACK:
        await handle_start(message)
    else:
        identity = await resolve_identity(message)
        if identity.status not in (AccessStatus.AUTHORIZED, AccessStatus.UNLINKED):
            await _deny(message, identity.status)
            return
        markup = build_main_menu() if identity.status == AccessStatus.AUTHORIZED else build_guest_menu()
        await _reply(message, SECRET_WARNING if looks_like_secret(message.text) else UNKNOWN_TEXT, markup)


def create_start_router() -> Router:
    router = Router(name='telegram_start')
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.message.register(handle_start, CommandStart())
    router.message.register(handle_help, Command('help'))
    router.message.register(handle_id, Command('id'))
    router.message.register(handle_text_navigation, F.text)
    return router
