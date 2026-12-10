"""Synthetic geometry tests plus the real scan/PIN workflow with stubbed models."""
from types import SimpleNamespace
import cv2
import numpy as np
import pytest
from accesscontrol.presentation import inspect_frame, PresentationCheck
from accesscontrol.service import AccessService
from accesscontrol.config import DEFAULT_SETTINGS

BOX=(250,150,140,180)

def scene(border=True):
    frame=np.full((480,640,3),30,np.uint8)
    if border:
        cv2.rectangle(frame,(170,60),(470,430),(230,230,230),-1)
    frame[150:330,250:390]=np.random.default_rng(7).integers(20,220,(180,140,3),dtype=np.uint8)
    return frame


def test_border_encloses_face_and_requires_distinct_continuous_frames():
    assert inspect_frame(scene(),BOX)['border_box'] is not None
    assert inspect_frame(scene(False),BOX)['border_box'] is None
    assert inspect_frame(scene(),(20,150,100,100))['border_box'] is None
    check=PresentationCheck()
    obs=dict(result='face',camera_id=1,user_id=7,box=BOX)
    for t in (1,1,1.15):
        assert not check.update(obs,scene(),t)['border_confirmed']
    assert check.update(obs,scene(),1.31)['border_confirmed']
    assert not check.update(dict(obs,user_id=8),scene(),1.46)['border_confirmed']
    assert not check.update(obs,scene(),3)['border_confirmed']
    check.update(dict(obs,result='no_face'),scene(),3.15)
    assert not check.samples


@pytest.mark.parametrize('pad,border,expected',[
    ('live',True,('denied','presentation_border_suspected')),
    ('uncertain',True,('denied','presentation_border_suspected')),
    ('spoof',True,('denied','presentation_border_suspected')),
    ('spoof',False,('denied','spoof_suspected')),
    ('uncertain',False,('retry','antispoof_uncertain')),
])
def test_scan_border_is_only_supporting_evidence(monkeypatch,pad,border,expected):
    service,now,records=make_service(monkeypatch,scene(border),BOX,pad)
    result=service.scan()
    assert (result['outcome'],result['reason'])==expected
    assert service.pending is None
    if border:
        assert records[-1][1][0]['presentation']['border_confirmed']
    if result['outcome']!='granted':
        with pytest.raises(ValueError): service.submit_pin('5937')


def make_service(monkeypatch,frame,box,pad='live'):
    from accesscontrol import service as module
    now=[100.0];records=[]
    monkeypatch.setattr(module.time,'monotonic',lambda:now[0])
    def finish(aid,decision,observations=()):
        records.append((decision,observations))
        return decision.outcome,decision.reason
    db=SimpleNamespace(settings=lambda:(1,dict(DEFAULT_SETTINGS,scan_timeout_seconds=1.5)),
        templates=lambda *a:[object()],start_attempt=lambda *a:1,finish_attempt=finish)
    s=AccessService(db,{'single_camera_test':True})
    s.cameras=[SimpleNamespace(snapshot=lambda *args:dict(frame=frame,device={'id':1},state='online',timestamp=now[0]))]
    s.engine=SimpleNamespace(identifier='test',observe=lambda *args:dict(result='face',camera_id=1,user_id=7,status='active',score=95,box=box))
    s.antispoof=SimpleNamespace(evaluate=lambda *a:dict(state=pad))
    s.cancel=SimpleNamespace(clear=lambda:None,is_set=lambda:False,wait=lambda seconds:now.__setitem__(0,now[0]+seconds))
    return s,now,records


def test_quality_waits_for_focus_then_retries_and_can_recover(monkeypatch):
    s,now,records=make_service(monkeypatch,np.full((480,640,3),128,np.uint8),BOX)
    assert s.scan()==dict(outcome='retry',reason='face_blurred')
    assert now[0]>=101.5 and s.pending is None
    s,now,records=make_service(monkeypatch,scene(),(0,20,600,440))
    assert s.scan()==dict(outcome='retry',reason='face_too_close')
    s,now,records=make_service(monkeypatch,scene(False),BOX)
    snapshot=s.cameras[0].snapshot
    s.cameras[0].snapshot=lambda *a:dict(snapshot(),frame=np.full((480,640,3),128,np.uint8) if now[0]<100.3 else scene(False))
    assert s.scan()['outcome']=='granted'
