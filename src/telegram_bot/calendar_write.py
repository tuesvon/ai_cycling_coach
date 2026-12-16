"""Conservative calendar creation: durable at-most-once attempt, no automatic retry."""
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import date


def payload_for_segments(day, segments, zones):
    from src.telegram_bot.workout_templates import valid_zone
    if type(day) is not date or day < date.today():
        raise ValueError('Only today or future dates are supported')
    if not segments or not 10 <= sum(m for m, _ in segments) <= 240:
        raise ValueError('Invalid workout')
    lines = []
    for minutes, number in segments:
        zone = valid_zone(zones, number)
        if type(minutes) is not int or minutes <= 0 or zone is None:
            raise ValueError('Missing power target')
        watts = (zone['min_watts'] + zone['max_watts']) // 2
        lines.append(f'- {minutes}m {watts}w')
    return {'category': 'WORKOUT', 'type': 'Ride', 'name': 'AI Cycling Coach',
            'start_date_local': day.isoformat() + 'T00:00:00',
            'description': '\n'.join(lines)}


def preview(athlete_id, decision, minutes, day):
    from src.athletes.athlete_manager import get_normalized_athlete_profile, get_athlete_capabilities
    from src.assistant.coach import build_power_zones_watts
    from src.telegram_bot.workout_templates import build_workout
    if decision['today']['intensity'] not in ('easy', 'recovery'):
        raise ValueError('Future intensive workouts require a fresh assessment')
    profile = get_normalized_athlete_profile(athlete_id)
    if not get_athlete_capabilities(athlete_id).get('power_measurement_available'):
        raise ValueError('No power measurement')
    zones = build_power_zones_watts(profile)
    return payload_for_segments(day, build_workout(decision, minutes, zones), zones)


class CalendarJournal:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS coach_calendar_attempts (
                operation TEXT PRIMARY KEY, athlete TEXT NOT NULL, day TEXT NOT NULL,
                payload TEXT NOT NULL, state TEXT NOT NULL, remote_id TEXT,
                UNIQUE(athlete, day))''')
            db.execute('''CREATE TABLE IF NOT EXISTS coach_calendar_plan_links (
                operation TEXT PRIMARY KEY, athlete TEXT NOT NULL, workout_id INTEGER NOT NULL UNIQUE)''')

    def create(self, athlete, payload, read, send, *, workout_id=None):
        if set(payload) != {'category', 'type', 'name', 'start_date_local', 'description'} or payload['category'] != 'WORKOUT' or payload['type'] != 'Ride' or payload['name'] != 'AI Cycling Coach':
            raise ValueError('Invalid payload')
        day = date.fromisoformat(payload['start_date_local'][:10])
        if payload['start_date_local'] != day.isoformat() + 'T00:00:00':
            raise ValueError('Invalid date format')
        import re
        steps = [re.fullmatch(r'- ([1-9][0-9]*)m ([1-9][0-9]*)w', line) for line in payload['description'].splitlines()]
        if not steps or not all(steps) or not 10 <= sum(int(m.group(1)) for m in steps) <= 240:
            raise ValueError('Invalid workout steps')
        if day < date.today():
            raise ValueError('Only today or future dates')
        # Any existing event is a conflict, including races and manual workouts.
        rows=read(athlete,day,1)
        if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
            raise ValueError('Invalid calendar response')
        if rows:
            raise ValueError('Calendar date is occupied')
        operation = 'ai-coach-' + uuid.uuid4().hex
        body = dict(payload, external_id=operation)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO coach_calendar_attempts VALUES (?,?,?,?,?,NULL)',
                       (operation, athlete, day.isoformat(), json.dumps(body), 'uncertain'))
            if workout_id is not None:
                if type(workout_id) is not int or workout_id<=0: raise ValueError('Invalid plan workout')
                db.execute('INSERT INTO coach_calendar_plan_links VALUES (?,?,?)',(operation,athlete,workout_id))
        # The durable reservation precedes the request. No automatic retry even on crash.
        response = send(athlete, body)
        # A POST may return a single event or a one-element array. On an
        # incomplete response, reconcile by unique marker and exact payload.
        from src.telegram_bot.calendar_recovery import exact_event
        candidate = response[0] if isinstance(response,list) and len(response)==1 else response
        if not exact_event(candidate,body):
            rows=read(athlete,day,1)
            if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
                raise ValueError('Unverified remote result')
            matches=[r for r in rows if r.get('external_id')==operation]
            if len(matches)!=1 or not exact_event(matches[0],body):
                raise ValueError('Unverified remote result')
            candidate=matches[0]
        response=candidate
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE coach_calendar_attempts SET state=?, remote_id=? WHERE operation=?',
                       ('created', str(response['id']), operation))
        return response['id']


def send_event(athlete, payload):
    import requests
    from src.athletes.athlete_manager import get_registered_athlete_data
    from src.athletes.credentials import get_api_key
    from src.integrations.intervals_api import BASE_URL
    get_registered_athlete_data(athlete)
    key = get_api_key(athlete, 'intervals')
    if not isinstance(key, str) or not key.strip():
        raise ValueError('Missing registered key')
    response = requests.post(BASE_URL + '/athlete/0/events/bulk', auth=('API_KEY', key),
                             json=[payload], timeout=30, allow_redirects=False)
    if not 200 <= response.status_code < 300:
        import logging
        logging.getLogger('coach.acceptance').warning('calendar_create HTTP %d',response.status_code)
        raise ValueError('Calendar request failed')
    try: return response.json()
    except ValueError: return None


def confirm(athlete, payload, *, workout_id=None):
    from src.athletes.credentials import DATABASE_PATH, initialize_database
    from src.integrations.intervals_calendar import read_calendar
    initialize_database()
    day=date.fromisoformat(payload['start_date_local'][:10])
    if day==date.today():
        from src.telegram_bot.weekly_plan_creation import external_context
        context=external_context(athlete,day)
        if day.isoformat() in set(context['completed']) | set(context['occupied']):
            raise ValueError('Today already contains an activity or event')
    return CalendarJournal(DATABASE_PATH).create(athlete, payload, read_calendar, send_event, workout_id=workout_id)
