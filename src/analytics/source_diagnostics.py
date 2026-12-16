"""Read-only, deterministic availability checks for the registered Intervals profile."""
from datetime import date, timedelta
from math import isfinite
from src.athletes.athlete_manager import get_registered_athlete_data
from src.athletes.credentials import get_api_key
from src.integrations import intervals_api
from src.athletes.activity_matching import normalize_activity_type


def number(value, *, zero=False):
    return type(value) in (int, float) and isfinite(value) and (value >= 0 if zero else value > 0)


def day(value):
    try:
        return date.fromisoformat(value[:10]) if isinstance(value, str) else None
    except ValueError:
        return None


def recent(rows, fields, today):
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('Invalid data response')
    result = []
    for row in rows:
        d = next((v for field in fields if (v := day(row.get(field))) is not None), None)
        if d is not None and today - timedelta(days=29) <= d <= today:
            result.append((d, row))
    return result


def check_values(rows, field, today, *, zero=False, ignore=None):
    dates = [d for d, r in rows if number(r.get(field), zero=zero) and not (ignore and r.get(ignore))]
    latest = max(dates, default=None)
    return {'count': len(dates), 'latest': latest.isoformat() if latest else None,
            'status': 'missing' if latest is None else 'stale' if (today-latest).days > 7 else 'available'}


def valid_zones(values):
    return isinstance(values, list) and bool(values) and all(number(v) for v in values) and all(a < b for a,b in zip(values, values[1:]))


def evaluate_sources(profile, activities, wellness, *, today=None):
    today = today or date.today()
    rides = [(d,r) for d,r in recent(activities, ('start_date_local','start_date'), today)
             if normalize_activity_type(r.get('type')) == 'cycling' and not r.get('_note')]
    records = recent(wellness, ('id',), today)
    metrics = {name: check_values(rides, field, today, zero=zero, ignore=ignore) for name,field,zero,ignore in (
        ('power','icu_average_watts',False,'icu_ignore_power'), ('heart_rate','average_heartrate',False,'icu_ignore_hr'),
        ('cadence','average_cadence',False,None), ('load','icu_training_load',True,None))}
    metrics.update({name: check_values(records, field, today) for name,field in (
        ('hrv','hrv'),('sleep','sleepSecs'),('resting_hr','restingHR'))})
    platforms = set()
    for _,r in rides:
        for field in ('source','device_name'):
            value = r.get(field)
            if isinstance(value,str):
                folded = value.casefold()
                for name in ('Zwift','MyWhoosh','ROUVY','Garmin','Wahoo','COROS','Polar','Suunto'):
                    if name.casefold() in folded:
                        platforms.add(name)
    ftp = number(profile.get('ftp'))
    power_zones = ftp and valid_zones(profile.get('power_zones'))
    hr_zones = valid_zones(profile.get('hr_zones'))
    latest = max((d for d,_ in rides), default=None)
    # Data availability, not physiological readiness or connection status.
    full = latest is not None and (today-latest).days <= 7 and all(metrics[k]['status']=='available' for k in ('power','heart_rate','hrv','sleep','resting_hr')) and power_zones
    return {'ride_count':len(rides), 'latest_ride':latest.isoformat() if latest else None,
            'metrics':metrics,'ftp':ftp,'power_zones':power_zones,'hr_zones':hr_zones,
            'platforms':sorted(platforms), 'status':'ready' if full else 'partial' if rides else 'insufficient'}


def diagnose_registered_sources(athlete_id):
    profile = get_registered_athlete_data(athlete_id)  # checks remote identity
    key = get_api_key(athlete_id, 'intervals')
    if not isinstance(key,str) or not key.strip():
        raise ValueError('Missing registered key')
    activities = intervals_api.get_activities(days=30, api_key=key)
    wellness = intervals_api.get_wellness(days=30, api_key=key)
    return evaluate_sources(profile, activities, wellness)
