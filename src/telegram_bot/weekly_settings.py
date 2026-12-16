"""Conservative weekly adaptation and device settings for authorized profiles."""
from datetime import date, timedelta, datetime, timezone
from contextlib import closing
import json
import sqlite3


def parse_devices(text):
    parts = text.casefold().split()
    if len(parts) != 4 or parts[0] not in ('none','unknown','pedals','crank','spider','trainer') or any(x not in ('0','1') for x in parts[1:]):
        raise ValueError('Invalid devices')
    return dict(power_measurement_available=parts[0]!='none',
                power_source=None if parts[0] in ('none','unknown') else parts[0],
                has_indoor_trainer=parts[1]=='1', has_heart_rate_monitor=parts[2]=='1',
                has_cadence_sensor=parts[3]=='1')


def current_plan(athlete_id):
    from src.athletes import training_plan_manager as manager
    manager.initialize_training_plans_table()
    monday = date.today()-timedelta(days=date.today().weekday())
    with closing(sqlite3.connect(manager.DATABASE_PATH)) as db:
        row=db.execute('SELECT id FROM weekly_training_plans WHERE athlete_id=? AND week_start=? AND status=?', (athlete_id,monday.isoformat(),'active')).fetchone()
    return manager.get_weekly_plan(row[0]) if row else None


def conservative_changes(plan, prefs, decision, today):
    """Only shorten or replace with rest; never move, intensify or catch up."""
    from src.athletes.training_preferences_manager import WEEKDAYS
    changes=[]
    for row in plan['workouts']:
        day=date.fromisoformat(row['workout_date'])
        if day<today or row['status']!='planned': continue
        old=row['current_workout']; minutes=old.get('duration_minutes')
        if old.get('type','').casefold()=='rest' or type(minutes) is not int or minutes<=0: continue
        cap=(prefs or {}).get('availability',{}).get(WEEKDAYS[day.weekday()])
        reason='Ограничение доступного времени'
        if day==today and decision.get('today',{}).get('decision')=='rest':
            cap=0; reason='Сегодня рекомендован отдых'
        if type(cap) is not int or cap<0 or cap>=minutes: continue
        # Shortening structured intervals without a validated template is unsafe.
        new={'date':day.isoformat(),'type':'rest','duration_minutes':None,'power_zone':None,'power_range_watts':None,'purpose':reason}
        if cap>=10 and str(old.get('type','')).casefold() in ('endurance','active recovery') and not any(k in old for k in ('steps','intervals','segments','description','workout','structure')):
            new=dict(old,duration_minutes=cap)
        changes.append({'workout_id':row['id'],'expected':row,'new_workout':new,'change_reason':reason,'impact_on_goal':'Снижение запланированной нагрузки; пропущенное не переносится.'})
    return changes


def preview_week(athlete_id):
    from src.athletes.training_preferences_manager import get_training_preferences
    from src.telegram_bot.coach_features import today_decision
    plan=current_plan(athlete_id)
    if not plan: return None
    prefs=get_training_preferences(athlete_id)
    changes=conservative_changes(plan,prefs,today_decision(athlete_id),date.today())
    from src.telegram_bot.weekly_plan_creation import external_context
    context=external_context(athlete_id,date.today())
    from src.telegram_bot.weekly_calendar_sync import owned_plan_dates
    protected=(set(context['occupied'])-owned_plan_dates(athlete_id,plan,context)) | set(context['completed'])
    changes=[c for c in changes if c['new_workout']['date'] not in protected]
    return {'plan_id':plan['id'],'changes':changes,'preferences':prefs,'external_context':context}


def confirm_week(athlete_id, proposal):
    if 'external_context' in proposal:
        from src.telegram_bot.weekly_plan_creation import external_context
        context=external_context(athlete_id,date.today())
        if context!=proposal['external_context']:
            raise ValueError('External calendar changed')
        from src.telegram_bot.weekly_calendar_sync import owned_plan_dates
        plan=current_plan(athlete_id)
        if not plan: raise ValueError('No plan')
        protected=(set(context['occupied'])-owned_plan_dates(athlete_id,plan,context)) | set(context['completed'])
        if any(c['new_workout']['date'] in protected for c in proposal['changes']):
            raise ValueError('Protected external date')
    from src.athletes import training_plan_manager as manager
    from src.athletes.training_preferences_manager import get_training_preferences
    if get_training_preferences(athlete_id)!=proposal['preferences']: raise ValueError('Preferences changed')
    manager.initialize_workout_revisions_table()
    now=datetime.now(timezone.utc).isoformat(); today=date.today().isoformat()
    with closing(sqlite3.connect(manager.DATABASE_PATH)) as db, db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN IMMEDIATE')
        plan=db.execute('SELECT * FROM weekly_training_plans WHERE id=? AND athlete_id=? AND status=?',(proposal['plan_id'],athlete_id,'active')).fetchone()
        if plan is None or plan['week_start']!=(date.today()-timedelta(days=date.today().weekday())).isoformat(): raise ValueError('Plan changed')
        changes=proposal['changes']; seen=set()
        for change in changes:
            wid=change['workout_id']; expected=change['expected']; new=change['new_workout']
            row=db.execute('SELECT * FROM planned_workouts WHERE id=? AND weekly_plan_id=?',(wid,plan['id'])).fetchone()
            if row is None or wid in seen or row['status']!='planned' or row['workout_date']<today: raise ValueError('Workout unavailable')
            seen.add(wid)
            if row['updated_at']!=expected['updated_at'] or json.loads(row['current_workout'])!=expected['current_workout'] or row['workout_date']!=new['date']: raise ValueError('Workout changed')
            old=json.loads(row['current_workout']); old_minutes=old.get('duration_minutes'); new_minutes=new.get('duration_minutes')
            if type(old_minutes) is not int or old_minutes<=0: raise ValueError('Invalid original')
            if new['type']=='rest':
                if any(new.get(k) is not None for k in ('duration_minutes','power_zone','power_range_watts')): raise ValueError('Invalid rest')
            elif type(new_minutes) is not int or not 10<=new_minutes<old_minutes or new!=dict(old,duration_minutes=new_minutes): raise ValueError('Unsafe change')
            encoded=json.dumps(new,ensure_ascii=False)
            db.execute('INSERT INTO workout_revisions (workout_id,previous_workout,new_workout,change_reason,impact_on_goal,created_at) VALUES (?,?,?,?,?,?)',(wid,row['current_workout'],encoded,change['change_reason'],change['impact_on_goal'],now))
            db.execute('UPDATE planned_workouts SET current_workout=?,change_reason=?,updated_at=? WHERE id=?',(encoded,change['change_reason'],now,wid))
    return len(changes)
