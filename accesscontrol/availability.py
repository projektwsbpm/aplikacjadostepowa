"""Validated controller availability policy. All hours use the site's local wall clock."""
from datetime import date, datetime, timedelta
import json
import re
import uuid
from urllib.request import urlopen

ALL = '*'
DEFAULT = dict(days=list(range(7)), start='00:00', end='24:00', holidays=False, calendar={}, closed=[])


def minutes(value, end=False):
    if end and value == '24:00': return 1440
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value):
        raise ValueError('Godzina musi mieć format HH:MM; koniec może wynosić 24:00.')
    h, m = map(int, value.split(':'))
    return 60*h+m


def key(value):
    return ALL if value == ALL else str(uuid.UUID(str(value)))


def validate_policy(policy):
    if not isinstance(policy, dict) or set(policy)-set(DEFAULT): raise ValueError('Nieprawidłowy harmonogram.')
    p = {**DEFAULT, **policy}
    days=p['days']
    if not isinstance(days,list) or any(type(d) is not int or d not in range(7) for d in days):
        raise ValueError('Nieprawidłowe dni tygodnia.')
    if minutes(p['start']) == minutes(p['end'],True): raise ValueError('Godziny rozpoczęcia i zakończenia nie mogą być równe.')
    if type(p['holidays']) is not bool: raise ValueError('Nieprawidłowe ustawienie świąt.')
    calendar={}
    if not isinstance(p['calendar'],dict): raise ValueError('Nieprawidłowy kalendarz.')
    for year, values in p['calendar'].items():
        if not isinstance(values,list) or len(values)>366: raise ValueError('Nieprawidłowy kalendarz świąt.')
        year=str(int(year))
        if not 2000 <= int(year) <= 2100: raise ValueError('Rok poza zakresem 2000–2100.')
        clean=[]
        for value in values:
            d=date.fromisoformat(value)
            if str(d.year)!=year: raise ValueError('Data spoza roku kalendarza.')
            clean.append(d.isoformat())
        calendar[year]=sorted(set(clean))
    if not isinstance(p['closed'],list) or len(p['closed'])>3660: raise ValueError('Nieprawidłowe wyłączenia dni.')
    return dict(days=sorted(set(days)),start=p['start'],end=p['end'],holidays=p['holidays'],calendar=calendar,
                closed=sorted(set(date.fromisoformat(d).isoformat() for d in p['closed'])))


def available(policies, controller, now=None):
    if not policies: return True
    try:
        k=key(controller)
        raw=policies.get(k,policies.get(ALL))
        if raw is None: return True
        p=validate_policy(raw)
        now=now or datetime.now().astimezone()
        current=now.date(); minute=now.hour*60+now.minute
        start,end=minutes(p['start']),minutes(p['end'],True)
        if current.isoformat() in p['closed']: return False
        if p['holidays']:
            dates=p['calendar'].get(str(current.year))
            # Missing year never silently bypasses an enabled holiday policy.
            if dates is None or current.isoformat() in dates: return False
        if start<end:
            return current.weekday() in p['days'] and start<=minute<end
        # Overnight window is attributed to the day it began.
        if minute>=start: return current.weekday() in p['days']
        previous=current-timedelta(days=1)
        if minute>=end or previous.weekday() not in p['days'] or previous.isoformat() in p['closed']: return False
        if p['holidays']:
            dates=p['calendar'].get(str(previous.year))
            if dates is None or previous.isoformat() in dates: return False
        return True
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def download_polish_holidays(year):
    """Explicit network action only; the validated calendar is saved for offline operation."""
    year=int(year)
    if not 2000<=year<=2100: raise ValueError('Rok poza zakresem 2000–2100.')
    with urlopen(f'https://nagerholidays.com/api/v4/Holidays/PL/{year}',timeout=12) as response:
        payload=json.loads(response.read(256_001))
    if not isinstance(payload,list) or not 1<=len(payload)<=366: raise ValueError('Nieprawidłowa odpowiedź kalendarza świąt.')
    values=[]
    for item in payload:
        if item.get('countryCode')!='PL': raise ValueError('Kalendarz nie dotyczy Polski.')
        if item.get('nationalHoliday') is True and 'Public' in item.get('holidayTypes',[]):
            values.append(item['date'])
    if f'{year}-01-01' not in values: raise ValueError('Niepełny kalendarz świąt publicznych.')
    # Poland's national public holiday on 24 December applies from 2025.
    if year>=2025: values.append(f'{year}-12-24')
    return validate_policy({'calendar':{str(year):values}})['calendar'][str(year)]
