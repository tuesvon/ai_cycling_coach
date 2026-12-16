"""Per-athlete release acknowledgements. All writes recheck the binding."""
import sqlite3
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from src.athletes import athlete_manager as manager

@contextmanager
def _transaction():
    manager.initialize_athletes_table()
    with closing(sqlite3.connect(manager.DATABASE_PATH)) as con, con:
        con.execute('PRAGMA foreign_keys=ON')
        con.execute('BEGIN IMMEDIATE')
        yield con

def _initialize(con):
    exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='athlete_bot_version'").fetchone()
    con.execute("""CREATE TABLE IF NOT EXISTS athlete_bot_version (
        athlete_id TEXT PRIMARY KEY REFERENCES athletes(athlete_id) ON DELETE CASCADE,
        telegram_id TEXT NOT NULL, acknowledged_version TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    if not exists:
        # Only profiles already linked when the feature is first installed need a notice.
        con.execute("""INSERT INTO athlete_bot_version
            SELECT athlete_id, telegram_id, '', ? FROM athletes WHERE telegram_id IS NOT NULL""",
            (_now(),))

def _now():
    return datetime.now(timezone.utc).isoformat()

def initialize_versions():
    with _transaction() as con:
        _initialize(con)

def _check(con, athlete_id, telegram_id):
    uid = manager.normalize_telegram_id(telegram_id)
    if not con.execute('SELECT 1 FROM athletes WHERE athlete_id=? AND telegram_id=?', (athlete_id, uid)).fetchone():
        raise ValueError('Profile unavailable')
    return uid

def _version(version):
    if not isinstance(version, str) or not version.strip() or len(version)>100:
        raise ValueError('Invalid release version')

def needs_notice(athlete_id, telegram_id, version):
    _version(version)
    with _transaction() as con:
        uid = _check(con, athlete_id, telegram_id)
        _initialize(con)
        row = con.execute('SELECT telegram_id, acknowledged_version FROM athlete_bot_version WHERE athlete_id=?', (athlete_id,)).fetchone()
        if row is None or row[0] != uid:
            # New link after rollout: start at current release, without a historical notice.
            _save(con, athlete_id, uid, version)
            return False
        return row[1] != version

def _save(con, athlete_id, uid, version):
    con.execute("""INSERT INTO athlete_bot_version VALUES (?,?,?,?)
        ON CONFLICT(athlete_id) DO UPDATE SET telegram_id=excluded.telegram_id,
        acknowledged_version=excluded.acknowledged_version, updated_at=excluded.updated_at""",
        (athlete_id, uid, version, _now()))

def acknowledge(athlete_id, telegram_id, version):
    _version(version)
    with _transaction() as con:
        uid = _check(con, athlete_id, telegram_id)
        _initialize(con)
        _save(con, athlete_id, uid, version)
