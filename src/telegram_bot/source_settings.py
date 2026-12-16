"""Manage actual supported training routing, never credentials in Telegram."""
import json
import sqlite3
from contextlib import closing


def current_sources(athlete_id):
    from src.athletes.athlete_manager import get_athlete
    athlete = get_athlete(athlete_id)
    if athlete is None:
        raise ValueError('Unknown athlete')
    return athlete['data_sources']


def proposed_sources(old, enable_garmin):
    """Intervals remains primary. Preserve unrelated source configuration."""
    if not isinstance(old, dict) or type(enable_garmin) is not bool:
        raise ValueError('Invalid source configuration')
    result = json.loads(json.dumps(old))
    training = result.get('training')
    if not isinstance(training, dict) or training.get('primary') != 'intervals':
        raise ValueError('Unsupported primary source')
    additional = training.get('additional', [])
    if not isinstance(additional,list) or any(x != 'garmin' for x in additional):
        raise ValueError('Unsupported additional source')
    training['additional'] = ['garmin'] if enable_garmin else []
    # The current loader only routes training; do not pretend recovery or detail routing is implemented.
    return result


def confirm_sources(athlete_id, old, enable_garmin):
    from src.athletes import athlete_manager as manager
    new = proposed_sources(old, enable_garmin)
    if enable_garmin:
        key = manager.get_stored_api_key(athlete_id, 'garmin')
        if not isinstance(key,str) or not key.strip():
            raise ValueError('No personal Garmin credential')
        # Verify the explicit athlete-specific key, not environment fallback.
        rows = manager.get_registered_athlete_activities(athlete_id, days=7)
        if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
            raise ValueError('Garmin access not verified')
    manager.initialize_athletes_table()
    with closing(sqlite3.connect(manager.DATABASE_PATH)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT data_sources FROM athletes WHERE athlete_id=?', (athlete_id,)).fetchone()
        if row is None or json.loads(row[0]) != old:
            raise ValueError('Source settings changed')
        db.execute('UPDATE athletes SET data_sources=? WHERE athlete_id=?', (json.dumps(new, ensure_ascii=False), athlete_id))
    return new


def render_sources(sources):
    training = sources.get('training', {})
    return ('Основной источник тренировок: '+str(training.get('primary','не указан'))+'\n'
            'Прямой Garmin (дополнительный источник тренировок): '+('включён' if 'garmin' in training.get('additional',[]) else 'выключен')+'\n'
            'Восстановление: Intervals.icu. Подключения Zwift, MyWhoosh, ROUVY и Garmin Connect настраиваются там.\n'
            'Настройка маршрута не подтверждает наличие свежих данных. Отдельный Garmin-ключ не отправляй в Telegram.')
