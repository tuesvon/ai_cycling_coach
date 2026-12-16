"""User input and safe diagnostic helpers for stage 20 acceptance."""
from datetime import date, datetime
import logging
import sqlite3
import traceback

LOG = logging.getLogger('coach.acceptance')
DAYS = ('Понедельник','Вторник','Среда','Четверг','Пятница','Суббота','Воскресенье')
SOURCES = ('trainer','pedals','crank','spider','unknown','none')
SOURCE_LABELS = ('Велостанок','Педали','Шатуны','Паук системы','Другой измеритель','Нет измерителя')
DEVICE_QUESTIONS = ('Есть ли велостанок?', 'Есть ли пульсометр?', 'Есть ли датчик каденса?')


def parse_date(text):
    value = text.strip()
    for fmt in ('%d.%m.%Y', '%Y-%m-%d'):
        try:
            parsed = datetime.strptime(value, fmt).date()
            if parsed.strftime(fmt) == value:
                return parsed
        except ValueError:
            pass
    raise ValueError('Invalid date format')


def parse_minutes(text, minimum=0, maximum=240):
    value = text.strip()
    if not value.isascii() or not value.isdecimal() or len(value) > 3:
        raise ValueError('Invalid minutes')
    minutes = int(value)
    if not minimum <= minutes <= maximum:
        raise ValueError('Invalid minutes')
    return minutes


def parse_yes_no(text):
    value = text.strip().casefold()
    if value in ('да','1'): return '1'
    if value in ('нет','2'): return '0'
    raise ValueError('Invalid choice')


def schedule_text(values):
    return '\n'.join(f'{day}: {v} мин' if v else f'{day}: отдых' for day,v in zip(DAYS,values)) + f'\nВсего: {sum(values)//60} ч {sum(values)%60} мин'


def diagnostic(exc, step):
    # No exception message, request, URL, athlete identifier or locals in logs.
    frames = traceback.extract_tb(exc.__traceback__)
    location = frames[-1] if frames else None
    LOG.warning('stage20 step=%s error=%s location=%s:%s', step, type(exc).__name__, location.name if location else '-', location.lineno if location else '-')
    import requests
    if isinstance(exc,requests.exceptions.RequestException):
        status=getattr(getattr(exc,'response',None),'status_code',None)
        if type(status) is int: LOG.warning('stage20 step=%s HTTP=%d',step,status)
        return 'Ошибка связи с внешним сервисом. Проверь подключение. Запрос не будет повторён автоматически.'
    if type(exc).__name__=='LLMError':
        return 'Не удалось получить ответ от Ollama. Проверь доступность модели и журнал.'
    if isinstance(exc, sqlite3.Error):
        return 'Ошибка локального хранилища. Данные не следует изменять повторно до проверки журнала.'
    if isinstance(exc, ValueError):
        return 'Не удалось проверить входные данные или текущее состояние. Открой раздел заново. Причина записана в технический журнал.'
    return 'Не удалось выполнить действие. Проверь технический журнал; запрос не будет повторён автоматически.'
