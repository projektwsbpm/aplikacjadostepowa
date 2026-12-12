import copy
import json
import uuid
from types import SimpleNamespace
import pytest
from cryptography.fernet import Fernet
from accesscontrol.sd_card import VirtualSD, CardError
from accesscontrol.resilient import ResilientDatabase, EntryStorageUnavailable, utcnow
from accesscontrol.rules import Decision, HASHER
from accesscontrol.config import DEFAULT_SETTINGS


DEFAULT_CONTROLLER='abcdefab-1234-5678-90ab-abcdefabcdef'

def snapshot():
    return dict(revision=1,settings=dict(DEFAULT_SETTINGS),users=[dict(id=1,first_name='Test',last_name='Person',status='active',pin_verifier=HASHER.hash('5937'))],
        templates=[dict(user_id=1,status='active',model_identifier='test',embedding='AACAPw==',embedding_dimension=1)],
        operators=[dict(id=1,role_id=1,display_name='Admin',role_name='Administrator')],permissions=[dict(operator_id=1,code='settings.manage')],roles=[],role_codes=[],cameras=[],recent_pin=[],user_zones=[{'user_id':1,'zone_id':1}],controller_zones=[dict(controller_id=DEFAULT_CONTROLLER.upper(),zone_id=1)])


class SQL:
    def __init__(self):
        self.data=snapshot();self.records={};self.fail=False
    def ensure_edge_schema(self): pass
    def offline_snapshot(self):
        if self.fail: raise ConnectionError('offline')
        return copy.deepcopy(self.data)
    def import_edge_record(self, record, **kwargs):
        if self.fail: raise ConnectionError('offline')
        old=self.records.get(record['id'])
        if old is None or old['version']<record['version']: self.records[record['id']]=copy.deepcopy(record)
        r=self.records[record['id']]
        return r.get('decision'),r.get('reason')
    def heartbeat(self,*a): pass


def record():
    return dict(id=str(uuid.uuid4()),type='event',version=1,kind='test',created_at=utcnow(),details={'padding':'x'*1500})


def test_card_encryption_integrity_and_cleanup_preserves_unsent(tmp_path):
    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    card.save_users(snapshot())
    token=(tmp_path/'users'/'users.enc').read_bytes()
    assert b'Test' not in token and b'pin_verifier' not in token
    assert card.load_users()['templates'][0]['embedding']=='AACAPw=='
    unsent=record();sent=record()
    card.write_record(unsent);card.write_record(sent,synced=True)
    card.capacity=int(card.used()/0.95)
    assert card.status()['percent']>=90
    assert card.cleanup()==1
    assert [r['id'] for r in card.records()]==[unsent['id']]
    path=tmp_path/'users'/'users.enc'
    path.write_bytes(token[:-8]+b'corrupt!')
    with pytest.raises(CardError): card.load_users()


def test_offline_restart_sync_and_both_storage_failures(tmp_path):
    sql=SQL();card=VirtualSD(tmp_path,'test',key=Fernet.generate_key());messages=[]
    cfg={'server':'test','database':'test','controller_id':DEFAULT_CONTROLLER}
    db=ResilientDatabase(sql,cfg,lambda *a:messages.append(a),card)
    db.health()
    db.set_flags({'simulate_db_failure':True})
    aid=db.start_attempt('face',1)
    inspection=dict(camera_id=1,border_detected=True,border_confirmed=True,border_samples=5,quality_issue=None)
    assert db.finish_attempt(aid,Decision('granted','face_match',1),[dict(camera_id=1,result='face',presentation=inspection)])==('granted','face_match')
    assert len([r for r in card.records(True) if r['type']=='attempt'])==1
    restarted=ResilientDatabase(sql,dict(cfg,simulate_db_failure=True),card=card)
    restarted.health()
    assert not restarted.online and restarted.templates('test')[0]['embedding']==b'\x00\x00\x80?'
    restarted.set_flags({'simulate_db_failure':False});restarted.health();restarted.health()
    assert sql.records[aid]['decision']=='granted'
    assert any(e['kind']=='presentation_checked' and e['details']==inspection for e in sql.records[aid]['events'])
    assert len([r for r in sql.records.values() if r['type']=='attempt'])==1
    assert not card.records(True)
    restarted.set_flags({'simulate_sd_failure':True});restarted.health()
    aid2=restarted.start_attempt('face',1)
    assert restarted.finish_attempt(aid2,Decision('granted','face_match',1))[0]=='granted'
    restarted.set_flags({'simulate_db_failure':True})
    assert restarted.health() is False
    assert restarted.health() is False
    with pytest.raises(CardError): restarted.start_attempt('face',1)


def test_full_offline_alert_and_pin_bound_to_face(tmp_path):
    sql=SQL();card=VirtualSD(tmp_path,'test',key=Fernet.generate_key());messages=[]
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},lambda *a:messages.append(a),card)
    db.health();db.set_flags({'simulate_db_failure':True})
    aid=db.start_attempt('face',1)
    db.finish_attempt(aid,Decision('pending','face_pin',1,True))
    assert db.submit_pin(aid,'5937',DEFAULT_SETTINGS)[0]=='granted'
    db.set_flags({'simulate_sd_full':True});db.health();db.health()
    assert sum(m[0]=='offline_storage_90' for m in messages)==1
    with pytest.raises(CardError): db.start_attempt('face',1)
    assert any(r['id']==aid for r in card.records())


def test_boot_minimum_and_wait_for_checks(tmp_path,monkeypatch):
    from PySide6 import QtWidgets as W,QtCore as C
    from accesscontrol import gui
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{'controller_id':'test'})
    app=W.QApplication.instance() or W.QApplication([])
    window=gui.MainWindow()
    window.booting=True;window.boot_started=100;window.boot_checks_done=True
    window.tabs.setCurrentIndex(3)
    monkeypatch.setattr(gui.time,'monotonic',lambda:109.9)
    window.finish_boot_if_ready();assert window.booting and window.tabs.currentIndex()==3
    monkeypatch.setattr(gui.time,'monotonic',lambda:110)
    window.boot_checks_done=False
    window.finish_boot_if_ready();assert window.booting
    window.boot_checks_done=True
    window.finish_boot_if_ready();assert not window.booting and window.tabs.currentIndex()==0
    window.close();window.deleteLater();C.QCoreApplication.sendPostedEvents(None,C.QEvent.DeferredDelete)
    globals()['_qt_app']=app


def test_storage_failure_is_visible_on_controller_without_modal(tmp_path,monkeypatch):
    from PySide6 import QtWidgets as W,QtCore as C
    from accesscontrol import gui
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{'controller_id':'test'})
    app=W.QApplication.instance() or W.QApplication([])
    window=gui.MainWindow()
    sql=SQL();card=VirtualSD(tmp_path/'sd','test',key=Fernet.generate_key())
    window.db=ResilientDatabase(sql,{'controller_id':'test'},card=card)
    window.db.online=False
    def unexpected_dialog(*args):
        pytest.fail('Storage failure must stay on the controller, not in a modal')
    monkeypatch.setattr(W.QMessageBox,'warning',unexpected_dialog)
    window.reset_timer.start(1000)
    window._done((None,True),None,EntryStorageUnavailable('SQL offline; SD unavailable'))
    assert window.screen.text()=='System niedostępny —\nskontaktuj się\nz ochroną'
    assert window.screen.color.name()=='#ef4444'
    assert not window.reset_timer.isActive()
    assert 'SQL offline; SD unavailable' in window.terminal.toPlainText()
    window.close();window.deleteLater();C.QCoreApplication.sendPostedEvents(None,C.QEvent.DeferredDelete)
    globals()['_qt_app']=app


def test_zone_access_offline_multiple_zones_and_pin(tmp_path):
    sql=SQL();card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    cid=str(uuid.uuid4());sql.data['controller_zones']=[dict(controller_id=cid,zone_id=3)]
    sql.data['user_zones']=[dict(user_id=1,zone_id=z) for z in (1,2,3)]
    db=ResilientDatabase(sql,{'controller_id':cid},card=card);db.health();db.set_flags({'simulate_db_failure':True})
    aid=db.start_attempt('face',1)
    assert db.finish_attempt(aid,Decision('granted','face_match',1))[0]=='granted'
    sql.data['user_zones']=[dict(user_id=1,zone_id=1)]
    db.set_flags({'simulate_db_failure':False});db.health();db.set_flags({'simulate_db_failure':True})
    aid=db.start_attempt('face',1)
    assert db.finish_attempt(aid,Decision('granted','face_match',1))==('denied','zone_denied')
    assert any(e['kind']=='zone_access_alert' and e['recipients']==['security'] for r in card.records() if r['id']==aid for e in r['events'])
    aid=db.start_attempt('pin',1)
    assert db.submit_pin(aid,'5937',DEFAULT_SETTINGS)==('denied','zone_denied')


def test_sync_progress_failure_and_retry_keep_unsent_entries(tmp_path):
    sql=SQL();card=VirtualSD(tmp_path,'test',key=Fernet.generate_key());messages=[]
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},lambda *a:messages.append(a),card)
    db.health();db.set_flags({'simulate_db_failure':True})
    for _ in range(3):
        aid=db.start_attempt('face',1)
        db.finish_attempt(aid,Decision('granted','face_match',1))
    original=sql.import_edge_record;count=0
    def fail_second(record,**kwargs):
        nonlocal count
        if record['type']=='attempt':
            count+=1
            if count==2:raise ConnectionError('disconnected')
        return original(record,**kwargs)
    sql.import_edge_record=fail_second
    db.set_flags({'simulate_db_failure':False});db.health()
    sync=[m for m in messages if m[0].startswith('Synchronizacja')]
    assert any('rozpoczęto' in m[0] for m in sync)
    assert any('1/3' in m[0] for m in sync)
    assert any('przerwana' in m[0] and m[1]=='error' for m in sync)
    assert not any('zakończona' in m[0] for m in sync)
    partial=next(message for message,_ in messages if 'Lista zsynchronizowanych zdarzeń' in message)
    assert partial.count('Próba wejścia · Zatwierdzono · Twarz')==1
    pending=card.records(True)
    assert sum(r['type']=='attempt' for r in pending)==2
    sql.import_edge_record=original
    messages.clear();db.health()
    summary=next(i for i,(message,kind) in enumerate(messages) if 'zakończona: 2' in message and kind=='success')
    block=messages[summary+1][0].splitlines()
    assert block[0]=='###################### Lista zsynchronizowanych zdarzeń ######################'
    assert len(block)==len(pending)+2
    assert sum('Próba wejścia · Zatwierdzono · Twarz' in line for line in block)==2
    assert any('Baza SQL offline' in line for line in block)
    assert block[-1]=='################################################'
    messages.clear();db.health()
    assert not any(m[0].startswith('Synchronizacja') for m in messages)
    assert len([r for r in sql.records.values() if r['type']=='attempt'])==3


def test_controller_zone_persists_across_offline_restart_with_sql_uuid_case(tmp_path):
    sql=SQL();key=Fernet.generate_key()
    sql.data['controller_zones']=[dict(controller_id=DEFAULT_CONTROLLER.upper(),zone_id=3)]
    config={'controller_id':DEFAULT_CONTROLLER}
    db=ResilientDatabase(sql,config,card=VirtualSD(tmp_path,'test',key=key))
    db.health()
    # Reopen the encrypted files, without retaining any cache or card object in RAM.
    sql.fail=True
    messages=[]
    restarted=ResilientDatabase(sql,config,lambda *a:messages.append(a),VirtualSD(tmp_path,'test',key=key))
    assert restarted.health() is False
    aid=restarted.start_attempt('face',1)
    assert restarted.finish_attempt(aid,Decision('granted','face_match',1))==('denied','zone_denied')
    aid=restarted.start_attempt('pin',1)
    assert restarted.submit_pin(aid,'5937',DEFAULT_SETTINGS)==('denied','zone_denied')
    assert any('lokalną strefę manipulatora: 3' in m[0] for m in messages)
    # Refresh the local copy after assigning the user to zone 3; offline access now works.
    sql.fail=False;sql.data['user_zones']=[dict(user_id=1,zone_id=3)]
    restarted.health();sql.fail=True
    aid=restarted.start_attempt('face',1)
    assert restarted.finish_attempt(aid,Decision('granted','face_match',1))[0]=='granted'


@pytest.mark.parametrize('zones',[[],[dict(controller_id=str(uuid.uuid4()),zone_id=1)],
    [dict(controller_id=DEFAULT_CONTROLLER,zone_id=99)]])
def test_offline_missing_or_invalid_controller_zone_never_defaults_to_one(tmp_path,zones):
    sql=SQL();sql.data['controller_zones']=zones
    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},card=card)
    db.health();sql.fail=True
    aid=db.start_attempt('face',1)
    assert db.finish_attempt(aid,Decision('granted','face_match',1))==('denied','controller_zone_unknown')
    aid=db.start_attempt('pin',1)
    assert db.submit_pin(aid,'5937',DEFAULT_SETTINGS)==('denied','controller_zone_unknown')


def test_ambiguous_pin_selects_matched_account_and_checks_its_zone(tmp_path):
    sql = SQL()
    for uid, pin in [(2, '4826'), (3, '6284')]:
        sql.data['users'].append(dict(id=uid, first_name='Test', last_name=str(uid),
                                      status='active', pin_verifier=HASHER.hash(pin)))
    card = VirtualSD(tmp_path, 'test', key=Fernet.generate_key())
    db = ResilientDatabase(sql, {'controller_id': DEFAULT_CONTROLLER}, card=card)
    db.health()
    db.set_flags({'simulate_db_failure': True})
    for pin, expected in [('5937','pin_match'), ('4826','zone_denied'), ('6284','invalid_pin')]:
        aid = db.start_attempt('face', 1)
        decision = Decision('pending', 'ambiguous_face_pin', needs_pin=True, candidate_ids=(1, 2))
        assert db.finish_attempt(aid, decision)[0] == 'pending'
        assert db.submit_pin(aid, pin, DEFAULT_SETTINGS)[1] == expected
        assert any(e['details'].get('candidate_ids') == [1, 2] for e in db.attempts[aid]['events'])


def test_simulated_sql_recovery_reports_empty_queue_once(tmp_path):
    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    messages=[]
    db=ResilientDatabase(SQL(),{'controller_id':DEFAULT_CONTROLLER},
                         lambda *args:messages.append(args),card)
    db.health()
    db.set_flags({'simulate_db_failure':True})
    db.set_flags({'simulate_db_failure':False})
    assert db.health()
    assert db.health()
    assert messages.count(('Synchronizacja SD → SQL zakończona: kolejka jest pusta.','success'))==1


def test_live_diagnostics_skip_synchronized_events_but_keep_sql_history(tmp_path):
    class DiagnosticSQL(SQL):
        def __init__(self):
            super().__init__()
            self.data['permissions'].append(dict(operator_id=1,code='diagnostics.view'))
            self.diagnostic_events=[]

        def import_edge_record(self, record, *, event_ids=None, **kwargs):
            result=super().import_edge_record(record,**kwargs)
            event_id=len(self.diagnostic_events)+1
            self.diagnostic_events.extend(
                dict(id=event_id,event_type=record['kind'],recipient_type=recipient)
                for recipient in record.get('recipients') or (None,))
            if event_ids is not None:
                event_ids.append(event_id)
            return result

        def events(self, operator, **filters):
            return self.diagnostic_events

    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    sql=DiagnosticSQL()
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},card=card)
    assert db.health()
    db.set_flags({'simulate_db_failure':True})
    db.camera_event(1,'camera_unavailable',{'camera':'Camera A'},('service','client'),already_logged=True)
    db.set_flags({'simulate_db_failure':False})
    assert db.health()
    db.camera_event(1,'camera_online',{'camera':'Camera A'},already_logged=True)
    db.camera_event(1,'camera_night_mode',{'camera':'Camera A'})

    assert [event['event_type'] for event in db.events(1,live=True)]==['camera_night_mode']
    archived=db.events(1)
    assert {e['recipient_type'] for e in archived if e['event_type']=='camera_unavailable'}=={'service','client'}
    assert any(e['event_type']=='database_offline_restored' for e in archived)
    assert any(e['event_type']=='camera_online' for e in archived)


def test_reception_only_explicit_office_zone_and_authorized_actions(tmp_path):
    sql=SQL();card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},card=card)
    sql.data['controller_zones'][0]['zone_id']=2
    db.health()
    assert not db.ring_reception()  # Biura is no longer reception.
    sql.data['controller_zones'][0]['zone_id']=1
    db.refresh_source(force=True)
    assert db.ring_reception()
    call_id=db.reception_state()['call']['id']
    with pytest.raises(PermissionError): db.reception_action(1,call_id,'open')
    sql.data['permissions'].append(dict(operator_id=1,code='reception.control'))
    assert db.reception_action(1,call_id,'intercom')=='intercom'
    assert db.reception_state()['call']['intercom']
    db.set_flags({'simulate_db_failure':True})
    assert db.reception_action(1,call_id,'open')=='open'
    assert db.reception_state()['call'] is None
    events=[e for e in card.records() if e.get('kind')=='reception_door_opened']
    assert len(events)==1 and events[0]['details']['operator_id']==1
    assert events[0]['recipients']==['security']
    with pytest.raises(ValueError): db.reception_action(1,call_id,'open')


def test_reception_expiry_zone_change_and_pending_attempt_block_release(tmp_path):
    sql=SQL();sql.data['controller_zones'][0]['zone_id']=1
    sql.data['permissions'].append(dict(operator_id=1,code='reception.control'))
    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},card=card)
    db.health();assert db.ring_reception()
    call_id=db.reception_state()['call']['id']
    aid=db.start_attempt('pin',1)
    with pytest.raises(ValueError,match='trwającą'): db.reception_action(1,call_id,'open')
    db.finish_attempt(aid,Decision('retry','cancelled'))
    db.reception_call['expires']=0
    assert db.reception_state()['call'] is None
    with pytest.raises(ValueError): db.reception_action(1,call_id,'open')
    assert db.ring_reception()
    call_id=db.reception_state()['call']['id']
    sql.data['controller_zones'][0]['zone_id']=3
    with pytest.raises(ValueError): db.reception_action(1,call_id,'open')
    assert not db.reception_state()['enabled']


def test_reception_security_call_ends_intercom_and_alerts_security(tmp_path):
    sql=SQL();sql.data['controller_zones'][0]['zone_id']=1
    sql.data['permissions'].append(dict(operator_id=1,code='reception.control'))
    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},card=card)
    db.health();db.set_flags({'simulate_db_failure':True});db.ring_reception()
    call_id=db.reception_state()['call']['id']
    db.reception_action(1,call_id,'intercom')
    assert db.reception_state()['call']['intercom']
    db.reception_action(1,call_id,'security')
    assert db.reception_state()['call'] is None
    alerts=[e for e in card.records() if e.get('kind')=='reception_security_called']
    assert len(alerts)==1
    assert alerts[0]['recipients']==['security']
    assert alerts[0]['details']['zone_id']==1


def test_custom_zone_membership_is_enforced_offline(tmp_path):
    sql=SQL();sql.data['zones']=[dict(id=1,name='Recepcja'),dict(id=7,name='Magazyn')]
    sql.data['controller_zones'][0]['zone_id']=7
    sql.data['user_zones']=[dict(user_id=1,zone_id=7)]
    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},card=card)
    db.health();db.set_flags({'simulate_db_failure':True})
    assert db.zones()[1]['name']=='Magazyn'
    aid=db.start_attempt('face',1)
    assert db.finish_attempt(aid,Decision('granted','face_match',1))[0]=='granted'
    assert db.attempts[aid]['zone_id']==7
    data=card.load_users();data['user_zones']=[];card.save_users(data)
    aid=db.start_attempt('face',1)
    assert db.finish_attempt(aid,Decision('granted','face_match',1))==('denied','zone_denied')
    assert not db.ring_reception()


def test_each_reception_controller_can_ring(tmp_path):
    second=str(uuid.uuid4())
    sql=SQL()
    sql.data['controller_zones'].append(dict(controller_id=second,zone_id=1))
    calls=[]
    for index,controller_id in enumerate((DEFAULT_CONTROLLER,second)):
        card=VirtualSD(tmp_path/str(index),'test',key=Fernet.generate_key())
        db=ResilientDatabase(sql,{'controller_id':controller_id},card=card)
        db.health()
        assert db.reception_state()['enabled']
        assert db.ring_reception()
        calls.append(db.reception_state()['call']['id'])
    assert calls[0]!=calls[1]


def test_unknown_custom_zone_blocks_access(tmp_path):
    sql=SQL();sql.data['zones']=[dict(id=1,name='Recepcja')]
    sql.data['controller_zones'][0]['zone_id']=99
    card=VirtualSD(tmp_path,'test',key=Fernet.generate_key())
    db=ResilientDatabase(sql,{'controller_id':DEFAULT_CONTROLLER},card=card)
    db.health();db.set_flags({'simulate_db_failure':True})
    aid=db.start_attempt('face',1)
    assert db.finish_attempt(aid,Decision('granted','face_match',1))==('denied','controller_zone_unknown')
