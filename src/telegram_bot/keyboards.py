from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

BTN_LAST_WORKOUT = '📊 Последняя тренировка'
BTN_RECOVERY = '❤️ Восстановление'
BTN_TODAY = '🚴 Тренировка сегодня'
BTN_TRAINING_PLAN = '📅 Тренировочный план'
BTN_TRAINING_FORM = '📈 Тренировочная форма'
BTN_GOALS = '🎯 Мои цели'
BTN_ASK_COACH = '💬 Спросить тренера'
BTN_SETTINGS = '⚙️ Настройки'
MAIN_MENU_BUTTONS = (BTN_LAST_WORKOUT, BTN_RECOVERY, BTN_TODAY, BTN_TRAINING_PLAN,
                     BTN_TRAINING_FORM, BTN_GOALS, BTN_ASK_COACH, BTN_SETTINGS)


def build_main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label) for label in MAIN_MENU_BUTTONS[i:i+2]]
                  for i in range(0, len(MAIN_MENU_BUTTONS), 2)],
        resize_keyboard=True, is_persistent=True,
        input_field_placeholder='Выбери раздел меню',
    )


BTN_CONNECT = '🚀 Подключить аккаунт'
BTN_LINK = '🔗 Привязать существующий профиль'
BTN_HELP = 'ℹ️ Помощь'
GUEST_MENU_BUTTONS = (BTN_CONNECT, BTN_LINK, BTN_HELP)


def build_guest_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label)] for label in GUEST_MENU_BUTTONS],
        resize_keyboard=True, is_persistent=True,
        input_field_placeholder='Подключи профиль спортсмена',
    )


BTN_BACK = '◀️ Назад'


def build_connection_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_BACK)]],
        resize_keyboard=True, is_persistent=True,
    )


BTN_ZWIFT = '🚴 Zwift'
BTN_MYWHOOSH = '🚴 MyWhoosh'
BTN_ROUVY = '🚴 ROUVY'
BTN_GARMIN = '⌚ Garmin Connect'
BTN_OTHER_SOURCES = '📱 Другие устройства и сервисы'
BTN_ALL_CONNECTED = '✅ Всё уже подключено'
BTN_SETUP_LATER = '⏩ Настроить позже'
SOURCE_BUTTONS = (BTN_ZWIFT, BTN_MYWHOOSH, BTN_ROUVY, BTN_GARMIN, BTN_OTHER_SOURCES)
ONBOARDING_BUTTONS = (*SOURCE_BUTTONS, BTN_ALL_CONNECTED, BTN_SETUP_LATER)


def build_onboarding_menu() -> ReplyKeyboardMarkup:
    rows = (ONBOARDING_BUTTONS[:2], ONBOARDING_BUTTONS[2:4],
            *((label,) for label in ONBOARDING_BUTTONS[4:]))
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label) for label in row] for row in rows],
        resize_keyboard=True, is_persistent=True,
        input_field_placeholder='Выбери источник данных',
    )


SOURCE_INSTRUCTION_BUTTONS = (BTN_BACK, BTN_ALL_CONNECTED, BTN_SETUP_LATER)


def build_source_instruction_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label)] for label in SOURCE_INSTRUCTION_BUTTONS],
        resize_keyboard=True, is_persistent=True,
        input_field_placeholder='Выбери дальнейшее действие',
    )


BTN_CONTINUE = '🚀 Продолжить'

def build_update_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=BTN_CONTINUE)]],
                               resize_keyboard=True, is_persistent=True)
