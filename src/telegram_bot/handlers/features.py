"""Functional Telegram routes, after the release gate and before the legacy menu.
Conversation state is short lived and keyed by the verified Telegram/athlete pair.
"""
import asyncio
import time
from collections import OrderedDict
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from src.telegram_bot import coach_features as service
from src.telegram_bot.identity import resolve_identity, trusted_telegram_id, AccessStatus
from src.telegram_bot.keyboards import (BTN_LAST_WORKOUT, BTN_RECOVERY, BTN_TODAY, BTN_TRAINING_PLAN,
    BTN_TRAINING_FORM, BTN_GOALS, BTN_ASK_COACH, BTN_SETTINGS, BTN_ALL_CONNECTED, BTN_BACK,
    BTN_SETUP_LATER, MAIN_MENU_BUTTONS, build_main_menu, build_guest_menu, build_onboarding_menu)
from src.telegram_bot.text_navigation import resolve_label, normalize, looks_like_secret
from src.telegram_bot.presentation import send_text, display_report
from src.analytics.source_diagnostics import diagnose_registered_sources
from src.telegram_bot.diagnostics_renderer import render_diagnostics
from src.athletes.onboarding_manager import complete_onboarding
from src.telegram_bot.acceptance_utils import (parse_date, parse_minutes, parse_yes_no, schedule_text, diagnostic, DAYS, SOURCES as POWER_CHOICES, SOURCE_LABELS, DEVICE_QUESTIONS)

FULL='📄 Полный отчёт'
RECHECK='🔄 Повторить проверку'
BEGIN='🚀 Начать работу'
PERIOD='📆 Долгосрочный план'
NEW_GOAL='➕ Новая цель'
CONFIRM_GOAL='✅ Сохранить цель'
CANCEL='❌ Отмена'
CAL_PREVIEW='📅 Добавить тренировку в календарь на сегодня'
PREF_CHANGE='✏️ Изменить отдельный день'
PREF_ALL='📝 Заполнить всю неделю'
CAL_CONFIRM='✅ Записать в календарь'
PREFS='⏱ Доступное время на неделю'
PREF_CONFIRM='✅ Сохранить расписание'
CAL_EDIT='✏️ Изменить свою тренировку'
CAL_DELETE='🗑 Удалить свою тренировку'
EDIT_CONFIRM='✅ Подтвердить изменение календаря'
DEVICES="🔧 Датчики и станок"
DEVICE_CONFIRM="✅ Сохранить оборудование"
WEEK="📋 Адаптация недели"
WEEK_CONFIRM="✅ Применить локальный план"
SOURCES="🔌 Источники данных"
SOURCE_ON="Включить прямой Garmin"
SOURCE_OFF="Выключить прямой Garmin"
SOURCE_CONFIRM="✅ Сохранить источники"
CREATE_WEEK="📋 Создать локальную неделю"
CREATE_CONFIRM="✅ Создать план"
RECOVER="🔎 Проверить операции календаря"
SYNC_WEEK="🔄 Синхронизировать локальную неделю"
SYNC_CONFIRM="✅ Подтвердить синхронизацию"
SPECIAL={normalize(x):x for x in (FULL,RECHECK,BEGIN,PERIOD,NEW_GOAL,CONFIRM_GOAL,CANCEL,CAL_PREVIEW,CAL_CONFIRM,PREFS,PREF_CONFIRM,PREF_CHANGE,PREF_ALL,CAL_EDIT,CAL_DELETE,EDIT_CONFIRM,DEVICES,DEVICE_CONFIRM,WEEK,WEEK_CONFIRM,SOURCES,SOURCE_ON,SOURCE_OFF,SOURCE_CONFIRM,CREATE_WEEK,CREATE_CONFIRM,RECOVER,SYNC_WEEK,SYNC_CONFIRM)}
FEATURES={BTN_SETTINGS,BTN_LAST_WORKOUT,BTN_RECOVERY,BTN_TODAY,BTN_TRAINING_PLAN,BTN_TRAINING_FORM,BTN_GOALS,BTN_ASK_COACH,BTN_ALL_CONNECTED,*SPECIAL.values()}


def menu(*buttons):
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=x)] for x in buttons],resize_keyboard=True,is_persistent=True)


class FeatureRoutes:
    def __init__(self, *, capacity=128, ttl=1800):
        self.sessions=OrderedDict()
        self.capacity=capacity; self.ttl=ttl

    def get(self,key):
        item=self.sessions.get(key)
        if item and time.monotonic()-item[0]<self.ttl:
            return item[1]
        self.sessions.pop(key,None)
        return None

    def put(self,key,value):
        self.sessions[key]=(time.monotonic(),value)
        self.sessions.move_to_end(key)
        while len(self.sessions)>self.capacity: self.sessions.popitem(last=False)

    async def work(self,message,fn,*args):
        # Offload synchronous I/O; per-user serialization is handled by middleware.
        await message.answer('⏳ Получаю данные и выполняю проверку…',parse_mode=None)
        try:
            return await asyncio.to_thread(fn,*args)
        except Exception as exc:
            diagnostic(exc, fn.__name__)
            raise

    async def handle(self,message):
        text=getattr(message,'text',None)
        uid=trusted_telegram_id(message)
        if uid is None or not isinstance(text,str): return False
        label=resolve_label(text) or SPECIAL.get(normalize(text))
        # Do not consume commands / known navigation unless this is a feature action.
        if label not in FEATURES and not any(k[0]==uid for k in self.sessions): return False
        identity=await resolve_identity(message)
        if identity.status!=AccessStatus.AUTHORIZED:
            for k in list(self.sessions):
                if k[0]==uid: self.sessions.pop(k,None)
            if label in FEATURES:
                if identity.status==AccessStatus.UNLINKED:
                    await send_text(message,'🔒 Сначала необходимо привязать профиль спортсмена.',build_guest_menu())
                elif identity.status==AccessStatus.UNAVAILABLE:
                    await message.answer('Не удалось проверить доступ. Попробуй /start позже.',parse_mode=None)
                return True
            return False
        key=(uid,identity.athlete_id); athlete=identity.athlete_id
        for k in list(self.sessions):
            if k[0]==uid and k!=key: self.sessions.pop(k,None)
        session=self.get(key)
        if label not in FEATURES and (label is not None or text.startswith('/')):
            # /start, /help, settings, back and ordinary navigation cancel transient conversation.
            self.sessions.pop(key,None); return False
        if label not in FEATURES and session is None: return False
        if label not in FEATURES and looks_like_secret(text):
            await send_text(message,'🔒 Не отправляй ключи и токены в чат. Если отправил настоящий ключ, отзови его.',menu(CANCEL))
            return True
        try:
            if label==CANCEL:
                self.sessions.pop(key,None); await send_text(message,'Действие отменено.',build_main_menu()); return True
            if label==FULL:
                if not session or session['kind']!='report':
                    await send_text(message,'Сначала запроси последнюю тренировку.',build_main_menu())
                else: await send_text(message,session['full'],build_main_menu())
                return True
            if label==BEGIN:
                if not session or session['kind']!='diagnostics' or session['status']=='insufficient':
                    await send_text(message,'Сначала выполни проверку данных или выбери «Настроить позже».',build_onboarding_menu()); return True
                await asyncio.to_thread(complete_onboarding,athlete,uid)
                self.sessions.pop(key,None)
                await send_text(message,'Настройка завершена. Чем займёмся сегодня?',build_main_menu()); return True
            if label==CAL_PREVIEW:
                if not session or session['kind']!='workout_proposal':
                    await send_text(message,'Сначала запроси тренировку.',build_main_menu()); return True
                from datetime import date, timedelta
                from src.telegram_bot.calendar_write import preview
                payload=await self.work(message,preview,athlete,session['decision'],session['minutes'],date.today())
                self.put(key,{'kind':'calendar_confirm','payload':payload})
                await send_text(message,'Предварительный просмотр на сегодня.\n'+payload['start_date_local'][:10]+'\n'+payload['description']+'\nЗаписать только после подтверждения?',menu(CAL_CONFIRM,CANCEL)); return True
            if label==CAL_CONFIRM:
                if not session or session['kind']!='calendar_confirm':
                    await send_text(message,'Нет записи для подтверждения.',build_main_menu()); return True
                from src.telegram_bot.calendar_write import confirm
                self.sessions.pop(key,None)
                try:
                    await self.work(message,confirm,athlete,session['payload'])
                except Exception as exc:
                    diagnostic(exc, 'calendar_create')
                    await send_text(message,'Запись не подтверждена. Проверь календарь вручную. Не повторяй запрос автоматически.',build_main_menu()); return True
                await send_text(message,'Тренировка записана.',build_main_menu()); return True
            if label in (CAL_EDIT,CAL_DELETE):
                self.put(key,{'kind':'edit_date','delete':label==CAL_DELETE})
                await send_text(message,'Введи дату своей тренировки (ДД.ММ.ГГГГ).',menu(CANCEL)); return True
            if label==EDIT_CONFIRM:
                if not session or session['kind']!='edit_confirm':
                    await send_text(message,'Нет изменения для подтверждения.',build_main_menu()); return True
                from src.telegram_bot.calendar_edit import confirm_edit
                self.sessions.pop(key,None)
                try:
                    await self.work(message,confirm_edit,athlete,session['day'],session['expected'],session['minutes'])
                except Exception as exc:
                    diagnostic(exc, 'calendar_edit')
                    await send_text(message,'Изменение не подтверждено. Проверь календарь вручную; не повторяй автоматически.',build_main_menu()); return True
                await send_text(message,'Изменение календаря проверено.',build_main_menu()); return True
            if session and session['kind']=='edit_date' and label not in FEATURES:
                from datetime import date
                from src.telegram_bot.calendar_edit import preview_edit
                try: day=parse_date(text)
                except ValueError:
                    await send_text(message,'Введи корректную дату ДД.ММ.ГГГГ.',menu(CANCEL)); return True
                try: expected=await self.work(message,preview_edit,athlete,day)
                except ValueError:
                    await send_text(message,'Нет подтверждённой собственной тренировки на эту дату или событие защищено. Проверь операции календаря.',menu(RECOVER,CANCEL)); return True
                if session['delete']:
                    self.put(key,{'kind':'edit_confirm','day':day,'expected':expected,'minutes':None})
                    await send_text(message,'Удалить '+str(day)+'?\n'+expected['payload']['description'],menu(EDIT_CONFIRM,CANCEL)); return True
                self.put(key,{'kind':'edit_minutes','day':day,'expected':expected})
                await send_text(message,expected['payload']['description']+'\nВведи новую, меньшую продолжительность в минутах.',menu(CANCEL)); return True
            if session and session['kind']=='edit_minutes' and label not in FEATURES:
                from src.telegram_bot.calendar_edit import edit_description
                try:
                    minutes=parse_minutes(text,10)
                    description=edit_description(session['expected']['payload'],minutes)
                except ValueError:
                    await send_text(message,'Введи меньшую длительность, не менее 10 минут.',menu(CANCEL)); return True
                self.put(key,dict(session,kind='edit_confirm',minutes=minutes))
                await send_text(message,str(session['day'])+'\n'+description+'\nСохранить?',menu(EDIT_CONFIRM,CANCEL)); return True
            if label==BTN_SETTINGS:
                self.sessions.pop(key,None)
                from src.telegram_bot.handlers import onboarding
                await onboarding.open_state(message,identity,force=True)
                from src.telegram_bot.keyboards import ONBOARDING_BUTTONS
                await send_text(message,onboarding.ONBOARDING_TEXT,menu(*ONBOARDING_BUTTONS,DEVICES,PREFS,SOURCES,BTN_BACK)); return True
            if label==RECOVER:
                from src.telegram_bot.calendar_recovery import reconcile_registered, render_results
                self.sessions.pop(key,None)
                results=await self.work(message,reconcile_registered,athlete)
                await send_text(message,render_results(results),build_main_menu()); return True
            if label==SOURCES:
                from src.telegram_bot.source_settings import current_sources, render_sources
                old=await self.work(message,current_sources,athlete)
                self.put(key,{'kind':'sources','old':old})
                await send_text(message,render_sources(old),menu(SOURCE_ON,SOURCE_OFF,CANCEL)); return True
            if label in (SOURCE_ON,SOURCE_OFF):
                from src.telegram_bot.source_settings import proposed_sources, render_sources
                if not session or session['kind']!='sources':
                    await send_text(message,'Сначала открой источники данных.',build_main_menu()); return True
                enabled=label==SOURCE_ON
                proposed=proposed_sources(session['old'],enabled)
                self.put(key,dict(session,kind='sources_confirm',enabled=enabled))
                await send_text(message,render_sources(proposed)+'\nСохранить?',menu(SOURCE_CONFIRM,CANCEL)); return True
            if label==SOURCE_CONFIRM:
                from src.telegram_bot.source_settings import confirm_sources
                if not session or session['kind']!='sources_confirm':
                    await send_text(message,'Нет настроек для подтверждения.',build_main_menu()); return True
                self.sessions.pop(key,None)
                await self.work(message,confirm_sources,athlete,session['old'],session['enabled'])
                await send_text(message,'Источники сохранены.',build_main_menu()); return True
            if label==CREATE_WEEK:
                from src.telegram_bot.weekly_plan_creation import preview_creation, render_creation
                self.sessions.pop(key,None)
                from src.athletes.training_preferences_manager import get_training_preferences
                from src.telegram_bot.weekly_plan_creation import complete_availability
                if not complete_availability(await self.work(message,get_training_preferences,athlete)):
                    await send_text(message,'Сначала заполни доступное время на неделю.',menu(PREFS,BTN_BACK)); return True
                from src.telegram_bot.weekly_settings import current_plan
                if await self.work(message,current_plan,athlete) is not None:
                    await send_text(message,'На эту неделю уже есть локальный план.',menu(WEEK,BTN_BACK)); return True
                proposal=await self.work(message,preview_creation,athlete)
                self.put(key,{'kind':'create_week','proposal':proposal})
                await send_text(message,render_creation(proposal),menu(CREATE_CONFIRM,CANCEL)); return True
            if label==CREATE_CONFIRM:
                from src.telegram_bot.weekly_plan_creation import confirm_creation
                if not session or session['kind']!='create_week':
                    await send_text(message,'Нет плана для подтверждения.',build_main_menu()); return True
                self.sessions.pop(key,None)
                await self.work(message,confirm_creation,athlete,session['proposal'])
                await send_text(message,'Локальный план создан. Внешний календарь не изменён.',menu(SYNC_WEEK,WEEK,BTN_BACK)); return True
            if label==SYNC_WEEK:
                from src.telegram_bot.weekly_calendar_sync import preview_sync
                self.sessions.pop(key,None)
                proposal=await self.work(message,preview_sync,athlete)
                if proposal is None:
                    await send_text(message,'Нет локального плана.',menu(CREATE_WEEK,BTN_BACK)); return True
                names={'create':'создать','edit':'сократить','delete':'удалить'}
                lines=['Синхронизация локального плана. Изменения только после подтверждения.']
                lines.extend(a['day']+': '+names[a['kind']] for a in proposal['actions'])
                if proposal['blocked']: lines.append('Защищённые или неопределённые даты: '+', '.join(proposal['blocked']))
                if not proposal['actions']:
                    await send_text(message,'\n'.join(lines+['Нет безопасных изменений.']),menu(RECOVER,BTN_BACK)); return True
                self.put(key,{'kind':'sync_confirm','proposal':proposal})
                await send_text(message,'\n'.join(lines),menu(SYNC_CONFIRM,CANCEL)); return True
            if label==SYNC_CONFIRM:
                if not session or session['kind']!='sync_confirm':
                    await send_text(message,'Нет синхронизации для подтверждения.',build_main_menu()); return True
                from src.telegram_bot.weekly_calendar_sync import confirm_sync
                self.sessions.pop(key,None)
                result=await self.work(message,confirm_sync,athlete,session['proposal'])
                msg=f"Подтверждённых операций: {result['done']}."
                if result['stopped']: msg+=' Остановлено на '+result['stopped']+'. Проверь операции календаря; повторная отправка не выполнялась.'
                await send_text(message,msg,menu(RECOVER,BTN_BACK)); return True
            if label==DEVICES:
                from src.athletes.athlete_manager import get_athlete_capabilities
                old=await self.work(message,get_athlete_capabilities,athlete)
                source=old['power_source'] or ('unknown' if old['power_measurement_available'] else 'none')
                current=SOURCE_LABELS[POWER_CHOICES.index(source)]
                self.put(key,{'kind':'device_source','old':old})
                await send_text(message,'Текущий источник: '+current+'\nКакой источник мощности ты используешь? Введи номер:\n'+'\n'.join(f'{i}. {v}' for i,v in enumerate(SOURCE_LABELS,1)),menu(CANCEL)); return True
            if session and session['kind']=='device_source' and label not in FEATURES:
                try: choice=parse_minutes(text,1,len(POWER_CHOICES))
                except ValueError:
                    await send_text(message,'Введи номер источника от 1 до 6.',menu(CANCEL)); return True
                self.put(key,dict(session,kind='device_questions',source=POWER_CHOICES[choice-1],answers=[]))
                await send_text(message,DEVICE_QUESTIONS[0],menu('Да','Нет',CANCEL)); return True
            if session and session['kind']=='device_questions' and label not in FEATURES:
                from src.telegram_bot.weekly_settings import parse_devices
                try: answer=parse_yes_no(text)
                except ValueError:
                    await send_text(message,'Ответь Да или Нет.',menu('Да','Нет',CANCEL)); return True
                answers=session['answers']+[answer]
                if len(answers)<3:
                    self.put(key,dict(session,answers=answers))
                    await send_text(message,DEVICE_QUESTIONS[len(answers)],menu('Да','Нет',CANCEL)); return True
                proposed=parse_devices(' '.join([session['source'],*answers]))
                self.put(key,dict(session,kind='devices_confirm',proposed=proposed))
                summary=SOURCE_LABELS[POWER_CHOICES.index(session['source'])]+'\n'+'\n'.join(q+' '+('Да' if a=='1' else 'Нет') for q,a in zip(DEVICE_QUESTIONS,answers))
                await send_text(message,'Сохранить оборудование?\n'+summary,menu(DEVICE_CONFIRM,CANCEL)); return True
            if label==DEVICE_CONFIRM:
                if not session or session['kind']!='devices_confirm':
                    await send_text(message,'Нет настроек для подтверждения.',build_main_menu()); return True
                from src.athletes.athlete_manager import get_athlete_capabilities,save_athlete_capabilities
                if await self.work(message,get_athlete_capabilities,athlete)!=session['old']: raise ValueError('Settings changed')
                self.sessions.pop(key,None)
                await self.work(message,save_athlete_capabilities,athlete,session['proposed'])
                await send_text(message,'Оборудование сохранено.',build_main_menu()); return True
            if label==WEEK:
                from src.telegram_bot.weekly_settings import preview_week
                self.sessions.pop(key,None)
                proposal=await self.work(message,preview_week,athlete)
                if proposal is None or not proposal['changes']:
                    await send_text(message,'Нет активного локального плана этой недели.' if proposal is None else 'Нет изменений по доступному времени и сегодняшней рекомендации.',menu(CREATE_WEEK,BTN_BACK) if proposal is None else build_main_menu()); return True
                lines=['Локальная адаптация недели. Календарь Intervals.icu не изменяется.']
                for change in proposal['changes']:
                    new=change['new_workout']; lines.append(f"{new['date']}: {new['type']} / {new['duration_minutes'] or 0} мин — {change['change_reason']}")
                self.put(key,{'kind':'week_confirm','proposal':proposal})
                await send_text(message,'\n'.join(lines),menu(WEEK_CONFIRM,CANCEL)); return True
            if label==WEEK_CONFIRM:
                if not session or session['kind']!='week_confirm':
                    await send_text(message,'Нет плана для подтверждения.',build_main_menu()); return True
                from src.telegram_bot.weekly_settings import confirm_week
                self.sessions.pop(key,None)
                count=await self.work(message,confirm_week,athlete,session['proposal'])
                await send_text(message,f'Изменено локальных тренировок: {count}. Календарь Intervals.icu не изменён.',menu(SYNC_WEEK,BTN_BACK)); return True
            if label==PREFS:
                from src.athletes.training_preferences_manager import get_training_preferences, WEEKDAYS
                old=await self.work(message,get_training_preferences,athlete)
                values=[(old or {}).get('availability',{}).get(d) for d in WEEKDAYS]
                if all(type(v) is int and 0<=v<=240 for v in values):
                    self.put(key,{'kind':'preferences_menu','old':old,'values':values})
                    await send_text(message,schedule_text(values),menu(PREF_CHANGE,PREF_ALL,CANCEL)); return True
                self.put(key,{'kind':'preferences','old':old,'values':[]})
                await send_text(message,'Понедельник (1/7): сколько минут доступно? 0–240, 0 = отдых.',menu(CANCEL)); return True
            if label in (PREF_CHANGE,PREF_ALL):
                if not session or session['kind']!='preferences_menu':
                    await send_text(message,'Сначала открой расписание.',menu(PREFS,CANCEL)); return True
                if label==PREF_CHANGE:
                    self.put(key,dict(session,kind='preferences_day'))
                    await send_text(message,'Какой день изменить?\n'+'\n'.join(f'{i}. {d}' for i,d in enumerate(DAYS,1)),menu(CANCEL)); return True
                self.put(key,dict(session,kind='preferences',values=[]))
                await send_text(message,'Понедельник (1/7): сколько минут доступно? 0–240.',menu(CANCEL)); return True
            if session and session['kind']=='preferences_day' and label not in FEATURES:
                try: index=parse_minutes(text,1,7)-1
                except ValueError:
                    await send_text(message,'Введи номер дня от 1 до 7.',menu(CANCEL)); return True
                self.put(key,dict(session,kind='preferences_one',index=index))
                await send_text(message,DAYS[index]+': сколько минут доступно? 0–240.',menu(CANCEL)); return True
            if label==PREF_CONFIRM:
                if not session or session['kind']!='preferences_confirm':
                    await send_text(message,'Нет расписания для подтверждения.',build_main_menu()); return True
                from src.athletes.training_preferences_manager import save_training_preferences, get_training_preferences
                if await self.work(message,get_training_preferences,athlete)!=session['old']:
                    self.sessions.pop(key,None)
                    await send_text(message,'Расписание изменилось. Открой настройки повторно.',build_main_menu()); return True
                self.sessions.pop(key,None)
                await self.work(message,save_training_preferences,athlete,session['preferences'])
                await send_text(message,'Расписание сохранено.',menu(PREFS,PERIOD,CREATE_WEEK,BTN_BACK)); return True
            if session and session['kind'] in ('preferences','preferences_one') and label not in FEATURES:
                from src.athletes.training_preferences_manager import WEEKDAYS
                try: minutes=parse_minutes(text)
                except ValueError:
                    await send_text(message,'Введи целое число от 0 до 240.',menu(CANCEL)); return True
                values=list(session['values'])
                if session['kind']=='preferences_one': values[session['index']]=minutes
                else: values.append(minutes)
                if len(values)<7:
                    self.put(key,dict(session,values=values))
                    await send_text(message,f'{DAYS[len(values)]} ({len(values)+1}/7): сколько минут доступно? 0–240.',menu(CANCEL)); return True
                old=session['old'] or {}
                prefs={k:old[k] for k in ('spontaneous_races','race_duration_minutes','notes') if k in old}
                prefs['availability']=dict(zip(WEEKDAYS,values))
                self.put(key,{'kind':'preferences_confirm','preferences':prefs,'old':session['old']})
                await send_text(message,schedule_text(values)+'\nСохранить?',menu(PREF_CONFIRM,CANCEL)); return True
            if label==CONFIRM_GOAL:
                if not session or session['kind']!='goal_confirm':
                    await send_text(message,'Нет цели для подтверждения.',build_main_menu()); return True
                from src.athletes.training_goal_questionnaire import save_goal_questionnaire
                await asyncio.to_thread(save_goal_questionnaire,athlete,session['answers'])
                self.sessions.pop(key,None)
                await send_text(message,'Цель сохранена.',build_main_menu()); return True
            if label in FEATURES:
                self.sessions.pop(key,None)
            if label in (BTN_ALL_CONNECTED,RECHECK):
                result=await self.work(message,diagnose_registered_sources,athlete)
                self.put(key,{'kind':'diagnostics','status':result['status']})
                buttons=(BEGIN,RECHECK,BTN_SETTINGS,BTN_SETUP_LATER) if result['status']!='insufficient' else (RECHECK,BTN_SETTINGS,BTN_SETUP_LATER)
                await send_text(message,render_diagnostics(result),menu(*buttons)); return True
            if label==BTN_LAST_WORKOUT:
                compact,full=await self.work(message,service.workout_reports,athlete)
                self.put(key,{'kind':'report','full':full})
                await send_text(message,compact,menu(FULL,BTN_LAST_WORKOUT,BTN_BACK)); return True
            if label==BTN_RECOVERY:
                await send_text(message,await self.work(message,service.recovery,athlete),build_main_menu()); return True
            if label==BTN_TRAINING_FORM:
                await send_text(message,await self.work(message,service.form,athlete),build_main_menu()); return True
            if label==BTN_TODAY:
                decision=await self.work(message,service.today_decision,athlete)
                answer=service.decision_text(decision)
                if decision['today']['decision']=='training':
                    self.put(key,{'kind':'duration','decision':decision})
                    await send_text(message,answer+'\n\nСколько минут сегодня доступно? Введи целое число от 10 до 240.',menu(CANCEL))
                else: await send_text(message,answer,build_main_menu())
                return True
            if label==BTN_TRAINING_PLAN:
                await send_text(message,await self.work(message,service.calendar_text,athlete),menu(BTN_TODAY,PERIOD,CREATE_WEEK,WEEK,SYNC_WEEK,PREFS,CAL_EDIT,CAL_DELETE,RECOVER,BTN_BACK)); return True
            if label==PERIOD:
                from src.athletes.training_preferences_manager import get_training_preferences
                from src.telegram_bot.weekly_plan_creation import complete_availability
                if not complete_availability(await self.work(message,get_training_preferences,athlete)):
                    await send_text(message,'Сначала сохрани доступное время на неделю, затем повтори периодизацию.',menu(PREFS,BTN_BACK)); return True
                rows=await self.work(message,service.future_goals,athlete)
                if len(rows)<=1:
                    await send_text(message,await self.work(message,service.periodization,athlete),build_main_menu()); return True
                self.put(key,{'kind':'period_goal','ids':[r['id'] for r in rows]})
                summary='\n'.join(f"{i}. {r['event_name']} — {r['event_date']}" for i,r in enumerate(rows,1))
                await send_text(message,'Выбери номер цели для долгосрочного плана:\n'+summary,menu(CANCEL)); return True
            if label==BTN_GOALS:
                await send_text(message,display_report(await self.work(message,service.goals,athlete)),menu(NEW_GOAL,PERIOD,BTN_BACK)); return True
            if label==NEW_GOAL:
                from src.athletes.training_goal_questionnaire import get_goal_questions
                questions=get_goal_questions()
                self.put(key,{'kind':'goal','questions':questions,'answers':{},'index':0})
                await send_text(message,questions[0]['question'],menu(CANCEL)); return True
            if label==BTN_ASK_COACH:
                self.put(key,{'kind':'question'})
                await send_text(message,'Задай вопрос о тренировках. Не отправляй ключи и пароли.',menu(CANCEL)); return True
            if session and session['kind']=='period_goal':
                try:
                    index=int(text.strip())
                    if not 1<=index<=len(session['ids']): raise ValueError()
                except ValueError:
                    await send_text(message,'Введи номер цели из списка.',menu(CANCEL)); return True
                self.sessions.pop(key,None)
                await send_text(message,await self.work(message,service.periodization,athlete,session['ids'][index-1]),build_main_menu()); return True
            if session and session['kind']=='duration':
                try: minutes=parse_minutes(text,10)
                except ValueError: minutes=0
                if not 10<=minutes<=240:
                    await send_text(message,'Введи целое число от 10 до 240.',menu(CANCEL)); return True
                result=await self.work(message,service.workout_for_time,athlete,session['decision'],minutes)
                self.put(key,{'kind':'workout_proposal','decision':session['decision'],'minutes':minutes})
                await send_text(message,result,menu(CAL_PREVIEW,BTN_BACK) if session['decision']['today']['intensity'] in ('easy','recovery') else build_main_menu()); return True
            if session and session['kind']=='question':
                if not 1<=len(text.strip())<=1000:
                    await send_text(message,'Вопрос должен содержать от 1 до 1000 символов.',menu(CANCEL)); return True
                result=await self.work(message,service.answer_question,athlete,text)
                self.sessions.pop(key,None); await send_text(message,result,build_main_menu()); return True
            if session and session['kind']=='goal':
                from src.athletes.training_goal_questionnaire import validate_goal_answer,validate_goal_questionnaire
                q=session['questions'][session['index']]
                try:
                    if len(text)>300: raise ValueError('Long answer')
                    value=validate_goal_answer(q['field'],None if text.strip()=='-' else text)
                except ValueError:
                    await send_text(message,'Ответ не прошёл проверку. '+q['question']+(' (или - для пропуска)' if not q['required'] else ''),menu(CANCEL)); return True
                session['answers'][q['field']]=value; session['index']+=1
                if session['index']<len(session['questions']):
                    q=session['questions'][session['index']]; self.put(key,session)
                    await send_text(message,q['question']+(' (или - для пропуска)' if not q['required'] else ''),menu(CANCEL)); return True
                answers=validate_goal_questionnaire(session['answers']); self.put(key,{'kind':'goal_confirm','answers':answers})
                summary='\n'.join(f"{q['question']}: {answers.get(q['field']) if answers.get(q['field']) is not None else 'не указано'}" for q in session['questions'])
                await send_text(message,'Проверь цель перед сохранением:\n'+summary,menu(CONFIRM_GOAL,CANCEL)); return True
            if session and session['kind']=='goal_confirm':
                await send_text(message,'Подтверди сохранение цели или отмени.',menu(CONFIRM_GOAL,CANCEL)); return True
            return False
        except Exception as exc:
            self.sessions.pop(key,None)
            await send_text(message,diagnostic(exc, session['kind'] if session else 'menu_action'),build_main_menu())
            return True


class FeatureMiddleware:
    def __init__(self): self.routes=FeatureRoutes()
    async def __call__(self,handler,event,data):
        if getattr(event,'message',None) is not None and await self.routes.handle(event.message): return None
        return await handler(event,data)
