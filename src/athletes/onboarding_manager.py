"""Persistent onboarding state. No provider calls or changes to athlete settings."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from src.athletes import athlete_manager as manager

NOT_STARTED = 'not_started'
IN_PROGRESS = 'in_progress'
SKIPPED = 'skipped'
COMPLETED = 'completed'


def _operate(athlete_id, telegram_id, action):
    uid = manager.normalize_telegram_id(telegram_id)
    manager.initialize_athletes_table()
    with closing(sqlite3.connect(manager.DATABASE_PATH)) as con, con:
        con.execute('PRAGMA foreign_keys=ON')
        con.execute('BEGIN IMMEDIATE')
        if con.execute('SELECT 1 FROM athletes WHERE athlete_id=? AND telegram_id=?',
                       (athlete_id, uid)).fetchone() is None:
            raise ValueError('Profile unavailable')
        con.execute('''CREATE TABLE IF NOT EXISTS athlete_onboarding (
            athlete_id TEXT PRIMARY KEY REFERENCES athletes(athlete_id) ON DELETE CASCADE,
            status TEXT NOT NULL CHECK(status IN ('not_started','in_progress','skipped','completed')),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT
        )''')
        row = con.execute('SELECT status FROM athlete_onboarding WHERE athlete_id=?', (athlete_id,)).fetchone()
        current = row[0] if row else NOT_STARTED
        target = current
        if action == 'auto' and current == NOT_STARTED:
            target = IN_PROGRESS
        elif action == 'open':
            target = IN_PROGRESS
        elif action == 'complete':
            target = COMPLETED
        elif action == 'skip' and current != COMPLETED:
            target = SKIPPED
        if target != current:
            now = datetime.now(timezone.utc).isoformat()
            con.execute('''INSERT INTO athlete_onboarding VALUES (?,?,?,?,?)
                ON CONFLICT(athlete_id) DO UPDATE SET status=excluded.status,
                updated_at=excluded.updated_at, completed_at=excluded.completed_at''',
                        (athlete_id, target, now, now, now if target == COMPLETED else None))
        return target


def get_status(athlete_id, telegram_id):
    return _operate(athlete_id, telegram_id, 'read')


def start_onboarding(athlete_id, telegram_id, *, force=False):
    return _operate(athlete_id, telegram_id, 'open' if force else 'auto')


def skip_onboarding(athlete_id, telegram_id):
    return _operate(athlete_id, telegram_id, 'skip')


def complete_onboarding(athlete_id, telegram_id):
    return _operate(athlete_id, telegram_id, 'complete')
