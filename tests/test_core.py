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
    assert [window.tabs.tabText(i) for i in range(4)]==[
        '1 · Kontroler','2 · Zarządzanie','3 · Konfiguracja','4 · Diagnostyka']
    assert window.terminal.parentWidget() is window.diagnostics
    from PySide6 import QtCore as C, QtGui as G
    window.show()
    app.processEvents()
    field=next(iter(window.setting_fields.values()))
    field.setEnabled(True)
    window.settings_group.setEnabled(True)
    field.setFocus()
    before=field.value()
    wheel=G.QWheelEvent(C.QPointF(5,5),C.QPointF(field.mapToGlobal(C.QPoint(5,5))),
        C.QPoint(),C.QPoint(0,-120),C.Qt.NoButton,C.Qt.NoModifier,C.Qt.NoScrollPhase,False)
    app.sendEvent(field,wheel)
    assert field.value()==before
    field.stepUp()
    assert field.value()>before
    window.camera_a.addItems(['A','B'])
    window.camera_a.setFocus()
    before=window.camera_a.currentIndex()
    app.sendEvent(window.camera_a,G.QWheelEvent(C.QPointF(5,5),C.QPointF(5,5),
        C.QPoint(),C.QPoint(0,-120),C.Qt.NoButton,C.Qt.NoModifier,C.Qt.NoScrollPhase,False))
    assert window.camera_a.currentIndex()==before
    window.single_camera.setChecked(True)
    assert not window.camera_b.isEnabled()
    window.single_camera.setChecked(False)
    assert window.camera_b.isEnabled()
    assert not window.scan_button.isEnabled()
    assert window.config_group.isEnabled()
    window.db=DBStub()
    window.permissions={'diagnostics.view'}
    window.apply_permissions()
    assert window.tabs.isTabEnabled(3) and not window.tabs.isTabEnabled(2)
    window.permissions={'settings.manage'}
    window.apply_permissions()
    assert window.tabs.isTabEnabled(2) and not window.tabs.isTabEnabled(3)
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


def test_single_camera_mode_is_explicit_and_does_not_enable_pin_fallback():
    import numpy as np
    class TestCamera:
        def snapshot(self,_):
            return dict(state='online',frame=np.zeros((2,2,3)),device={'id':1})
    class Engine:
        identifier='test'
        def observe(self,*args):
            return dict(face(95),camera_id=1)
    db=DBStub()
    db.templates=lambda _: [object()]
    service=AccessService(db,{})
    service.cameras=[TestCamera()]
    service.engine=Engine()
    with pytest.raises(ValueError):
        service.scan()
    service.config={'single_camera_test':True}
    assert service.scan()['outcome']=='granted'
    service.cameras=[CameraStub('unavailable')]
    assert not service.pin_only(DEFAULT_SETTINGS)
    service.config={}
    with pytest.raises(ValueError):
        service.scan()
