"""Explicit, conservative synchronization of locally planned workouts.

Only events created through this route are linked to plan rows. No inference of
ownership by name/date. Each mutation has its own existing durable journal entry.
A partial failure stops the sequence; no automatic repeat or rollback of remote data.
"""
from datetime import date
import json
import re
import sqlite3
from contextlib import closing
from src.telegram_bot.calendar_write import CalendarJournal
from src.telegram_bot.calendar_recovery import exact_event


def links(path, athlete):
    CalendarJournal(path)
    with closing(sqlite3.connect(path)) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute('''SELECT a.operation,a.day,a.payload,a.state,a.remote_id,l.workout_id
            FROM coach_calendar_attempts a LEFT JOIN coach_calendar_plan_links l
            ON a.operation=l.operation AND a.athlete=l.athlete WHERE a.athlete=?''',(athlete,)).fetchall()
    return {r['day']:dict(r,payload=json.loads(r['payload'])) for r in rows}


def events_on(context, day):
    # Conservative on multi-day events, including any overlapping end date.
    return [r for r in context['events'] if r['start_date_local'][:10]<=day<=(r.get('end_date_local') or r['start_date_local'])[:10]]


def eligible_link(row, link, context):
    day=row['workout_date']
    if not link or link['workout_id']!=row['id'] or link['state']!='created' or day in context['completed']:
        return False
    matches=events_on(context,day)
    return len(matches)==1 and str(matches[0].get('id'))==link['remote_id'] and exact_event(matches[0],link['payload'])


def owned_plan_dates(athlete, plan, context):
    from src.athletes.credentials import DATABASE_PATH
    attempts=links(DATABASE_PATH,athlete)
    return {r['workout_date'] for r in plan['workouts'] if eligible_link(r,attempts.get(r['workout_date']),context)}


def desired_payload(row):
    item=row['current_workout']; description=item.get('calendar_description')
    if item.get('type') not in ('Endurance','Active Recovery') or not isinstance(description,str): return None
    steps=[re.fullmatch(r'- ([1-9][0-9]*)m ([1-9][0-9]*)w',line) for line in description.splitlines()]
    if not steps or not all(steps) or not 10<=sum(int(m.group(1)) for m in steps)<=240: return None
    if sum(int(m.group(1)) for m in steps)!=item.get('duration_minutes'): return None
    return {'category':'WORKOUT','type':'Ride','name':'AI Cycling Coach','start_date_local':row['workout_date']+'T00:00:00','description':description}


def build_sync(plan,context,attempts,today):
    from src.telegram_bot.calendar_edit import edit_description
    actions=[]; blocked=[]
    for row in plan['workouts']:
        day=row['workout_date']; wid=row['id']; item=row['current_workout']; link=attempts.get(day)
        if day<today.isoformat() or row['status']!='planned' or day in context['completed']: continue
        payload=desired_payload(row)
        if link:
            if not eligible_link(row,link,context):
                if link['workout_id']==wid and link['state']=='deleted' and item.get('type')=='rest': continue
                if payload or link['workout_id']==wid: blocked.append(day)
                continue
            if item.get('type')=='rest': actions.append({'day':day,'id':wid,'kind':'delete','payload':None}); continue
            if payload is None: blocked.append(day); continue
            old=link['payload']
            if old['description']==payload['description']: continue
            try:
                expected=edit_description(old,item['duration_minutes'])
            except ValueError:
                blocked.append(day); continue
            if expected!=payload['description']: blocked.append(day); continue
            actions.append({'day':day,'id':wid,'kind':'edit','minutes':item['duration_minutes'],'payload':payload})
        elif payload:
            if day in context['occupied']: blocked.append(day); continue
            actions.append({'day':day,'id':wid,'kind':'create','payload':payload})
    return {'actions':actions,'blocked':blocked}


def preview_sync(athlete):
    from src.athletes.credentials import DATABASE_PATH
    from src.telegram_bot.weekly_settings import current_plan
    from src.telegram_bot.weekly_plan_creation import external_context
    plan=current_plan(athlete)
    if plan is None: return None
    context=external_context(athlete,date.today())
    result=build_sync(plan,context,links(DATABASE_PATH,athlete),date.today())
    return dict(result,plan=plan,context=context,today=date.today().isoformat())


def confirm_sync(athlete,proposal):
    from src.telegram_bot.calendar_write import confirm
    from src.telegram_bot.calendar_edit import preview_edit,confirm_edit
    from src.telegram_bot.acceptance_utils import diagnostic
    if preview_sync(athlete)!=proposal: raise ValueError('Sync preview stale')
    done=0
    for action in proposal['actions']:
        try:
            if action['kind']=='create': confirm(athlete,action['payload'],workout_id=action['id'])
            else:
                day=date.fromisoformat(action['day']); expected=preview_edit(athlete,day)
                # Revalidate mapping immediately before editing. The operation must
                # still be the same one linked to this local plan row.
                from src.athletes.credentials import DATABASE_PATH
                link=links(DATABASE_PATH,athlete).get(action['day'])
                if not link or link['workout_id']!=action['id'] or link['operation']!=expected['operation']:
                    raise ValueError('Plan link changed')
                confirm_edit(athlete,day,expected,action.get('minutes'))
        except Exception as exc:
            diagnostic(exc,'weekly_sync')
            return {'done':done,'stopped':action['day']}
        done+=1
    return {'done':done,'stopped':None}
