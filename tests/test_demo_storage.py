import json
import numpy as np
import pytest
from accesscontrol.demo_storage import DemoDatabase
from accesscontrol.rules import Decision
from accesscontrol.config import DEFAULT_SETTINGS
from accesscontrol.face_conflicts import DuplicatePerson,FaceConflict


def admin(db):return next(o['id'] for o in db.operators() if o['role_name']=='Administrator')
def security(db):return next(o['id'] for o in db.operators() if o['role_name']=='Security')

def test_demo_isolated_enrollment_and_real_decision_flow(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    db=DemoDatabase({});op=admin(db)
    assert db.online and db.people(op)==[]
    uid=db.save_person(op,'Demo','Person',pin='5937',model='test',embedding=np.array([1,0]))
    assert len(db.people(op))==1 and len(db.templates('test'))==1
    assert db.test_pin(op,uid,'5937')
    with pytest.raises(ValueError):db.save_person(op,'Other','Pin',pin='5937',model='test',embedding=np.array([0,1]))
    with pytest.raises(DuplicatePerson):db.save_person(op,'Demo','Person',pin='4826',model='test',embedding=np.array([1,0]))
    with pytest.raises(FaceConflict) as conflict:db.save_person(op,'Other','Face',pin='4826',model='test',embedding=np.array([1,0]))
    db.save_person(op,'Other','Face',pin='4826',model='test',embedding=np.array([1,0]),approved=conflict.value.approval)
    aid=db.start_attempt('face',1);assert db.finish_attempt(aid,Decision('granted','face_match',uid))==('granted','face_match')
    db.set_flags({'simulate_db_failure':True});db.health();assert not db.online
    aid=db.start_attempt('pin',1);assert db.submit_pin(aid,'5937',DEFAULT_SETTINGS)==('granted','pin_match')
    assert db.card.records(pending_only=True)
    db.set_flags({'simulate_db_failure':False});db.health();assert db.online and not db.card.records(pending_only=True)
    assert len(db.history(op))==2
    new=DemoDatabase({});assert new.people(admin(new))==[] and new.history(admin(new))==[]
    assert list(tmp_path.iterdir())==[]


def test_demo_availability_prevents_scanning_pin_and_manual_open():
    db=DemoDatabase({});op=admin(db);uid=db.save_person(op,'Demo','Person',pin='5937',model='test',embedding=[1,0])
    aid=db.start_attempt('pin',1)
    db.save_availability(op,['*'],dict(days=[]))
    assert db.scan_if_available(lambda:pytest.fail('Scan must not start'))==dict(outcome='denied',reason='controller_unavailable')
    assert db.submit_pin(aid,'5937',DEFAULT_SETTINGS)==('denied','controller_unavailable')
    assert db.ring_reception()
    with pytest.raises(ValueError,match='harmonogramu'):db.reception_action(op,db.reception_state()['call']['id'],'open')
    db.set_flags({'simulate_db_failure':True});db.health()
    aid=db.start_attempt('face',1)
    assert db.finish_attempt(aid,Decision('granted','face_match',uid))==('denied','controller_unavailable')
    db.set_flags({'simulate_db_failure':False});db.health()
    db.save_availability(op,['*'],None)
    aid=db.start_attempt('face',1);assert db.finish_attempt(aid,Decision('granted','face_match',uid))==('granted','face_match')


def test_demo_security_alert_and_roles():
    db=DemoDatabase({'extended_security_alerts':True});op=admin(db);guard=security(db)
    db.set_security_capture(lambda:dict(photo_status='captured',photo_jpeg_b64='dGVzdA=='))
    db.record_event('service_console_disabled',{},('security',));alert=db.security_alerts(guard)[0]
    assert json.loads(alert['details_json'])['photo_jpeg_b64']=='dGVzdA=='
    db.acknowledge_security_alert(guard,alert['id']);assert db.security_alerts(guard)[0]['acknowledged_at']
    with pytest.raises(PermissionError):db.save_availability(guard,['*'],dict(days=[]))
    reception=next(o['id'] for o in db.operators() if o['role_name']=='Reception')
    assert db.permissions(reception)=={'reception.control'}
    assert 'settings.manage' in db.permissions(op)
