"""Trusted local administrator operations. Never call from Telegram handlers."""
import sqlite3
from contextlib import closing

from src.athletes import athlete_manager as manager, credentials


class LinkingError(ValueError):
    """An expected, safe failure of a local binding operation."""


def link_existing_athlete(athlete_id: str, telegram_id: int | str) -> bool:
    """Bind an existing profile without replacing credentials or other fields.

    Return True for a new link, False for an already identical link.
    Caller must be a trusted local administrator who verified the recipient ID.
    This is not an authentication method for public users.
    """
    if not isinstance(athlete_id, str) or not athlete_id.strip():
        raise LinkingError('Не указан профиль спортсмена.')
    athlete_id = athlete_id.strip()
    canonical = manager.normalize_telegram_id(telegram_id)
    manager.initialize_athletes_table()
    with closing(sqlite3.connect(manager.DATABASE_PATH)) as con, con:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute('SELECT telegram_id FROM athletes WHERE athlete_id=?', (athlete_id,)).fetchone()
        if row is None:
            raise LinkingError('Профиль спортсмена не найден.')
        if row[0] is not None and row[0] != canonical:
            raise LinkingError('Профиль уже привязан к другому Telegram ID.')
        owner = con.execute('SELECT athlete_id FROM athletes WHERE telegram_id=?', (canonical,)).fetchone()
        if owner is not None and owner[0] != athlete_id:
            raise LinkingError('Telegram ID уже привязан к другому профилю.')
        key = con.execute('SELECT encrypted_api_key FROM credentials WHERE athlete_id=? AND provider=?', (athlete_id, 'intervals')).fetchone()
        if key is None:
            raise LinkingError('У профиля отсутствует сохранённый ключ Intervals.icu.')
        try:
            valid = bool(credentials.get_cipher().decrypt(key[0]).decode().strip())
        except Exception:
            raise LinkingError('Не удалось прочитать сохранённый ключ Intervals.icu.') from None
        if not valid:
            raise LinkingError('Сохранённый ключ Intervals.icu пуст.')
        if row[0] == canonical:
            return False
        con.execute('UPDATE athletes SET telegram_id=? WHERE athlete_id=? AND telegram_id IS NULL', (canonical, athlete_id))
        return True


def register_local_athlete(api_key: str, telegram_id: int | str) -> None:
    """Verify explicit key through the existing atomic registration service."""
    manager.register_athlete(api_key=api_key, telegram_id=manager.normalize_telegram_id(telegram_id))
