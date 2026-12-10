"""Validated controller availability policy. All hours use the site's local wall clock."""
from datetime import date, datetime, timedelta
import json
import re
import uuid
from urllib.request import urlopen

ALL = '*'
DEFAULT = dict(days=list(range(7)), start='00:00', end='24:00', holidays=False, calendar={}, closed=[],
               weekly={}, holiday_overrides={})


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
    weekly={}
    source=p.get('weekly') or {}
    for day in range(7):
        value=source.get(str(day),{}) if isinstance(source,dict) else {}
        if not value:
            value={'enabled': day in days, 'start': p['start'], 'end': p['end']}
        if not isinstance(value,dict) or set(value)-{'enabled','start','end'}: raise ValueError('Nieprawidłowy harmonogram tygodniowy.')
        if type(value.get('enabled')) is not bool: raise ValueError('Nieprawidłowy dzień tygodnia.')
        minutes(value.get('start','00:00'));minutes(value.get('end','24:00'),True)
        if minutes(value['start'])==minutes(value['end'],True): raise ValueError('Godziny rozpoczęcia i zakończenia nie mogą być równe.')
        weekly[str(day)]={'enabled':value['enabled'],'start':value['start'],'end':value['end']}
    overrides={}
    raw_overrides=p.get('holiday_overrides') or {}
    if not isinstance(raw_overrides,dict): raise ValueError('Nieprawidłowe wyjątki świąteczne.')
    for year,items in raw_overrides.items():
        year=str(int(year)); overrides[year]=[]
        if not isinstance(items,list) or len(items)>366: raise ValueError('Nieprawidłowe wyjątki świąteczne.')
        for item in items:
            if not isinstance(item,dict) or set(item)-{'date','mode','start','end','name'} or item.get('date','')[:4]!=year: raise ValueError('Nieprawidłowa data święta.')
            date.fromisoformat(item['date']); mode=item.get('mode')
            if mode not in ('workday','weekend','custom'): raise ValueError('Nieprawidłowy typ święta.')
            clean={'date':item['date'],'mode':mode,'name':item.get('name','Święto ustawowe')}
            if mode=='custom':
                clean.update(start=item.get('start','08:00'),end=item.get('end','12:00'))
                minutes(clean['start']);minutes(clean['end'],True)
            overrides[year].append(clean)
    return dict(days=sorted(set(days)),start=p['start'],end=p['end'],holidays=p['holidays'],calendar=calendar,
                closed=sorted(set(date.fromisoformat(d).isoformat() for d in p['closed'])),weekly=weekly,
                holiday_overrides=overrides)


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
        override=next((x for x in p.get('holiday_overrides',{}).get(str(current.year),[]) if x['date']==current.isoformat()),None)
        if override:
            if override['mode']=='weekend': schedule=p['weekly']['5']
            elif override['mode']=='custom': start,end=minutes(override['start']),minutes(override['end'],True); schedule={'enabled':True}
            else: schedule=p['weekly'][str(current.weekday())]
        else:
            schedule=p['weekly'][str(current.weekday())]
        if not override and p['holidays']:
            dates=p['calendar'].get(str(current.year))
            if dates is None or current.isoformat() in dates: return False
        if override and override['mode']=='custom':
            return start<=minute<end
        start,end=minutes(schedule['start']),minutes(schedule['end'],True)
        if start<end:
            return bool(schedule.get('enabled')) and start<=minute<end
        # Overnight window is attributed to the day it began.
        if minute>=start: return bool(schedule.get('enabled'))
        previous=current-timedelta(days=1)
        if minute>=end or not p['weekly'][str(previous.weekday())].get('enabled') or previous.isoformat() in p['closed']: return False
        if p['holidays']:
            dates=p['calendar'].get(str(previous.year))
            if dates is None or previous.isoformat() in dates: return False
        return True
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def download_polish_holidays_named(year):
    """Explicit network action only; the validated calendar is saved for offline operation."""
    year=int(year)
    if not 2000<=year<=2100: raise ValueError('Rok poza zakresem 2000–2100.')
    # Prefer the legacy endpoint for compatibility, then use the official
    # endpoint when the mirror responds with 403/another HTTP error.
    try:
        response=urlopen(f'https://nagerholidays.com/api/v4/Holidays/PL/{year}',timeout=12)
    except Exception:
        response=urlopen(f'https://date.nager.at/api/v3/PublicHolidays/{year}/PL',timeout=12)
    with response:
        payload=json.loads(response.read(256_001))
    if not isinstance(payload,list) or not 1<=len(payload)<=366: raise ValueError('Nieprawidłowa odpowiedź kalendarza świąt.')
    values=[]
    for item in payload:
        if item.get('countryCode') not in (None,'PL'): raise ValueError('Kalendarz nie dotyczy Polski.')
        types=item.get('types',item.get('holidayTypes',[]))
        if (item.get('global',item.get('nationalHoliday',True)) is True) and ('Public' in types or 'Public' not in item):
            values.append({'date':item['date'],'name':item.get('localName') or item.get('name') or 'Święto ustawowe'})
    dates=[item['date'] for item in values]
    if f'{year}-01-01' not in dates: raise ValueError('Niepełny kalendarz świąt publicznych.')
    # Poland's national public holiday on 24 December applies from 2025.
    if year>=2025 and f'{year}-12-24' not in dates:
        values.append({'date':f'{year}-12-24','name':'Wigilia Bożego Narodzenia'})
    # Some endpoint versions already include Christmas Eve. Keep one entry
    # per date and return the list in calendar order.
    unique={item['date']:item for item in values}
    values=[unique[item] for item in sorted(unique)]
    validate_policy({'calendar':{str(year):[item['date'] for item in values]}})
    return values


def download_polish_holidays(year):
    """Backward-compatible date-only holiday list."""
    return [item['date'] for item in download_polish_holidays_named(year)]
