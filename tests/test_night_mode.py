from types import SimpleNamespace
from accesscontrol.night_mode import ScanImageCheck
from accesscontrol.service import AccessService
from accesscontrol.config import DEFAULT_SETTINGS


def dark_snapshot():
    return dict(state='obscured',timestamp=100.0,frame=None,image_issue='dark',error='',device={'id':1,'name':'Test'})


def test_five_continuous_seconds_recovery_and_fresh_attempt():
    check=ScanImageCheck()
    snapshot=dark_snapshot()
    assert check.update([snapshot],10)[0][1]=='camera_night_mode'
    assert not check.update([snapshot],14.99)
    assert check.update([snapshot],15)[0][1]=='camera_scan_obscured'
    assert not check.update([snapshot],20)
    assert not check.update([dict(snapshot,image_issue=None)],21)
    assert check.update([snapshot],22)[0][1]=='camera_night_mode'
    assert not check.update([snapshot],26.99)
    assert ScanImageCheck().update([snapshot],27)[0][1]=='camera_night_mode'


def test_scan_waits_five_seconds_but_enrollment_and_idle_do_not(monkeypatch):
    from accesscontrol import service as module
    now=[100.0]
    events=[]
    monkeypatch.setattr(module.time,'monotonic',lambda:now[0])
    db=SimpleNamespace(settings=lambda:(1,dict(DEFAULT_SETTINGS,scan_timeout_seconds=1)),
        start_attempt=lambda *a:1,templates=lambda *a:[object()],
        camera_event=lambda cid,kind,details,recipients:events.append((now[0],kind,recipients)),
        finish_attempt=lambda aid,decision,observations=():(decision.outcome,decision.reason))
    service=AccessService(db,{'single_camera_test':True})
    service.engine=SimpleNamespace(identifier='test')
    service.antispoof=object()
    service.cameras=[SimpleNamespace(snapshot=lambda *args:dark_snapshot(),device={'id':1})]
    service.cancel=SimpleNamespace(clear=lambda:None,is_set=lambda:False,wait=lambda seconds:now.__setitem__(0,now[0]+seconds))
    assert service.camera_changes(DEFAULT_SETTINGS)==[]
    assert service.enrollment_sample(1)['reason']=='Nie wykryto twarzy, sprawdź czy kamera jest włączona'
    assert now[0]==100 and not events
    progress=[]
    result=service.scan(progress.append)
    assert result==dict(outcome='retry',reason='camera_shutter_suspected')
    assert service.pending is None
    assert [e[1] for e in events]==['camera_night_mode','camera_scan_obscured']
    assert 5<=events[1][0]-events[0][0]<5.2
    assert events[1][2]==('service',)
    assert len(progress)==2
    assert now[0]<106


def test_simulated_camera_failure_uses_pin_without_restart():
    methods=[]
    db=SimpleNamespace(settings=lambda:(1,DEFAULT_SETTINGS),
                       start_attempt=lambda method,revision:methods.append(method) or 1,
                       submit_pin=lambda *args:('granted','pin_match'))
    service=AccessService(db,{})
    service.cameras=[SimpleNamespace(device={'id':i,'name':str(i)},
                                     snapshot=lambda *args:dict(state='online')) for i in (1,2)]
    assert not service.pin_only(DEFAULT_SETTINGS)
    service.simulate_camera_failure=True
    assert service.scan()==dict(outcome='pending',reason='both_cameras_unavailable')
    assert methods==['pin']
    assert service.submit_pin('5937')==dict(outcome='granted',reason='pin_match')
    service.simulate_camera_failure=False
    assert not service.pin_only(DEFAULT_SETTINGS)
