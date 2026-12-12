from accesscontrol.power import PowerMonitor, read_ac_power, read_power_status, SystemPowerStatus, power_event_details
import ctypes


def test_power_transitions_and_unknown_readings():
    monitor=PowerMonitor()
    assert [monitor.update(v) for v in [None,True,True,False,False,None,False,True,True]] == [
        None,None,None,'emergency_power',None,None,None,'primary_power_restored',None]
    assert PowerMonitor().update(False)=='emergency_power'


def test_native_status_reader(monkeypatch):
    from accesscontrol import power
    from types import SimpleNamespace
    class Reader:
        def __init__(self,value,success=1,percent=73,flags=0):
            self.value,self.success,self.percent,self.flags=value,success,percent,flags
        def __call__(self,ptr):
            status=ctypes.cast(ptr,ctypes.POINTER(SystemPowerStatus)).contents
            status.ACLineStatus=self.value
            status.BatteryLifePercent=self.percent
            status.BatteryFlag=self.flags
            return self.success
    monkeypatch.setattr(power.sys,'platform','win32')
    for value,success,expected in [(0,1,False),(1,1,True),(255,1,None),(0,0,None)]:
        monkeypatch.setattr(ctypes,'WinDLL',lambda *a, **k: SimpleNamespace(GetSystemPowerStatus=Reader(value,success)),raising=False)
        assert read_ac_power() is expected
    assert ctypes.sizeof(SystemPowerStatus)==12
    monkeypatch.setattr(ctypes,'WinDLL',lambda *a,**k:SimpleNamespace(GetSystemPowerStatus=Reader(0)),raising=False)
    assert read_power_status()==(False,73)
    monkeypatch.setattr(ctypes,'WinDLL',lambda *a,**k:SimpleNamespace(GetSystemPowerStatus=Reader(1,percent=255,flags=128)),raising=False)
    assert read_power_status()==(True,None)


def test_power_real_thresholds_once_per_outage():
    monitor=PowerMonitor()
    assert monitor.poll(True,80,now=0)==[]
    assert monitor.poll(False,79,now=1)==[('emergency_power',79,False)]
    assert monitor.poll(None,None,now=2)==[]
    assert monitor.poll(False,50,now=3)==[('battery_monitoring',50,False)]
    assert monitor.poll(False,40,now=4)==[]
    assert monitor.poll(False,20,now=5)==[('battery_critical',20,False)]
    assert monitor.poll(False,15,now=6)==[]
    assert monitor.poll(True,15,now=7)==[('primary_power_restored',15,False)]
    assert monitor.poll(False,15,now=8)==[('emergency_power',15,False),('battery_monitoring',15,False),('battery_critical',15,False)]


def test_power_simulation_requires_real_battery_and_five_seconds():
    monitor=PowerMonitor()
    assert monitor.poll(True,80,simulate=True,now=0)==[]
    assert monitor.poll(False,79,simulate=True,now=1)==[('emergency_power',79,False),('battery_monitoring',50,True)]
    assert monitor.poll(False,79,simulate=True,now=5.9)==[]
    assert monitor.poll(False,79,simulate=True,now=6)==[('battery_critical',20,True)]
    assert monitor.poll(False,79,simulate=True,now=10)==[]
    assert monitor.poll(True,78,simulate=True,now=11)==[('primary_power_restored',78,False)]
    assert 'simulation' not in power_event_details('emergency_power','x',79)
    assert power_event_details('battery_critical','x',20,True)['simulation'] is True


def test_power_queue_retries_and_notifies_only_after_save(monkeypatch):
    from types import SimpleNamespace
    from accesscontrol import gui
    from accesscontrol.config import DEFAULT_SETTINGS
    now=[0.0]
    on_ac=[True]
    messages=[]
    writes=[]
    monkeypatch.setattr(gui,'read_power_status',lambda:(on_ac[0],80))
    monkeypatch.setattr(gui.time,'monotonic',lambda:now[0])
    state=SimpleNamespace(power_monitor=PowerMonitor(),power_events=[],power_log_busy=False,
                          power_retry_at=0.0,db=None,log=lambda text,*a,**kw:messages.append(text),
                          battery_label=SimpleNamespace(setText=lambda _:None),
                          settings=DEFAULT_SETTINGS,simulate_battery=SimpleNamespace(isChecked=lambda:False))
    def run(work,success,exclusive):
        assert exclusive is False
        success(work())
    state.run=run
    gui.MainWindow.poll_power(state)
    on_ac[0]=False
    gui.MainWindow.poll_power(state)
    assert len(state.power_events)==1
    assert not any('powiadomiono' in text for text in messages)
    def failed(*args): raise OSError('offline')
    state.db=SimpleNamespace(record_power_event=failed)
    gui.MainWindow.poll_power(state)
    assert len(state.power_events)==1 and not state.power_log_busy
    state.db.record_power_event=lambda *args:writes.append(args)
    gui.MainWindow.poll_power(state)
    assert not writes
    now[0]=31
    gui.MainWindow.poll_power(state)
    gui.MainWindow.poll_power(state)
    on_ac[0]=True
    gui.MainWindow.poll_power(state)
    assert [w[0] for w in writes]==['emergency_power','primary_power_restored']
    assert sum('powiadomiono' in text for text in messages)==2
    assert not state.power_events


def test_power_event_displays_local_whole_seconds():
    import json
    from datetime import datetime, timezone
    from accesscontrol.polish import details_text

    expected = datetime(2026, 12, 12, 8, 19, 16, tzinfo=timezone.utc).astimezone()
    expected = expected.strftime('%Y-%m-%d %H:%M:%S')
    for stored in ('2026-12-12T08:19:16.125251+00:00', '2026-12-12T08:19:16.125251Z',
                   '2026-12-12 08:19:16.125251', '2026-12-12T09:19:16.125251+01:00'):
        details = json.dumps({'observed_at': stored, 'ip_address': '192.168.1.10'})
        rendered = details_text(details)
        assert f'Czas wykrycia: {expected}' in rendered
        assert 'UTC' not in rendered and '125251' not in rendered
        assert '192.168.1.10' in rendered
