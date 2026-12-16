"""Calendar read path; no remote mutations in this candidate."""
from datetime import date, timedelta
from src.athletes.athlete_manager import get_registered_athlete_data
from src.athletes.credentials import get_api_key
from src.integrations.intervals_api import make_request


def read_calendar(athlete_id, start=None, days=7):
    start=start or date.today()
    if type(days) is not int or not 1<=days<=90 or type(start) is not date:
        raise ValueError('Invalid calendar window')
    get_registered_athlete_data(athlete_id)
    key=get_api_key(athlete_id,'intervals')
    if not isinstance(key,str) or not key.strip(): raise ValueError('Missing registered key')
    rows=make_request('/athlete/0/events',api_key=key,params={'oldest':start.isoformat(),'newest':(start+timedelta(days=days-1)).isoformat()})
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows): raise ValueError('Invalid calendar response')
    return rows
