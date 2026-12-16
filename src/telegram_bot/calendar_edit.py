"""Conservative edits of journal-owned future events; fail closed on ambiguity."""
import json
import sqlite3
from contextlib import closing
from datetime import date

from src.telegram_bot.calendar_write import CalendarJournal
from src.telegram_bot.calendar_recovery import reserve_edit, finish_edit, exact_event


def owned_event(path, athlete, day, read):
    if type(day) is not date or day < date.today():
        raise ValueError('Only today or future dates')
    CalendarJournal(path)
    with closing(sqlite3.connect(path)) as db:
        row = db.execute('SELECT operation,payload,remote_id FROM coach_calendar_attempts WHERE athlete=? AND day=? AND state=?', (athlete,day.isoformat(),'created')).fetchone()
    if row is None:
        raise ValueError('No verified owned event')
    operation, raw, remote_id = row
    payload = json.loads(raw)
    rows = read(athlete, day, 1)
    matches = [r for r in rows if str(r.get('id')) == remote_id]
    if len(matches) != 1:
        raise ValueError('Event missing or ambiguous')
    event = matches[0]
    if not exact_event(event,payload):
        raise ValueError('Event changed or protected')
    return {'operation':operation, 'remote_id':int(remote_id), 'payload':payload, 'snapshot':event}


def edit_description(payload, minutes):
    # Only shorten an existing workout, retaining every block and its target.
    import re
    steps = [re.fullmatch(r'- ([1-9][0-9]*)m ([1-9][0-9]*)w', s) for s in payload['description'].splitlines()]
    if not steps or not all(steps): raise ValueError('Invalid steps')
    old = [int(s.group(1)) for s in steps]
    if type(minutes) is not int or not max(10,len(steps)) <= minutes < sum(old):
        raise ValueError('Only shortening supported')
    durations = old[:]
    while sum(durations) > minutes:
        i = max(range(len(durations)), key=lambda i: durations[i])
        durations[i] -= 1
    return '\n'.join(f'- {m}m {s.group(2)}w' for m,s in zip(durations,steps))


def apply_edit(path, athlete, day, expected, minutes, read, send):
    current = owned_event(path, athlete, day, read)
    if current != expected:
        raise ValueError('Preview stale')
    body = dict(current['payload'])
    if minutes is not None:
        body['description'] = edit_description(body, minutes)
    reserve_edit(path, athlete, current, None if minutes is None else body)
    send(athlete,current['remote_id'],None if minutes is None else body)
    rows = read(athlete,day,1)
    matches = [r for r in rows if r.get('id') == current['remote_id'] or r.get('external_id') == current['operation']]
    if minutes is None:
        if matches: raise ValueError('Deletion not verified')
    elif len(matches)!=1 or matches[0].get('id') != current['remote_id'] or not exact_event(matches[0],body):
        raise ValueError('Update not verified')
    finish_edit(path, athlete, current['operation'], None if minutes is None else body)


def send_edit(athlete, remote_id, body):
    import requests
    from src.athletes.credentials import get_api_key
    from src.integrations.intervals_api import BASE_URL
    from src.athletes.athlete_manager import get_registered_athlete_data
    get_registered_athlete_data(athlete)
    key = get_api_key(athlete,'intervals')
    if not isinstance(key,str) or not key.strip(): raise ValueError('Missing key')
    response = requests.request('DELETE' if body is None else 'PUT', BASE_URL + f'/athlete/0/events/{remote_id}', auth=('API_KEY',key), json=body, timeout=30, allow_redirects=False)
    if not 200 <= response.status_code < 300: raise ValueError('Calendar mutation failed')


def preview_edit(athlete, day):
    from src.athletes.credentials import DATABASE_PATH, initialize_database
    from src.integrations.intervals_calendar import read_calendar
    initialize_database()
    return owned_event(DATABASE_PATH,athlete,day,read_calendar)


def confirm_edit(athlete, day, expected, minutes):
    from src.athletes.credentials import DATABASE_PATH
    from src.integrations.intervals_calendar import read_calendar
    if day==date.today():
        from src.telegram_bot.weekly_plan_creation import external_context
        if day.isoformat() in external_context(athlete,day)['completed']:
            raise ValueError('Today already completed')
    return apply_edit(DATABASE_PATH,athlete,day,expected,minutes,read_calendar,send_edit)
