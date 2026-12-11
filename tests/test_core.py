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
    for pin in ['0000','111111','1234','9876','1212','123123','121212','12121','1231231','9090','7890','2109','12','abcd','１２３４']:
        with pytest.raises(ValueError):
            validate_pin(pin)
    for valid in ['5937','583106','59375938']:
        validate_pin(valid)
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
    assert [window.tabs.tabText(i) for i in range(5)]==[
        '1 · Kontroler','2 · Zarządzanie','3 · Konfiguracja',
        '4 · Harmonogram pracy manipulatora','5 · Diagnostyka']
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
    assert window.tabs.isTabEnabled(window.diagnostics_index)
    assert not window.tabs.isTabEnabled(window.availability_index)
    assert not window.tabs.isTabEnabled(window.tabs.indexOf(window.configuration))
    window.permissions={'settings.manage'}
    window.apply_permissions()
    assert window.tabs.isTabEnabled(window.tabs.indexOf(window.configuration))
    assert window.tabs.isTabEnabled(window.availability_index)
    assert not window.tabs.isTabEnabled(window.diagnostics_index)
    window.permissions={'history.view'}
    window.apply_permissions()
    assert not window.tabs.isTabEnabled(window.tabs.indexOf(window.configuration))
    assert not window.config_group.isEnabled()
    assert all(not button.isEnabled() for button in window.actions)
    window.log('<script>not HTML</script>','error')
    assert '<script>not HTML</script>' in window.terminal.toPlainText()
    calls=[]
    window.db=None
    monkeypatch.setattr(window,'connect_db',lambda:calls.append('connect'))
    window.config=dict(server='server',database='database',integrated=True)
    window.auto_connect()
    assert calls==['connect']
    calls.clear()
    window.config['integrated']=False
    window.password.clear()
    window.auto_connect()
    assert not calls
    window.password.setText('stored-secret')
    window.auto_connect()
    assert calls==['connect']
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
            return dict(state='online',frame=np.random.default_rng(42).integers(0,255,(80,80,3),dtype=np.uint8),device={'id':1},timestamp=time.monotonic())
    class Engine:
        identifier='test'
        def observe(self,*args):
            return dict(face(95),camera_id=1,box=(10,10,40,40))
    db=DBStub()
    db.templates=lambda _: [object()]
    service=AccessService(db,{})
    service.cameras=[TestCamera()]
    service.engine=Engine()
    with pytest.raises(ValueError):
        service.scan()
    service.config={'single_camera_test':True}
    class PAD:
        def evaluate(self,*args):
            return dict(state='live')
    service.antispoof=PAD()
    assert service.scan()['outcome']=='granted'
    service.cameras=[CameraStub('unavailable')]
    assert not service.pin_only(DEFAULT_SETTINGS)
    service.config={}
    with pytest.raises(ValueError):
        service.scan()


def test_enrollment_diagnostics_and_save_gate(monkeypatch):
    import numpy as np
    from PySide6.QtWidgets import QApplication,QWidget,QDialog
    from accesscontrol.enrollment import EnrollmentDialog
    from accesscontrol.database import Database
    app=QApplication.instance() or QApplication([])
    frame=np.zeros((80,120,3),dtype=np.uint8)
    class Camera:
        device={'id':1,'name':'Test camera'}
        def snapshot(self):
            return dict(frame=frame,state='online',timestamp=time.monotonic(),device=self.device,error='')
    class Engine:
        identifier='test-model'
        count=0
        def extract_details(self,frame):
            return self.count,(np.array([1,0],dtype=np.float32) if self.count==1 else None),[]
    service=AccessService(DBStub(),{})
    service.cameras=[Camera()]
    service.engine=Engine()
    monkeypatch.setattr(EnrollmentDialog,'request_sample',lambda self:None)
    parent=QWidget()
    messages=[]
    parent.log=lambda text,kind:messages.append(text)
    from unittest.mock import Mock
    from accesscontrol.face_conflicts import FaceConflict, DuplicatePerson
    parent.db=Mock()
    parent.operator=1
    parent.permissions=set()
    parent.run=lambda work,callback,exclusive=False:callback(work())
    dialog=EnrollmentDialog(parent,service)
    dialog.show_sample(dict(camera_id=1,count=1))
    assert not dialog.capture.isEnabled() and not dialog.ready_to_scan
    dialog.capture_face()
    assert dialog.captured is None
    dialog.first.setText('Test')
    dialog.last.setText('Person')
    dialog.pin.setText('1212')
    dialog.check_data()
    parent.db.check_registration_pin.assert_not_called()
    dialog.pin.setText('4826')
    parent.db.check_registration_pin.side_effect=ValueError('This PIN is already assigned. Choose another code.')
    dialog.check_data()
    assert not dialog.ready_to_scan and 'przypisany' in dialog.status.text()
    parent.db.check_registration_pin.side_effect=None
    dialog.pin.setText('5937')
    dialog.check_data()
    assert dialog.ready_to_scan
    dialog.timer.stop()
    assert dialog.preview_timer.interval()==20
    dialog.inflight=True
    dialog.refresh_preview()
    assert dialog.inflight and not dialog.preview.pixmap().isNull()
    first_stamp=dialog.last_preview_timestamp
    dialog.refresh_preview()
    assert dialog.last_preview_timestamp!=first_stamp
    for count in (0,2):
        service.engine.count=count
        sample=service.enrollment_sample(1)
        assert f'liczba twarzy: {count}' in sample['diagnostic']
        assert '120 × 80' in sample['diagnostic']
        dialog.show_sample(sample)
        assert not dialog.capture.isEnabled() and not dialog.save.isEnabled()
        dialog.accept()
        assert dialog.result()!=QDialog.Accepted
    service.engine.count=1
    dialog.show_sample(service.enrollment_sample(1))
    assert dialog.capture.isEnabled() and not dialog.save.isEnabled()
    dialog.capture_face()
    assert dialog.scan is not None and not dialog.save.isEnabled()
    scan=dialog.scan
    sample=service.enrollment_sample(1)
    sample.update(frame_timestamp=scan.deadline-1,sharpness=100,smile_width=0)
    dialog.show_sample(sample)
    dialog.advance_scan(scan.deadline)
    assert 'Uśmiechnij się' in dialog.saved.text() and not dialog.save.isEnabled()
    dialog.advance_scan(scan.deadline)
    assert dialog.save.isEnabled()
    conflict=FaceConflict([(2,'Another Person',90,b'example')])
    parent.db.save_person.side_effect=[DuplicatePerson('Osoba już istnieje'),conflict,conflict,None]
    dialog.accept()
    assert not dialog.closed and 'już istnieje' in dialog.saved.text()
    monkeypatch.setattr(dialog,'confirm_conflict',lambda error:False)
    dialog.accept()
    assert not dialog.closed and dialog.save.isEnabled() and dialog.pin.text()=='5937'
    monkeypatch.setattr(dialog,'confirm_conflict',lambda error:True)
    dialog.accept()
    assert parent.db.save_person.call_args.kwargs['approved']==conflict.approval
    assert dialog.result()==QDialog.Accepted
    assert not dialog.preview_timer.isActive() and not dialog.timer.isActive()
    assert messages and not any('5937' in m for m in messages)
    assert len(dialog.captured[1])==1 and np.array_equal(dialog.captured[1][0],[1,0])
    dialog.reset_capture()
    assert dialog.captured is None and not dialog.save.isEnabled()
    with pytest.raises(ValueError):
        Database({}).save_person(1,'No','Face',pin='5937')
    for invalid in (None,np.array([float('nan')]),np.array([0,0])):
        with pytest.raises(ValueError):
            Database.validate_embeddings('test',invalid)
    dialog.close();parent.close()
    globals()['_qt_app']=app


def test_pin_keyboard_after_async_refresh(tmp_path,monkeypatch):
    from PySide6 import QtWidgets as W,QtCore as C,QtTest
    from accesscontrol import gui
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{})
    app=W.QApplication.instance() or W.QApplication([])
    window=gui.MainWindow()
    window.timer.stop()
    service=AccessService(DBStub(),{})
    service.pending={'expires':time.monotonic()+60}
    window.service=service
    window.db=DBStub()
    window.show();window.tabs.setCurrentIndex(0);window.activateWindow()
    monkeypatch.setattr(window,'refresh',lambda:None)
    window.busy=True;window.apply_permissions()
    window.busy=False
    window.show_result(dict(outcome='pending',reason='face_pin'))
    window.apply_permissions();app.processEvents()
    assert window.pin_input.hasFocus()
    QtTest.QTest.keyClicks(window.pin_input,'593')
    QtTest.QTest.keyClick(window.pin_input,C.Qt.Key_7,C.Qt.KeypadModifier)
    assert window.pin_input.text()=='5937'
    QtTest.QTest.keyClick(window.pin_input,C.Qt.Key_Backspace)
    assert window.pin_input.text()=='593'
    key=next(b for b in window.pin_panel.findChildren(W.QPushButton) if b.text()=='7')
    QtTest.QTest.mouseClick(key,C.Qt.LeftButton)
    assert window.pin_input.hasFocus() and window.pin_input.text()=='5937'
    submitted=[]
    monkeypatch.setattr(window,'run',lambda work,done:submitted.append(window.pin_input.text()) or work())
    service.submit_pin=lambda pin:submitted.append(pin)
    QtTest.QTest.keyClick(window.pin_input,C.Qt.Key_Return)
    assert submitted[-1]=='5937'
    service.pending=None
    window.close();window.deleteLater()
    C.QCoreApplication.sendPostedEvents(None,C.QEvent.DeferredDelete)
    globals()['_qt_app']=app


def test_camera_black_frames_and_retry_messages(tmp_path,monkeypatch):
    import numpy as np
    import threading
    from accesscontrol.cameras import Camera,is_nearly_black,is_blank_camera_frame
    from accesscontrol import gui
    from PySide6 import QtWidgets as W,QtCore as C
    assert is_nearly_black(np.zeros((80,120,3),dtype=np.uint8))
    assert not is_nearly_black(np.full((80,120,3),80,dtype=np.uint8))
    for level in (0,40,128,200):
        assert is_blank_camera_frame(np.full((80,120,3),level,dtype=np.uint8))
    assert not is_blank_camera_frame(np.full((80,120,3),255,dtype=np.uint8))
    assert not is_blank_camera_frame(np.full((80,120,3),(40,120,200),dtype=np.uint8))
    scene=np.random.default_rng(7).integers(0,255,(80,120,3),dtype=np.uint8)
    assert not is_blank_camera_frame(scene)
    camera=Camera.__new__(Camera)
    camera._lock=threading.Lock();camera.last_frame=time.monotonic()
    camera.frame=np.zeros((80,120,3),dtype=np.uint8)
    camera.ever_online=True;camera.error='';camera.device={'id':1,'name':'Test'}
    camera.configuring=False;camera.actual_mode=None;camera.actual_autofocus=None
    camera.measured_fps=0.0;camera.mode_warning=''
    camera.image_issue='dark'
    assert camera.snapshot()['state']=='obscured'
    assert camera.snapshot()['frame'] is None
    service=AccessService(DBStub(),{})
    service.cameras=[camera,camera]
    assert not service.pin_only(DEFAULT_SETTINGS)
    from types import SimpleNamespace
    service.engine=SimpleNamespace(identifier='test',extract_details=lambda frame:(0,None,[]))
    assert service.enrollment_sample(1)['reason']=='Nie wykryto twarzy, sprawdź czy kamera jest włączona'
    camera.image_issue='dark_pending'
    assert service.enrollment_sample(1)['reason']=='Nie wykryto twarzy, sprawdź czy kamera jest włączona'
    camera.image_issue=None;camera.frame[:]=255
    assert service.enrollment_sample(1)['reason']=='Nie wykryto twarzy'
    camera.image_issue=None;camera.frame[:]=80
    assert camera.snapshot()['frame'] is not None
    camera.last_frame=time.monotonic()-10
    assert camera.snapshot()['state']=='unavailable'
    assert service.pin_only(DEFAULT_SETTINGS)
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{})
    app=W.QApplication.instance() or W.QApplication([])
    window=gui.MainWindow()
    recorded=[]
    monkeypatch.setattr(window,'log',lambda text,*args: recorded.append(text))
    for reason,phrase in [('camera_unavailable','Kamera niedostępna'),('camera_image_blocked','Nie wykryto twarzy, sprawdź czy kamera jest włączona'),('no_usable_face','Nie wykryto twarzy'),('multiple_faces','więcej niż jedną')]:
        window.show_result(dict(outcome='retry',reason=reason))
        assert window.screen.text()=='Odmowa dostępu'
        assert gui.label(reason) in recorded[-1]
    for outcome,reason in [('denied','spoof_suspected'),('retry','antispoof_uncertain'),('denied','unknown_person')]:
        window.show_result(dict(outcome=outcome,reason=reason))
        assert window.screen.text()=='Odmowa dostępu'
        assert gui.label(reason) in recorded[-1]
    window.close();window.deleteLater()
    C.QCoreApplication.sendPostedEvents(None,C.QEvent.DeferredDelete)
    globals()['_qt_app']=app


def test_saved_cameras_restart_by_identity(tmp_path,monkeypatch):
    from PySide6 import QtWidgets as W,QtCore as C
    from accesscontrol import gui
    app=W.QApplication.instance() or W.QApplication([])
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{})
    window=gui.MainWindow();window.timer.stop()
    window.service=AccessService(DBStub(),{})
    window.permissions={'settings.manage'}
    saved={'id':1,'identifier':'wanted','name':'Saved camera','index':0}
    window.config={'cameras':[saved],'single_camera_test':True}
    monkeypatch.setattr(window,'run',lambda work,done:done(work()))
    starts=[]
    monkeypatch.setattr(window,'start_cameras',lambda:starts.append(window.camera_a.currentData()))
    monkeypatch.setattr(gui,'detect_devices',lambda:[dict(saved,index=2)])
    window.restore_saved_cameras()
    assert starts==['wanted'] and window.single_camera.isChecked()
    starts.clear()
    monkeypatch.setattr(gui,'detect_devices',lambda:[dict(saved,identifier='other')])
    window.restore_saved_cameras()
    assert not starts
    window.close();window.deleteLater()
    C.QCoreApplication.sendPostedEvents(None,C.QEvent.DeferredDelete)
    globals()['_qt_app']=app


def test_antispoof_blocks_photo_uncertainty_and_repeated_frames():
    import numpy as np
    from accesscontrol.antispoof import FrameGate
    gate=FrameGate()
    observation=dict(face(95),camera_id=1,antispoof={'state':'live'})
    assert not gate.update(observation,1.0)
    assert not gate.update(observation,1.0)
    assert not gate.update(observation,1.2)
    assert not gate.update(observation,1.4)
    assert not gate.update(observation,1.6)
    assert gate.update(observation,1.8)
    assert not gate.update(dict(observation,user_id=2),2.0)
    class Camera:
        def snapshot(self,_):
            return dict(state='online',frame=np.random.default_rng(42).integers(0,255,(80,80,3),dtype=np.uint8),device={'id':1},timestamp=time.monotonic())
    class Engine:
        identifier='test'
        def observe(self,*args):
            return dict(face(95),camera_id=1,box=(10,10,40,40))
    class PAD:
        state='spoof'
        def evaluate(self,*args):
            return dict(state=self.state)
    db=DBStub()
    db.settings=lambda:(1,dict(DEFAULT_SETTINGS,scan_timeout_seconds=1.5))
    db.templates=lambda _:[object()]
    service=AccessService(db,{'single_camera_test':True})
    service.cameras=[Camera()]
    service.engine=Engine()
    service.antispoof=PAD()
    assert service.scan()==dict(outcome='denied',reason='spoof_suspected')
    assert service.pending is None
    service.antispoof.state='uncertain'
    assert service.scan()==dict(outcome='retry',reason='antispoof_uncertain')
    assert service.pending is None
    service.antispoof.state='live'
    assert service.scan()['outcome']=='granted'
    service.engine.observe=lambda *args:dict(face(70),camera_id=1,box=(10,10,40,40))
    result=service.scan()
    assert result['outcome']=='pending' and service.pending['pad_verified']
    service.cancel_pending()
    states=iter(['live','uncertain','live','live','live','live','live'])
    service.antispoof.evaluate=lambda *args:dict(state=next(states))
    assert service.scan()==dict(outcome='retry',reason='antispoof_uncertain')
    assert service.pending is None


def test_antispoof_model_integrity_and_preprocessing(tmp_path):
    import numpy as np
    from accesscontrol.antispoof import AntiSpoofEngine,face_blob
    with pytest.raises(ValueError):
        AntiSpoofEngine(tmp_path/'missing.onnx')
    path=tmp_path/'wrong.onnx'
    path.write_bytes(b'wrong model')
    with pytest.raises(ValueError):
        AntiSpoofEngine(path)
    frame=np.full((120,120,3),(10,100,200),dtype=np.uint8)
    blob=face_blob(frame,(40,40,40,40))
    assert blob.shape==(1,3,80,80)
    assert list(blob[0,:,0,0])==[10,100,200]


def test_model_directory_ignores_saved_paths_and_working_directory(tmp_path,monkeypatch):
    from accesscontrol import config
    monkeypatch.setattr(config.sys,'frozen',True,raising=False)
    exe=tmp_path/'moved'/'FaceAccessControl.exe'
    monkeypatch.setattr(config.sys,'executable',str(exe))
    monkeypatch.chdir(tmp_path)
    assert config.model_directory()==exe.parent/'models'
    monkeypatch.setattr(config,'APP_DIR',tmp_path/'settings')
    config.save_config(dict(server='test',detector_path='old',recognizer_path='old'))
    assert config.load_config()=={'server':'test','doorbell_sound_path':config.DEFAULT_DOORBELL_SOUND}


def test_face_pin_requires_explicit_antispoof_confirmation():
    db=DBStub()
    service=AccessService(db,{})
    service.pending=dict(aid=1,method='face_pin',settings=DEFAULT_SETTINGS,expires=time.monotonic()+60)
    assert service.submit_pin('5937')['outcome']=='denied'
    assert not db.submitted
    assert service.pending is None
