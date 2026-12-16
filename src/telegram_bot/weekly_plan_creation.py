"""Create a local week from available time and validated near-term coaching advice.

Unassessed days remain explicitly unplanned, not prescribed rest or training.
No external writes. A preview is invalidated on schedule/profile/calendar change.
"""
from datetime import date, timedelta, datetime, timezone
from contextlib import closing
import json
import sqlite3

from src.athletes.training_preferences_manager import WEEKDAYS
from src.telegram_bot.workout_templates import build_workout, valid_zone


def _placeholder(day, status, purpose):
    return {'date':day.isoformat(),'type':'rest' if status=='planned' else 'unplanned',
            'duration_minutes':None,'power_zone':None,'power_range_watts':None,
            'purpose':purpose, 'status':status}


def build_week(today, preferences, decision, zones, occupied, completed):
    if type(today) is not date or not isinstance(preferences,dict) or not isinstance(decision,dict):
        raise ValueError('Missing planning inputs')
    availability = preferences.get('availability',{})
    if set(availability) != set(WEEKDAYS) or any(type(v) is not int or not 0<=v<=240 for v in availability.values()):
        raise ValueError('Set complete weekly availability first')
    monday = today-timedelta(days=today.weekday())
    next_days = decision.get('next_days')
    if not isinstance(next_days,list) or len(next_days)!=2 or not isinstance(decision.get('today'),dict):
        raise ValueError('Missing three-day decision')
    recommendations = [decision['today'], *next_days]
    result=[]
    for i, weekday in enumerate(WEEKDAYS):
        day=monday+timedelta(days=i)
        ds=day.isoformat(); delta=(day-today).days; cap=availability[weekday]
        if ds in completed:
            row=_placeholder(day,'completed','Есть выполненная активность; не назначаем повторно')
        elif day<today:
            row=_placeholder(day,'unplanned','Прошедшая дата; не планируем задним числом')
        elif ds in occupied:
            row=_placeholder(day,'unplanned','Внешнее событие; не перезаписываем')
        elif cap<10:
            row=_placeholder(day,'planned','Нет доступного времени для задания')
        elif delta>2:
            row=_placeholder(day,'unplanned','Нужна новая оценка готовности')
        else:
            rec=recommendations[delta]
            intensity=rec.get('intensity')
            if rec.get('decision')=='rest' or intensity=='rest':
                row=_placeholder(day,'planned','Рекомендован отдых')
            elif (delta==0 and rec.get('decision')!='training') or intensity not in ('easy','recovery'):
                row=_placeholder(day,'unplanned','Нужна отдельная проверка типа/интенсивности')
            else:
                # Never turn the entire availability into a prescription. Cap
                # unquantified easy advice at 30 min; honour shorter advice.
                suggested=rec.get('duration_minutes')
                minutes=min(cap,30 if type(suggested) is not int else suggested)
                number=1 if intensity=='recovery' else 2
                zone=valid_zone(zones,number)
                if minutes<10 or zone is None or not valid_zone(zones,1):
                    row=_placeholder(day,'unplanned','Недостаточно времени или проверенных зон')
                else:
                    segments=build_workout({'today':{'decision':'training','intensity':intensity}},minutes,zones)
                    row={'date':ds,'type':'Active Recovery' if number==1 else 'Endurance',
                         'duration_minutes':minutes,'power_zone':zone.get('name') or f'Z{number}',
                         'power_range_watts':f"{zone['min_watts']}-{zone['max_watts']}",
                         'purpose':'Условное лёгкое задание; переоценить готовность перед выполнением',
                         'status':'planned','intensity':intensity,
                         'segments':segments,
                         'calendar_description':'\n'.join(f"- {m}m {(valid_zone(zones,z)['min_watts']+valid_zone(zones,z)['max_watts'])//2}w" for m,z in segments)}
        result.append(row)
    return result


def external_context(athlete_id, today):
    """Use actual activity dates and all returned calendar events; fail closed on malformed data."""
    from src.athletes.athlete_manager import get_registered_athlete_data, get_athlete
    from src.athletes.credentials import get_api_key
    from src.integrations.intervals_api import get_activities
    from src.integrations.intervals_calendar import read_calendar
    from src.athletes.athlete_manager import get_registered_athlete_activities
    key=get_api_key(athlete_id,'intervals')
    if not isinstance(key,str) or not key.strip(): raise ValueError('Missing key')
    monday=today-timedelta(days=today.weekday())
    rows=read_calendar(athlete_id,monday,7)
    if not isinstance(rows,list): raise ValueError('Invalid calendar response')
    occupied=set()
    for row in rows:
        start=date.fromisoformat(row['start_date_local'][:10])
        end=date.fromisoformat((row.get('end_date_local') or row['start_date_local'])[:10])
        if end<start: raise ValueError('Invalid event range')
        for i in range(7):
            day=monday+timedelta(days=i)
            if start<=day<=end: occupied.add(day.isoformat())
    activities=get_activities(days=8,api_key=key)
    if not isinstance(activities,list): raise ValueError('Invalid activity response')
    completed=set(); paired=set()
    for row in activities:
        if not isinstance(row,dict): raise ValueError('Invalid activity record')
        if row.get('_note'): continue
        raw=row.get('start_date_local')
        if not isinstance(raw,str): raise ValueError('Missing local activity date')
        d=date.fromisoformat(raw[:10]); completed.add(d.isoformat())
        if row.get('paired_event_id') is not None: paired.add(str(row['paired_event_id']))
    source=get_athlete(athlete_id)['data_sources']['training']
    if 'garmin' in [source.get('primary'),*source.get('additional',[])]:
        direct=get_registered_athlete_activities(athlete_id,days=8)
        if not isinstance(direct,list): raise ValueError('Invalid Garmin response')
        for row in direct:
            completed.add(date.fromisoformat(row['startTimeLocal'][:10]).isoformat())
    fields=('id','start_date_local','end_date_local','category','type','name','description','external_id','paired_activity_id','activity_id','completed','locked')
    stable=[{k:r.get(k) for k in fields} for r in rows]
    stable.sort(key=lambda r:json.dumps(r,sort_keys=True,ensure_ascii=False))
    return {'occupied':sorted(occupied),'completed':sorted(completed),'paired':sorted(paired),'events':stable}


def complete_availability(prefs):
    if not isinstance(prefs,dict): return False
    values=prefs.get('availability')
    return isinstance(values,dict) and set(values)==set(WEEKDAYS) and all(type(v) is int and 0<=v<=240 for v in values.values())


def preview_creation(athlete_id):
    from src.athletes.training_preferences_manager import get_training_preferences
    from src.athletes.athlete_manager import get_normalized_athlete_profile,get_athlete_capabilities
    from src.assistant.coach import build_power_zones_watts
    from src.telegram_bot.coach_features import today_decision
    from src.telegram_bot.weekly_settings import current_plan
    today=date.today()
    if current_plan(athlete_id) is not None: raise ValueError('Week already exists')
    prefs=get_training_preferences(athlete_id)
    if not prefs or not complete_availability(prefs): raise ValueError('Weekly availability missing or incomplete')
    profile=get_normalized_athlete_profile(athlete_id); caps=get_athlete_capabilities(athlete_id)
    zones=build_power_zones_watts(profile) if caps.get('power_measurement_available') else []
    context=external_context(athlete_id,today)
    decision=today_decision(athlete_id)
    workouts=build_week(today,prefs,decision,zones,set(context['occupied']),set(context['completed']))
    return {'today':today.isoformat(),'preferences':prefs,'zones':zones,'context':context,'decision':decision,'workouts':workouts}


def persist_creation(path, athlete_id, today, workouts):
    """Insert exactly seven validated dates atomically; duplicate weeks rejected."""
    monday=today-timedelta(days=today.weekday()); now=datetime.now(timezone.utc).isoformat()
    if [r.get('date') for r in workouts] != [(monday+timedelta(days=i)).isoformat() for i in range(7)]:
        raise ValueError('Invalid week dates')
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        pid=db.execute('INSERT INTO weekly_training_plans (athlete_id,week_start,goal_description,created_at) VALUES (?,?,?,?)', (athlete_id,monday.isoformat(),'Условный план; оценка ближайших трёх дней',now)).lastrowid
        for row in workouts:
            status=row['status']
            if status not in ('planned','completed','unplanned'): raise ValueError('Invalid status')
            item={k:v for k,v in row.items() if k!='status'}
            encoded=json.dumps(item,ensure_ascii=False)
            db.execute('INSERT INTO planned_workouts (weekly_plan_id,workout_date,original_workout,current_workout,status,updated_at) VALUES (?,?,?,?,?,?)',(pid,item['date'],encoded,encoded,status,now))
    return pid


def confirm_creation(athlete_id, proposal):
    from src.athletes import training_plan_manager as manager
    from src.athletes.training_preferences_manager import get_training_preferences
    from src.athletes.athlete_manager import get_normalized_athlete_profile,get_athlete_capabilities
    from src.assistant.coach import build_power_zones_watts
    today=date.today()
    if proposal['today']!=today.isoformat() or get_training_preferences(athlete_id)!=proposal['preferences']:
        raise ValueError('Preview stale')
    caps=get_athlete_capabilities(athlete_id); profile=get_normalized_athlete_profile(athlete_id)
    zones=build_power_zones_watts(profile) if caps.get('power_measurement_available') else []
    context=external_context(athlete_id,today)
    if zones!=proposal['zones'] or context!=proposal['context']:
        raise ValueError('Calendar, activities or zones changed')
    workouts=build_week(today,proposal['preferences'],proposal['decision'],zones,set(context['occupied']),set(context['completed']))
    if workouts!=proposal['workouts']: raise ValueError('Preview changed')
    manager.initialize_training_plans_table()
    return persist_creation(manager.DATABASE_PATH,athlete_id,today,workouts)


def render_creation(proposal):
    labels={'planned':'запланировано','completed':'есть активность','unplanned':'не назначено'}
    lines=['Локальный план недели (условный, без записи в Intervals.icu).']
    for row in proposal['workouts']:
        duration=f" — {row['duration_minutes']} мин" if row['duration_minutes'] else ''
        lines.append(f"{row['date']}: {row['type']}{duration} ({labels[row['status']]}) — {row['purpose']}")
    return '\n'.join(lines)
