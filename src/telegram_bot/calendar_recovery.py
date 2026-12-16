"""Read-only remote reconciliation of durable calendar attempts.

Never retransmit a mutation. Old edit attempts without an intent are blocked.
A missing event in a date window is not proof of deletion (it may be moved).
"""
import json
import sqlite3
from contextlib import closing
from datetime import date

from src.telegram_bot.calendar_write import CalendarJournal


def init_intents(path):
    CalendarJournal(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS coach_calendar_edit_intents (
            operation TEXT PRIMARY KEY, athlete TEXT NOT NULL,
            previous_payload TEXT NOT NULL, expected_payload TEXT,
            remote_id TEXT NOT NULL)''')


def reserve_edit(path, athlete, current, expected):
    """Atomically store the new payload (or deletion) before sending."""
    init_intents(path)
    previous = json.dumps(current['payload'])
    target = json.dumps(expected) if expected is not None else None
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        n = db.execute('UPDATE coach_calendar_attempts SET state=? WHERE operation=? AND athlete=? AND state=? AND payload=? AND remote_id=?',
                       ('edit_uncertain', current['operation'], athlete, 'created', previous, str(current['remote_id']))).rowcount
        if n != 1:
            raise ValueError('Concurrent operation')
        db.execute('INSERT INTO coach_calendar_edit_intents VALUES (?,?,?,?,?)',
                   (current['operation'], athlete, previous, target, str(current['remote_id'])))


def finish_edit(path, athlete, operation, expected):
    """Compare the durable intent before committing the verified result."""
    target = json.dumps(expected) if expected is not None else None
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT previous_payload,expected_payload,remote_id FROM coach_calendar_edit_intents WHERE operation=? AND athlete=?', (operation, athlete)).fetchone()
        if row is None:
            raise ValueError('Missing edit intent')
        previous, stored, remote = row
        if stored != target:
            raise ValueError('Edit intent changed')
        n = db.execute('UPDATE coach_calendar_attempts SET state=?,payload=? WHERE operation=? AND athlete=? AND state=? AND payload=? AND remote_id=?',
                       ('deleted' if expected is None else 'created', previous if expected is None else target, operation, athlete, 'edit_uncertain', previous, remote)).rowcount
        if n != 1:
            raise ValueError('Attempt changed')
        db.execute('DELETE FROM coach_calendar_edit_intents WHERE operation=? AND athlete=?', (operation, athlete))


def exact_event(event, payload):
    # Allow transport-only normalization, not changes to workout or ownership.
    if not isinstance(event,dict) or type(event.get('id')) is not int or event['id']<=0:
        return False
    if any(event.get(k) for k in ('paired_activity_id','activity_id','completed','locked')):
        return False
    for k,v in payload.items():
        actual=event.get(k)
        if k=='description' and isinstance(actual,str) and isinstance(v,str):
            if actual.replace('\r\n','\n').strip()!=v.replace('\r\n','\n').strip(): return False
        elif k=='start_date_local' and isinstance(actual,str) and isinstance(v,str):
            from datetime import datetime
            try:
                if datetime.fromisoformat(actual)!=datetime.fromisoformat(v): return False
            except ValueError: return False
        elif actual!=v: return False
    return True


def reconcile(path, athlete, read, fetch_by_id):
    """Resolve only positive exact matches or an authoritative missing-id response.

    fetch_by_id returns None only for a verified HTTP 404. Any other error
    propagates; no local state is changed for ambiguous results.
    """
    init_intents(path)
    with closing(sqlite3.connect(path)) as db:
        attempts = db.execute('SELECT operation,day,payload,state,remote_id FROM coach_calendar_attempts WHERE athlete=? AND state IN (?,?) ORDER BY day', (athlete,'uncertain','edit_uncertain')).fetchall()
    results = []
    for op, raw_day, raw_payload, state, remote in attempts:
        day = date.fromisoformat(raw_day)
        status = 'unresolved'
        try:
            if state == 'uncertain':
                payload = json.loads(raw_payload)
                rows = read(athlete, day, 1)
                if not isinstance(rows, list) or any(not isinstance(r,dict) for r in rows):
                    raise ValueError('Invalid calendar response')
                matches = [r for r in rows if r.get('external_id') == op]
                if len(matches) == 1 and exact_event(matches[0], payload):
                    with closing(sqlite3.connect(path)) as db, db:
                        n = db.execute('UPDATE coach_calendar_attempts SET state=?,remote_id=? WHERE athlete=? AND operation=? AND state=? AND payload=? AND remote_id IS NULL', ('created',str(matches[0]['id']),athlete,op,'uncertain',raw_payload)).rowcount
                    if n == 1:
                        status = 'created_verified'
            else:
                with closing(sqlite3.connect(path)) as db:
                    intent = db.execute('SELECT previous_payload,expected_payload,remote_id FROM coach_calendar_edit_intents WHERE operation=? AND athlete=?', (op,athlete)).fetchone()
                if intent is not None and intent[0] == raw_payload and intent[2] == remote:
                    expected = json.loads(intent[1]) if intent[1] is not None else None
                    event = fetch_by_id(athlete, int(remote))
                    if expected is None and event is None:
                        finish_edit(path, athlete, op, None)
                        status = 'deleted_verified'
                    elif expected is not None and exact_event(event, expected) and event['id'] == int(remote):
                        finish_edit(path, athlete, op, expected)
                        status = 'edited_verified'
        except Exception:
            # Errors are never exposed with URLs, credentials or response payloads.
            status = 'check_failed'
        results.append({'date': raw_day, 'status': status})
    return results


def fetch_event(athlete, remote_id):
    import requests
    from src.athletes.athlete_manager import get_registered_athlete_data
    from src.athletes.credentials import get_api_key
    from src.integrations.intervals_api import BASE_URL
    if type(remote_id) is not int or remote_id <= 0:
        raise ValueError('Invalid event ID')
    get_registered_athlete_data(athlete)
    key = get_api_key(athlete, 'intervals')
    if not isinstance(key,str) or not key.strip():
        raise ValueError('Missing key')
    response = requests.get(BASE_URL+f'/athlete/0/events/{remote_id}', auth=('API_KEY',key), timeout=30, allow_redirects=False)
    if response.status_code == 404:
        return None
    if not 200 <= response.status_code < 300:
        raise ValueError('Event lookup failed')
    event = response.json()
    if not isinstance(event,dict) or event.get('id') != remote_id:
        raise ValueError('Invalid event response')
    return event


def reconcile_registered(athlete):
    from src.athletes.credentials import DATABASE_PATH, initialize_database
    from src.integrations.intervals_calendar import read_calendar
    initialize_database()
    return reconcile(DATABASE_PATH, athlete, read_calendar, fetch_event)


def render_results(results):
    labels = {'unresolved':'не определено; повторная запись заблокирована', 'check_failed':'проверка недоступна; повторная запись заблокирована', 'created_verified':'создание подтверждено', 'edited_verified':'изменение подтверждено', 'deleted_verified':'удаление подтверждено'}
    return ('Нет неопределённых операций.' if not results else
            '\n'.join(f"{row['date']}: {labels[row['status']]}" for row in results))
