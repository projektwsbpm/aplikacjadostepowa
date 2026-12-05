from accesscontrol.power import PowerMonitor, read_ac_power, SystemPowerStatus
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
        def __init__(self, value, success=1): self.value,self.success=value,success
        def __call__(self, ptr):
            ctypes.cast(ptr,ctypes.POINTER(SystemPowerStatus)).contents.ACLineStatus=self.value
            return self.success
    monkeypatch.setattr(power.sys,'platform','win32')
    for value,success,expected in [(0,1,False),(1,1,True),(255,1,None),(0,0,None)]:
        monkeypatch.setattr(ctypes,'WinDLL',lambda *a, **k: SimpleNamespace(GetSystemPowerStatus=Reader(value,success)),raising=False)
        assert read_ac_power() is expected
    assert ctypes.sizeof(SystemPowerStatus)==12


def test_power_queue_retries_and_notifies_only_after_save(monkeypatch):
    from types import SimpleNamespace
    from accesscontrol import gui
    now=[0.0]
    on_ac=[True]
    messages=[]
    writes=[]
    monkeypatch.setattr(gui,'read_ac_power',lambda:on_ac[0])
    monkeypatch.setattr(gui.time,'monotonic',lambda:now[0])
    state=SimpleNamespace(power_monitor=PowerMonitor(),power_events=[],power_log_busy=False,
                          power_retry_at=0.0,db=None,log=lambda text,*a,**kw:messages.append(text))
    def run(work,success,exclusive):
        assert exclusive is False
        try: result=work()
        except OSError: return
        success(result)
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
