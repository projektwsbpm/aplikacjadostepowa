"""One disposable real-SQL workflow; enabled only with FAC_TEST_SQL_SERVER."""
import os
import uuid
import pytest
import numpy as np
from accesscontrol.database import Database
from accesscontrol.config import DEFAULT_SETTINGS
from accesscontrol.rules import Decision


def test_sql_end_to_end(tmp_path):
    server=os.getenv('FAC_TEST_SQL_SERVER')
    if not server:
        pytest.skip('Set FAC_TEST_SQL_SERVER to run the disposable SQL Server integration test.')
    name='FAC_Test_'+uuid.uuid4().hex[:12]
    db=Database(dict(server=server,database=name,username=os.getenv('FAC_TEST_SQL_USER','sa'),
        integrated=False,trust_certificate=True),os.environ['FAC_TEST_SQL_PASSWORD'])
    try:
        db.initialize(create_database=True)
        admin=db.operators()[0]['id']
        from accesscontrol.maintenance import initialize_database
        initialize_database(db.config,db.password,admin)  # Real spawned maintenance on an existing DB.
        builtin=next(r['id'] for r in db.roles() if r['is_builtin'] and r['name']=='Administrator')
        with pytest.raises(ValueError,match='wbudowanej'):
            db.delete_role(admin,builtin)
        db.save_role(admin,'Test history role',['history.view'])
        role=next(r['id'] for r in db.roles() if r['name']=='Test history role')
        db.save_operator(admin,'fac-test-custom','Test operator',role)
        with pytest.raises(ValueError,match='przypisanej'):
            db.delete_role(admin,role)
        operator=next(o['id'] for o in db.operators() if o['login']=='fac-test-custom')
        db.save_operator(admin,'fac-test-custom','Test operator',builtin,target=operator)
        db.delete_role(admin,role)
        assert all(r['id']!=role for r in db.roles())
        assert db.events(admin,event_types=['role_deleted'])
        db.record_power_event('emergency_power','2026-12-02T08:00:00+00:00')
        db.record_power_event('primary_power_restored','2026-12-02T08:01:00+00:00')
        power_notices=db.read("SELECT e.event_type,n.recipient_type,n.status FROM dbo.notifications n JOIN dbo.system_events e ON e.id=n.event_id WHERE e.event_type IN ('emergency_power','primary_power_restored')")
        assert {(r['event_type'],r['recipient_type'],r['status']) for r in power_notices} == {
            (kind,recipient,'simulated') for kind in ('emergency_power','primary_power_restored') for recipient in ('client','service')}
        from datetime import datetime, timedelta, timezone
        cutoff=datetime.now(timezone.utc).replace(tzinfo=None)-timedelta(days=1)
        with db.transaction() as cur:
            cur.execute("UPDATE dbo.system_events SET created_at=? WHERE event_type='emergency_power'",cutoff-timedelta(hours=1))
        live=db.events(admin,since=cutoff)
        assert not any(e['event_type']=='emergency_power' for e in live)
        assert any(e['event_type']=='primary_power_restored' for e in live)
        archive=db.events(admin,until=cutoff,event_types=['emergency_power'])
        assert len(archive)==2 and all(e['event_type']=='emergency_power' for e in archive)
        assert db.events(admin,event_types=[])==[]
        assert 'emergency_power' in db.event_types(admin)
        assert db.events(admin,until=cutoff,event_types=['emergency_power'],offset=1,limit=1)==archive[1:]
        db.record_start_spam()
        notices=db.read("SELECT n.recipient_type,n.status FROM dbo.notifications n JOIN dbo.system_events e ON e.id=n.event_id WHERE e.event_type='login_start_spam'")
        assert notices==[{'recipient_type':'security','status':'simulated'}]
        with pytest.raises(ValueError):
            db.save_person(admin,'No','Face',pin='5937')
        assert not db.people(admin)
        template=np.array([1,0],dtype=np.float32)
        with pytest.raises(ValueError):
            db.save_person(admin,'Weak','PIN',pin='1212',model='test-model',embedding=template)
        assert not db.people(admin)
        person=db.save_person(admin,'Test','Person',pin='5937',model='test-model',embedding=template)
        assert len(db.templates('test-model'))==1
        with pytest.raises(ValueError,match='already assigned'):
            db.check_registration_pin(admin,'5937')
        db.check_registration_pin(admin,'4826')
        # Encrypted offline entry, idempotent recovery and independent heartbeat alerts.
        from cryptography.fernet import Fernet
        from accesscontrol.sd_card import VirtualSD
        from accesscontrol.resilient import ResilientDatabase
        import copy
        card=VirtualSD(tmp_path/'sd','integration',key=Fernet.generate_key())
        controller_id=str(uuid.uuid4())
        edge=ResilientDatabase(db,dict(db.config,controller_id=controller_id),card=card)
        db.heartbeat(controller_id,'Test controller')
        db.save_controller_zone(admin,controller_id,1)
        custom=db.create_zone(admin,'Magazyn testowy')
        assert custom>3 and any(z['id']==custom for z in db.zones())
        with pytest.raises(ValueError):db.create_zone(admin,'  magazyn testowy  ')
        second=str(uuid.uuid4());db.heartbeat(second,'Second controller')
        with pytest.raises(ValueError,match='już przypisana'):db.save_controller_zone(admin,second,1)
        db.save_controller_zone(admin,second,custom)
        db.save_user_zones(admin,person,[1,custom])
        assert next(c for c in db.controllers(admin) if str(c['controller_id']).lower()==second)['zone_id']==custom
        db.save_controller_zone(admin,second,None)
        assert next(c for c in db.controllers(admin) if str(c['controller_id']).lower()==second)['zone_id'] is None
        edge.health()
        edge.set_flags({'simulate_db_failure':True})
        entry=edge.start_attempt('face',1)
        assert edge.finish_attempt(entry,Decision('granted','face_match',person))==('granted','face_match')
        queued=copy.deepcopy(next(r for r in card.records(True) if r['type']=='attempt'))
        edge.set_flags({'simulate_db_failure':False});edge.health()
        replay_ids=[]
        db.import_edge_record(queued,event_ids=replay_ids)
        db.import_edge_record(queued)
        assert replay_ids
        assert set(replay_ids)<={event['id'] for event in edge.events(admin)}
        assert set(replay_ids).isdisjoint(event['id'] for event in edge.events(admin,live=True))
        assert db.read('SELECT COUNT(*) AS n FROM dbo.edge_records WHERE record_id=?',entry)[0]['n']==1
        assert db.read('SELECT decision FROM dbo.access_attempts WHERE id=(SELECT sql_id FROM dbo.edge_records WHERE record_id=?)',entry)[0]['decision']=='granted'
        assert not card.records(True)
        db.heartbeat(controller_id,'Test controller')
        with db.transaction() as cur:
            cur.execute('UPDATE dbo.controller_heartbeats SET last_seen_at=DATEADD(hour,-25,SYSUTCDATETIME()) WHERE controller_id=?',controller_id)
        assert any(r.get('transition')=='controller_offline' for r in db.check_controller_heartbeats())
        assert not any(r.get('transition') for r in db.check_controller_heartbeats())
        db.heartbeat(controller_id,'Test controller')
        assert any(r.get('transition')=='controller_restored' for r in db.check_controller_heartbeats())
        db.heartbeat(controller_id,'Test controller',True)
        assert any(r.get('transition')=='controller_offline' for r in db.check_controller_heartbeats())
        zone_entries=[]
        db.save_user_zones(admin,person,[1,2,3])
        db.save_controller_zone(admin,controller_id,2);edge.health()
        from accesscontrol.polish import details_text
        assignment=db.events(admin,event_types=['controller_zone_changed'])[0]
        text=details_text(assignment['details_json'])
        assert 'Manipulator Test controller przypisano do strefy 2' in text
        assert 'Poprzednia strefa: 1' in text
        assert 'Zmiany dokonał:' in text
        assert db.operators()[0]['login'] in text
        zid=edge.start_attempt('face',1);zone_entries.append(zid)
        assert edge.finish_attempt(zid,Decision('granted','face_match',person))[0]=='granted'
        db.save_user_zones(admin,person,[1]);edge.health()
        zid=edge.start_attempt('face',1);zone_entries.append(zid)
        assert edge.finish_attempt(zid,Decision('granted','face_match',person))==('denied','zone_denied')
        assert db.read("SELECT COUNT(*) AS n FROM dbo.notifications n JOIN dbo.system_events e ON n.event_id=e.id WHERE e.event_type='zone_access_alert' AND n.recipient_type='security'")[0]['n']==1
        zid=edge.start_attempt('pin',1);zone_entries.append(zid)
        assert edge.submit_pin(zid,'5937',DEFAULT_SETTINGS)==('denied','zone_denied')
        db.save_controller_zone(admin,controller_id,1);edge.health()
        text=details_text(db.events(admin,event_types=['controller_zone_changed'])[0]['details_json'])
        assert 'do strefy 1' in text and 'Poprzednia strefa: 2' in text
        assert db.people(admin)[0]['zone_ids']=='1'
        # Check the security view while these zone-scoped attempts still exist.
        security=next(o['id'] for o in db.operators() if o['login']=='security')
        scoped_ids={db.read('SELECT sql_id FROM dbo.edge_records WHERE record_id=?',zid)[0]['sql_id']
                    for zid in zone_entries}
        scoped_history=[row for row in db.history(security) if row['id'] in scoped_ids]
        assert len(scoped_history)==3
        assert {row['zone_id'] for row in scoped_history}=={2}
        assert sorted(row['decision'] for row in scoped_history)==['denied','denied','granted']
        with db.transaction() as cur:
            for zid in zone_entries:
                aid=cur.execute('SELECT sql_id FROM dbo.edge_records WHERE record_id=?',zid).fetchval()
                cur.execute('DELETE dbo.notifications WHERE event_id IN (SELECT id FROM dbo.system_events WHERE access_attempt_id=?)',aid)
                cur.execute('DELETE dbo.system_events WHERE access_attempt_id=?',aid)
                cur.execute('DELETE dbo.access_attempts WHERE id=?',aid)
                cur.execute('DELETE dbo.edge_records WHERE record_id=?',zid)
        # Restore the baseline expected by the legacy workflow below.
        with db.transaction() as cur:
            eid=cur.execute('SELECT sql_id FROM dbo.edge_records WHERE record_id=?',entry).fetchval()
            cur.execute('DELETE dbo.notifications WHERE event_id IN (SELECT id FROM dbo.system_events WHERE access_attempt_id=?)',eid)
            cur.execute('DELETE dbo.system_events WHERE access_attempt_id=?',eid)
            cur.execute('DELETE dbo.access_attempts WHERE id=?',eid)
            cur.execute('DELETE dbo.edge_records WHERE record_id=?',entry)

        with pytest.raises(ValueError):
            db.change_pin(admin,person,'1212')
        with pytest.raises(ValueError):
            db.save_person(admin,'Duplicate','PIN',pin='5937',model='test-model',embedding=template)
        assert len(db.people(admin))==1
        batch=np.array([[1,0],[.99,.1],[.99,-.1],[.8,.6],[.8,-.6]],dtype=np.float32)
        db.enroll(admin,person,'test-model',batch)
        assert len(db.templates('test-model'))==5
        edge.health()
        assert len(edge.templates('test-model'))==5
        db.enroll(admin,person,'test-model',template)
        assert len(db.templates('test-model'))==1
        revision,settings=db.settings()
        aid=db.start_attempt('face',revision)
        assert db.finish_attempt(aid,Decision('pending','camera_check_pin',person,True,True))[0]=='pending'
        assert db.submit_pin(aid,'5937',settings)[0]=='granted'
        assert any(e['recipient_type']=='administrator' for e in db.events(admin))
        for _ in range(3):
            aid=db.start_attempt('pin',revision)
            assert db.submit_pin(aid,'5555',settings)[0]=='denied'
        assert any(e['recipient_type']=='security' for e in db.events(admin))
        db.save_role(admin,'Custom viewer',['history.view'])
        role=next(r for r in db.roles() if r['name']=='Custom viewer')
        db.save_operator(admin,'test-viewer','Test viewer',role['id'])
        viewer=next(o for o in db.operators() if o['login']=='test-viewer')['id']
        assert len(db.history(viewer))==4
        with pytest.raises(PermissionError):
            db.delete_person(viewer,person)
        with pytest.raises(PermissionError):
            db.save_user_zones(viewer,person,[2])
        with pytest.raises(PermissionError):
            db.save_controller_zone(viewer,controller_id,3)
        test_role=db.read("SELECT id FROM dbo.roles WHERE name='Custom viewer'")[0]['id']
        with pytest.raises(ValueError,match='wymaga'):
            db.save_role(admin,'Invalid role',['users.zones'])
        db.save_role(admin,'Custom viewer',['users.edit','users.delete'],role=test_role)
        assert db.role_codes(test_role)=={'users.edit','users.delete'}
        db.save_person(admin,'Test','Person','blocked',person)
        aid=db.start_attempt('face',revision)
        assert db.finish_attempt(aid,Decision('granted','face_match',person))[0]=='denied'
        db.delete_person(admin,person)
        assert not db.people(admin)
        assert not db.templates('test-model')
        assert len(db.history(admin))==5
        service=next(o['id'] for o in db.operators() if o['login']=='service')
        security=next(o['id'] for o in db.operators() if o['login']=='security')
        assert db.permissions(service)=={'service.mode'}
        assert db.permissions(security)=={'history.view','security.alerts'}
        with pytest.raises(PermissionError):
            db.history(service)
        with pytest.raises(PermissionError):
            db.events(security)
        with pytest.raises(PermissionError):
            db.security_alerts(service)
        # Zone-scoped fixtures were removed above; these legacy attempts have no controller.
        legacy_history=db.history(security)
        assert len(legacy_history)==5
        assert all(row['zone_id'] is None for row in legacy_history)
        edge.record_event('service_scan_failed',{'camera':'Camera A','user_id':42})
        logs=db.events(service)
        assert all(row['subject_user_id'] is None for row in logs)
        assert not any(row['event_type'].startswith('access_') for row in logs)
        assert 'user_id' not in next(row['details_json'] for row in logs if row['event_type']=='service_scan_failed')
        alerts=db.security_alerts(security)
        alert=next(row for row in alerts if row['event_type']=='login_start_spam')
        db.acknowledge_security_alert(security,alert['id'])
        db.acknowledge_security_alert(security,alert['id'])
        confirmed=next(row for row in db.security_alerts(security) if row['id']==alert['id'])
        assert confirmed['acknowledged_at'] and confirmed['acknowledged_by']=='Ochrona'
        db.expire_stale_attempts()
        assert db.apply_retention(admin)==0
        old_attempt=db.start_attempt('pin',revision)
        db.submit_pin(old_attempt,'5555',settings)
        with db.transaction() as cur:
            cur.execute('UPDATE dbo.access_attempts SET started_at=DATEADD(year,-6,SYSUTCDATETIME()),finished_at=DATEADD(year,-6,SYSUTCDATETIME()) WHERE id=?',old_attempt)
        assert db.apply_retention(admin)==1
        assert len(db.history(admin))==5
        assert db.read('SELECT first_name FROM dbo.users WHERE id=?',person)[0]['first_name']=='Deleted'
    finally:
        # This test creates only the uniquely named disposable database above.
        with db.connect(master=True,autocommit=True) as connection:
            connection.execute('ALTER DATABASE ['+name+'] SET SINGLE_USER WITH ROLLBACK IMMEDIATE')
            connection.execute('DROP DATABASE ['+name+']')


def test_gateway_registers_distinct_unassigned_terminals(tmp_path, monkeypatch):
    server=os.getenv('FAC_TEST_SQL_SERVER')
    if not server:
        pytest.skip('Set FAC_TEST_SQL_SERVER to test gateway registration against SQL Server.')
    from functools import partial
    from cryptography.fernet import Fernet
    from types import SimpleNamespace
    from accesscontrol.sd_card import VirtualSD
    from accesscontrol.service import AccessService
    from accesscontrol.terminal_gateway import sql_factory
    name='FAC_Gateway_'+uuid.uuid4().hex[:12]
    db=Database(dict(server=server,database=name,username=os.getenv('FAC_TEST_SQL_USER','sa'),
        integrated=False,trust_certificate=True),os.environ['FAC_TEST_SQL_PASSWORD'])
    def fake_models(service):
        service.engine=SimpleNamespace(identifier='test-model')
        service.antispoof=object()
    monkeypatch.setattr(AccessService,'load_models',fake_models)
    monkeypatch.setattr('accesscontrol.sd_card.VirtualSD',partial(VirtualSD,key=Fernet.generate_key()))
    try:
        db.initialize(create_database=True)
        admin=db.operators()[0]['id']
        factory=sql_factory(db.config,db.password,tmp_path)
        aid,bid=str(uuid.uuid4()),str(uuid.uuid4())
        first=factory(aid,'Laptop A',1)
        second=factory(bid,'Laptop B',2)
        assert len({c.device['id'] for c in first.cameras+second.cameras})==3
        assert first.db.card.root!=second.db.card.root
        assert first.db._controller_zone(first.db.cache) is None
        assert second.db._controller_zone(second.db.cache) is None
        db.save_controller_zone(admin,aid,2)
        first.db.refresh_source(force=True)
        second.db.refresh_source(force=True)
        assert first.db._controller_zone(first.db.cache)==2
        assert second.db._controller_zone(second.db.cache) is None
    finally:
        with db.connect(master=True,autocommit=True) as connection:
            connection.execute('ALTER DATABASE ['+name+'] SET SINGLE_USER WITH ROLLBACK IMMEDIATE')
            connection.execute('DROP DATABASE ['+name+']')
