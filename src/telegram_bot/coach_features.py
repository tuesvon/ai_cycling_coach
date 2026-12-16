"""Adapters to existing analytics. No raw payloads or credentials in replies."""
from datetime import date, timedelta
from src.telegram_bot.presentation import display_report


def workout_reports(athlete_id):
    from src.assistant.workout_coach import analyze_registered_athlete_with_gemma
    result=analyze_registered_athlete_with_gemma(athlete_id,report_mode='hybrid')
    if result.get('status') not in ('ok','insufficient_data'):
        raise ValueError('Report unavailable')
    source={'hybrid':'Гибридный отчёт','hybrid_repaired':'Гибридный отчёт после проверки',
            'deterministic_fallback':'Автоматический отчёт Python; ответ модели не принят',
            'deterministic_unavailable':'Данных недостаточно для анализа'}.get(result.get('report_source'))
    if source is None: raise ValueError('Unknown report source')
    def render(key):
        text=result.get(key)
        if not isinstance(text,str) or not text.strip(): raise ValueError('Empty report')
        return source+'\n\n'+display_report(text)
    return render('compact_report'),render('coach_report')


def value(v, unit=''):
    return 'нет данных' if v is None else f'{v}{unit}'


def recovery(athlete_id):
    from src.analytics.athlete_analysis import get_registered_athlete_analysis
    data=get_registered_athlete_analysis(athlete_id)
    r=data['recovery']['7_days']; s=r.get('latest_sleep') or {}; w=r.get('latest_recovery') or {}
    lines=['❤️ Восстановление', 'Последняя запись: '+value(w.get('date') or s.get('date')),
           'Сон: '+value(s.get('sleep_hours'),' ч'),'HRV: '+value(w.get('hrv'),' мс'),
           'Пульс покоя: '+value(w.get('resting_hr'),' уд/мин'),
           'Средний сон за 7 дней: '+value(r.get('average_sleep_hours'),' ч')]
    signals=data['readiness']['signals']
    for k,title in [('sleep','Сон'),('hrv','HRV'),('resting_hr','Пульс покоя')]:
        signal=signals[k]; missing= (k=='sleep' and s.get('sleep_hours') is None and s.get('sleep_score') is None) or (k=='hrv' and w.get('hrv') is None) or (k=='resting_hr' and w.get('resting_hr') is None)
        lines.append(title+': '+('нет достаточных данных' if missing else {'attention':'требует внимания','normal':'без отмеченных отклонений','unknown':'недостаточно данных'}.get(signal.get('status'),'недостаточно данных')))
        if not missing: lines.extend(signal.get('issues',[]))
    lines.append('Отсутствие сигнала не доказывает полноценное восстановление.')
    return display_report('\n'.join(lines))


def form(athlete_id):
    from src.analytics.athlete_status import get_registered_athlete_status
    data=get_registered_athlete_status(athlete_id)
    lines=['📈 Тренировочная форма — объём и нагрузка']
    for n in (7,30):
        m=data['training_load'][f'{n}_days']['by_type']['cycling']
        lines.append(f'{n} дней: {value(m.get("activities_count"))} тренировок, {value(m.get("total_duration_hours")," ч")}')
        lines.append('Нагрузка: '+(value(m.get('total_tss')) if m.get('tss_activities_count') else 'нет данных')+'; записей с нагрузкой: '+value(m.get('tss_activities_count')))
    lines.append('Объём и нагрузка сами по себе не доказывают изменение физической формы.')
    return '\n'.join(lines)


def today_decision(athlete_id):
    from src.assistant.training_planner import get_training_decision
    return get_training_decision(athlete_id)


def decision_text(data):
    t=data['today']; lines=['🚴 Тренировка сегодня','Решение: '+('отдых' if t['decision']=='rest' else 'тренировка'),t['reason']]
    for label,row in zip(('Завтра','Послезавтра'),data['next_days']):
        lines.extend([label+': '+row['recommendation'], 'Длительность: '+value(row.get('duration_minutes'),' мин'), 'Условия: '+row['conditions']])
        if row.get('power_range_watts'): lines.append('Мощность: '+row['power_range_watts']+' Вт')
    return '\n'.join(lines)


def workout_for_time(athlete_id, decision, minutes):
    from src.athletes.athlete_manager import get_normalized_athlete_profile, get_athlete_capabilities
    from src.assistant.coach import build_power_zones_watts
    from src.telegram_bot.workout_templates import render_workout
    if type(minutes) is not int or not 10 <= minutes <= 240:
        raise ValueError('Invalid duration')
    if decision['today']['decision'] != 'training':
        raise ValueError('Rest decision')
    profile = get_normalized_athlete_profile(athlete_id)
    caps = get_athlete_capabilities(athlete_id)
    zones = build_power_zones_watts(profile) if caps.get('power_measurement_available') else []
    from src.telegram_bot.heart_rate_targets import easy_hr_guidance
    result = render_workout(decision, minutes, zones)
    return result.replace("ЧСС: конкретный целевой диапазон не рассчитан.", easy_hr_guidance(decision, profile, caps))


def goals(athlete_id):
    from src.athletes.training_goal_manager import get_active_training_goals
    rows=get_active_training_goals(athlete_id)
    return '🎯 Мои цели\n\n'+('\n'.join(f"{r['event_name']} — {r['event_date']} ({r['event_type']})" for r in rows) or 'Активных целей нет.')


def future_goals(athlete_id):
    from src.athletes.training_goal_manager import get_active_training_goals
    return [r for r in get_active_training_goals(athlete_id) if r['event_date'] > date.today().isoformat()]


def periodization(athlete_id, goal_id=None):
    from src.athletes.training_goal_manager import get_active_training_goals
    from src.athletes.training_preferences_manager import get_training_preferences
    from src.analytics.athlete_analysis import get_registered_athlete_analysis
    from src.assistant.coach import build_coach_context
    from src.assistant.periodization_planner import build_periodization_context,generate_periodization
    active=future_goals(athlete_id)
    if goal_id is not None:
        active=[r for r in active if r['id']==goal_id]
    if len(active)!=1: return 'Выбери доступную активную будущую цель для периодизации.'
    prefs=get_training_preferences(athlete_id)
    from src.telegram_bot.weekly_plan_creation import complete_availability
    if not complete_availability(prefs): return 'Сначала сохрани расписание всех семи дней в настройках доступного времени.'
    context=build_periodization_context(active[0],prefs,build_coach_context(get_registered_athlete_analysis(athlete_id)))
    result=generate_periodization(context)
    lines=['Долгосрочный план (предложение, без сохранения)',result['explanation']]
    for block in result['blocks']:
        lines.append(f"{block['start_date']} — {block['end_date']}: {block['phase']}")
        for k in ('purpose','focus','description','weekly_hours','reason'):
            if block.get(k) is not None: lines.append(str(block[k]))
    return display_report('\n'.join(lines))


def calendar_text(athlete_id):
    from src.integrations.intervals_calendar import read_calendar
    rows=read_calendar(athlete_id)
    lines=['📅 Календарь Intervals.icu — ближайшие 7 дней']
    for r in sorted(rows,key=lambda x:str(x.get('start_date_local',''))):
        lines.append(f"{str(r.get('start_date_local') or '')[:10]} — {r.get('name') or r.get('category') or 'Событие'}")
    if not rows: lines.append('Событий нет.')
    lines.append('Создание лёгкой тренировки на сегодня — через предварительный просмотр и подтверждение. Изменение и удаление собственных событий на сегодня или в будущем — через подтверждение.')
    return display_report('\n'.join(lines))


def answer_question(athlete_id, question):
    from src.assistant.coach import ask_coach
    reply=ask_coach(athlete_id,question)
    if not isinstance(reply,str) or not reply.strip(): raise ValueError('Empty answer')
    return 'Ответ модели (свободный текст, не прошёл числовую валидацию гибридного отчёта):\n\n'+reply
