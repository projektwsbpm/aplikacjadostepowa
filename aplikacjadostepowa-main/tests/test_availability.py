from datetime import datetime
import json
from uuid import uuid4
import pytest
from accesscontrol.availability import available,validate_policy,download_polish_holidays

CID=str(uuid4())

def dt(day,hour,minute=0): return datetime(2026,12,day,hour,minute)

def test_weekday_hours_and_specific_override():
    p=validate_policy(dict(days=[0,1,2,3,4],start='08:00',end='16:00'))
    policies={'*':p}
    assert available(policies,CID,dt(7,8))
    assert not available(policies,CID,dt(7,16))
    assert not available(policies,CID,dt(12,10))
    policies[CID]=validate_policy(dict(days=[5,6]))
    assert available(policies,CID.upper(),dt(12,10))
    assert not available(policies,CID,dt(7,10))
    assert available(policies,str(uuid4()),dt(7,10))


def test_overnight_closed_dates_and_holidays():
    p=validate_policy(dict(days=[0],start='22:00',end='06:00',closed=['2026-12-15']))
    assert available({'*':p},CID,dt(7,22))
    assert available({'*':p},CID,dt(8,5,59))
    assert not available({'*':p},CID,dt(8,6))
    assert not available({'*':p},CID,dt(15,1))
    p=validate_policy(dict(holidays=True,calendar={'2026':['2026-12-24','2026-12-25']}))
    assert not available({'*':p},CID,dt(24,12))
    assert available({'*':p},CID,dt(23,12))
    assert not available({'*':p},CID,datetime(2027,1,2,12))
    assert not available({'*':p},'not-an-id',dt(23,12))

@pytest.mark.parametrize('bad',[dict(start='25:00'),dict(start='08:00',end='08:00'),dict(days=[True]),dict(calendar={'2026':['2027-01-01']}),dict(holidays='true')])
def test_validation_rejects_bad_policies(bad):
    with pytest.raises((ValueError,TypeError)):validate_policy(bad)


def test_holidays_download_filters_national_public_and_adds_christmas_eve(monkeypatch):
    from accesscontrol import availability
    payload=[dict(countryCode='PL',nationalHoliday=True,date='2026-01-01',holidayTypes=['Public']),dict(countryCode='PL',nationalHoliday=False,date='2026-03-01',holidayTypes=['Public'])]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,limit):return json.dumps(payload).encode()
    def fake(url,timeout):
        assert url=='https://nagerholidays.com/api/v4/Holidays/PL/2026' and timeout>0
        return Response()
    monkeypatch.setattr(availability,'urlopen',fake)
    assert download_polish_holidays(2026)==['2026-01-01','2026-12-24']
