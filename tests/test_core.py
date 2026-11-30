"""Focused regressions for access decisions, failures and the actual GUI."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import time
import pytest
from accesscontrol.config import DEFAULT_SETTINGS
from accesscontrol.rules import decide_face,validate_pin,HASHER,verify_pin,validate_settings
from accesscontrol.service import AccessService


def face(score,uid=1,status='active',**extra):
    return dict(result='face',score=score,user_id=uid,status=status,**extra)


def test_thresholds_and_conflicting_camera_evidence():
    for score,outcome in [(49.99,'denied'),(50,'pending'),(59.99,'pending'),(60,'pending'),(79.99,'pending'),(80,'granted')]:
        result=decide_face([face(score)],DEFAULT_SETTINGS)
        assert result.outcome==outcome
        assert result.alert_administrator==(50<=score<60)
    assert decide_face([face(90),face(95)],DEFAULT_SETTINGS).outcome=='granted'
    assert decide_face([face(90),face(95,2)],DEFAULT_SETTINGS).outcome=='retry'
    assert decide_face([face(90),face(20)],DEFAULT_SETTINGS).outcome=='retry'
    assert decide_face([face(90,status='blocked')],DEFAULT_SETTINGS).outcome=='denied'
    assert decide_face([face(90,ambiguous=True)],DEFAULT_SETTINGS).outcome=='retry'
    assert decide_face([face(90),dict(result='multiple_faces')],DEFAULT_SETTINGS).outcome=='retry'


def test_pin_policy_hashes_and_settings():
    for pin in ['0000','111111','1234','9876','12','abcd','１２３４']:
        with pytest.raises(ValueError):
            validate_pin(pin)
    validate_pin('5937')
    encoded=HASHER.hash('5937')
    assert '5937' not in encoded
    assert verify_pin(encoded,'5937') and not verify_pin(encoded,'5938')
    validate_settings(DEFAULT_SETTINGS)
    with pytest.raises(ValueError):
        validate_settings(dict(DEFAULT_SETTINGS,face_pin_threshold=85))


class CameraStub:
    def __init__(self,state):
        self.state=state
    def snapshot(self,_):
        return dict(state=self.state,frame=None,device={'id':1})


class DBStub:
    def __init__(self):
        self.finished=[]
        self.submitted=False
    def settings(self):
        return 1,dict(DEFAULT_SETTINGS)
    def start_attempt(self,method,revision):
        self.method=method
        return 1
    def finish_attempt(self,aid,decision,observations=()):
        self.finished.append(decision)
        return decision.outcome,decision.reason
    def submit_pin(self,*args):
        self.submitted=True
        return 'granted','pin_match'


def test_dual_failure_requires_two_previously_verified_devices():
    service=AccessService(DBStub(),{})
    for states,expected in [(['unavailable','unavailable'],True),(['unverified','unverified'],False),(['online','unavailable'],False),(['unavailable'],False)]:
        service.cameras=[CameraStub(s) for s in states]
        assert service.pin_only(DEFAULT_SETTINGS)==expected
    service.cameras=[CameraStub('unavailable'),CameraStub('unavailable')]
    assert service.scan()['outcome']=='pending'
    service.cameras[0].state='online'
    assert service.submit_pin('5937')['reason']=='cameras_recovered'
    assert not service.db.submitted


def test_timeout_and_database_failure_never_grant():
    db=DBStub()
    service=AccessService(db,{})
    service.pending=dict(aid=1,method='pin',settings=DEFAULT_SETTINGS,expires=time.monotonic()-1)
    assert service.submit_pin('5937')['outcome']=='denied'
    assert not db.submitted
    def fail():
        raise ConnectionError('SQL unavailable')
    db.settings=fail
    with pytest.raises(ConnectionError):
        service.scan()


def test_gui_bootstrap_and_role_visibility(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication
    from accesscontrol import gui
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{})
    app=QApplication.instance() or QApplication([])
    window=gui.MainWindow()
    assert window.tabs.count()==3
    assert not window.scan_button.isEnabled()
    assert window.config_group.isEnabled()
    window.db=DBStub()
    window.permissions={'history.view'}
    window.apply_permissions()
    assert not window.tabs.isTabEnabled(2)
    assert not window.config_group.isEnabled()
    assert all(not button.isEnabled() for button in window.actions)
    window.log('<script>not HTML</script>','error')
    assert '<script>not HTML</script>' in window.terminal.toPlainText()
    window.close()
    window.deleteLater()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
    app.processEvents()
    # Keep QApplication alive until interpreter teardown.
    globals()["_qt_app"]=app
