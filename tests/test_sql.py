"""One disposable real-SQL workflow; enabled only with FAC_TEST_SQL_SERVER."""
import os
import uuid
import pytest
import numpy as np
from accesscontrol.database import Database
from accesscontrol.config import DEFAULT_SETTINGS
from accesscontrol.rules import Decision


def test_sql_end_to_end():
    server=os.getenv('FAC_TEST_SQL_SERVER')
    if not server:
        pytest.skip('Set FAC_TEST_SQL_SERVER to run the disposable SQL Server integration test.')
    name='FAC_Test_'+uuid.uuid4().hex[:12]
    db=Database(dict(server=server,database=name,username=os.getenv('FAC_TEST_SQL_USER','sa'),
        integrated=False,trust_certificate=True),os.environ['FAC_TEST_SQL_PASSWORD'])
    try:
        db.initialize(create_database=True)
        admin=db.operators()[0]['id']
        db.initialize(admin)  # Repeated initialization retains data and settings.
        db.record_power_event('emergency_power','2026-12-02T08:00:00+00:00')
        db.record_power_event('primary_power_restored','2026-12-02T08:01:00+00:00')
        power_notices=db.read("SELECT e.event_type,n.recipient_type,n.status FROM dbo.notifications n JOIN dbo.system_events e ON e.id=n.event_id WHERE e.event_type IN ('emergency_power','primary_power_restored')")
        assert {(r['event_type'],r['recipient_type'],r['status']) for r in power_notices} == {
            (kind,recipient,'simulated') for kind in ('emergency_power','primary_power_restored') for recipient in ('client','service')}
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
        with pytest.raises(ValueError):
            db.change_pin(admin,person,'1212')
        with pytest.raises(ValueError):
            db.save_person(admin,'Duplicate','PIN',pin='5937',model='test-model',embedding=template)
        assert len(db.people(admin))==1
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
        db.save_conflict(admin,'users.edit','users.delete')
        with pytest.raises(ValueError):
            db.save_role(admin,'Invalid role',['users.edit','users.delete'])
        db.save_person(admin,'Test','Person','blocked',person)
        aid=db.start_attempt('face',revision)
        assert db.finish_attempt(aid,Decision('granted','face_match',person))[0]=='denied'
        db.delete_person(admin,person)
        assert not db.people(admin)
        assert not db.templates('test-model')
        assert len(db.history(admin))==5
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
