"""Static, public setup instructions; never infer connection status."""
from src.telegram_bot.keyboards import (
    BTN_ZWIFT, BTN_MYWHOOSH, BTN_ROUVY, BTN_GARMIN, BTN_OTHER_SOURCES,
)

SETTINGS_URL = 'https://intervals.icu/settings'
COMMON_START = (
    f'1. Открой {SETTINGS_URL} и войди в свой аккаунт.\n'
    '2. В Settings (Настройки) найди Connections (Подключения) или соответствующий блок интеграций.\n'
)
COMMON_END = (
    '\n\nВернись в бот: «Назад» — выбрать другой сервис, '
    '«Всё уже подключено» — перейти к проверке данных.\n'
    'Подключение пока не проверено. Не отправляй пароли, API-ключи и токены в чат.'
)
INSTRUCTIONS = {
    BTN_ZWIFT: (
        '🚴 Zwift — подключение\n\n' + COMMON_START +
        '3. Найди Zwift и выбери Connect (Подключить).\n'
        '4. Войди в Zwift на странице авторизации и разреши доступ.\n'
        '5. Проверь параметры импорта активностей и отправки запланированных тренировок, если доступны.\n'
        '6. После сохранения поездки проверь её появление в календаре Intervals.icu.\n\n'
        'Данные: выполненные поездки, мощность, пульс и каденс при наличии измерений.\n'
        'Справка: https://forum.intervals.icu/t/how-to-sync-a-zwift-ride-to-garmin-connect-to-intervals/86574'
    ),
    BTN_MYWHOOSH: (
        '🚴 MyWhoosh — подключение\n\n' + COMMON_START +
        '3. Найди MyWhoosh и выбери Connect (Подключить), если доступно.\n'
        '4. Авторизуйся в MyWhoosh и подтверди разрешения на официальной странице.\n'
        '5. Проверь импорт активностей и доступные параметры календаря.\n'
        '6. После поездки проверь её появление и наличие мощности, пульса и каденса в Intervals.icu.\n\n'
        'Если интеграция недоступна, следуй указаниям в настройках Intervals.icu или импортируй файл активности в Intervals.icu.\n'
        'Справка: https://mywhoosh.com/docs/partner-connections/\n'
        'Интеграция: https://mywhoosh.com/mywhoosh-5-0-0-is-out-now/'
    ),
    BTN_ROUVY: (
        '🚴 ROUVY — подключение\n\n' + COMMON_START +
        '3. Найди ROUVY в списке интеграций и следуй инструкции в этом блоке.\n'
        '4. Если для авторизации требуется перейти в ROUVY, открой официальный личный кабинет '
        'и в Connected Apps and Devices (Подключённые приложения и устройства) выбери Intervals.icu.\n'
        '5. Подтверди разрешения и проверь параметры синхронизации, если доступны.\n'
        '6. После поездки проверь её появление в календаре Intervals.icu.\n\n'
        'Данные датчиков зависят от записи. Получение задания дня зависит от настроек интеграции.'
    ),
    BTN_GARMIN: (
        '⌚ Garmin Connect — подключение\n\n' + COMMON_START +
        '3. Найди Garmin Connect и выбери Connect (Подключить).\n'
        '4. Войди в Garmin и подтверди нужные разрешения.\n'
        '5. Проверь Download activities (Загрузка активностей), Download Wellness '
        '(Загрузка данных восстановления) и, при необходимости, Upload planned workouts '
        '(Отправка запланированных тренировок).\n'
        '6. Синхронизируй устройство с Garmin Connect и проверь календарь и данные восстановления Intervals.icu.\n\n'
        'Сон, HRV и пульс покоя доступны при наличии совместимых измерений и разрешений. '
        'Отдельный Garmin API подключать не требуется. Garmin Training Load может быть недоступен.\n'
        'Справка: https://forum.intervals.icu/t/download-activities-from-garmin-connect/2249'
    ),
    BTN_OTHER_SOURCES: (
        '📱 Другие устройства и сервисы\n\n' + COMMON_START +
        '3. Найди свою платформу среди доступных интеграций (например, Wahoo или Suunto).\n'
        '4. Если она доступна, начни подключение в Intervals.icu и следуй указаниям для авторизации.\n'
        '5. Если прямой интеграции нет, экспортируй файл FIT из своего сервиса, если поддерживается, '
        'и импортируй его в календарь Intervals.icu.\n'
        '6. Проверь появление тренировки и доступность записанных показателей.\n\n'
        'Не импортируй одну поездку повторно без необходимости. Доступность восстановления и отправки заданий зависит от платформы.'
    ),
}


def get_source_instruction(label: str) -> str:
    return INSTRUCTIONS[label] + COMMON_END
