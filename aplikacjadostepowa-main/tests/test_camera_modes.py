import threading
import time
import cv2
import numpy as np
import pytest
from accesscontrol.camera_modes import configure_capture, normalize_formats
from accesscontrol.cameras import Camera
from accesscontrol.service import AccessService
from accesscontrol.config import DEFAULT_SETTINGS


class Capture:
    def __init__(self, fail_large=False, negotiate=False, af_accept=True):
        self.values={cv2.CAP_PROP_FRAME_WIDTH:640,cv2.CAP_PROP_FRAME_HEIGHT:480,
                     cv2.CAP_PROP_FPS:30,cv2.CAP_PROP_FOURCC:0,cv2.CAP_PROP_AUTOFOCUS:0}
        self.fail_large=fail_large;self.negotiate=negotiate;self.af_accept=af_accept
    def set(self,key,value):
        if key==cv2.CAP_PROP_AUTOFOCUS and not self.af_accept:return False
        if not self.negotiate or key==cv2.CAP_PROP_AUTOFOCUS:self.values[key]=value
        return True
    def get(self,key):return self.values[key]
    def read(self):
        w,h=int(self.values[cv2.CAP_PROP_FRAME_WIDTH]),int(self.values[cv2.CAP_PROP_FRAME_HEIGHT])
        return (False,None) if self.fail_large and w>640 else (True,np.zeros((h,w,3),dtype=np.uint8))


def test_advertised_combinations_not_cross_product():
    formats=[dict(width=640,height=-480,min_framerate=30,max_framerate=15,media_type_str='MJPG'),
             dict(width=1920,height=1080,min_framerate=10,max_framerate=5,media_type_str='YUY2')]
    modes=normalize_formats(formats+formats)
    assert len(modes)==7
    assert {m['fps'] for m in modes if m['width']==1920}=={5,10}
    assert all(m['height']>0 for m in modes)


def test_negotiation_rollback_and_unconfirmed_autofocus():
    requested={'mode':dict(width=1280,height=720,fps=60),'autofocus':True}
    actual,focus,warning=configure_capture(Capture(negotiate=True,af_accept=False),requested)
    assert actual['width']==640 and focus is None
    assert 'inne parametry' in warning and 'autofokusa' in warning
    actual,focus,warning=configure_capture(Capture(fail_large=True),requested)
    assert actual['width']==640 and actual['fps']==30 and focus is True
    assert 'przywrócono' in warning
    class ThrowingCapture(Capture):
        def set(self,key,value):
            if key==cv2.CAP_PROP_FRAME_WIDTH and value>640:
                raise cv2.error('Driver rejected mode')
            return super().set(key,value)
    actual,_,warning=configure_capture(ThrowingCapture(),requested)
    assert actual['width']==640 and 'przywrócono' in warning


def test_configuration_failure_never_enables_pin_only(monkeypatch):
    monkeypatch.setattr(threading.Thread,'start',lambda self:None)
    camera=Camera(dict(id=1,index=0,identifier='test',capture={}))
    camera.ever_online=True
    camera.last_frame=time.monotonic()-10
    service=AccessService(None,{})
    service.cameras=[camera,camera]
    assert not service.pin_only(DEFAULT_SETTINGS)
    camera.configuring=False
    assert service.pin_only(DEFAULT_SETTINGS)
    camera.configure({'mode':dict(width=1280,height=720,fps=30)})
    assert not service.pin_only(DEFAULT_SETTINGS)


def test_reconfigure_reuses_cameras_and_does_not_alias_preferences(monkeypatch):
    monkeypatch.setattr(threading.Thread,'start',lambda self:None)
    devices=[dict(id=i,index=i,identifier=str(i),capture={}) for i in (0,1)]
    service=AccessService(None,{})
    service.start_cameras(devices)
    a,b=service.cameras
    devices[0]['capture']={'autofocus':True}
    assert a.device['capture']=={}
    service.start_cameras(devices)
    assert service.cameras==[a,b]
    assert a._pending_settings=={'autofocus':True}
    assert b._pending_settings is None
    assert not b._stop.is_set()


def test_gui_camera_choice_persists_and_restores(tmp_path,monkeypatch):
    from PySide6 import QtWidgets as W
    from accesscontrol import gui
    monkeypatch.setattr(gui,'load_config',lambda:{})
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    saved=[]
    monkeypatch.setattr(gui,'save_config',lambda config:saved.append(config.copy()))
    app=W.QApplication.instance() or W.QApplication([])
    window=gui.MainWindow()
    device=dict(id=1,index=0,name='Camera test',identifier='Camera test::0')
    window.devices=[device]
    window.camera_a.addItem(device['name'],device['identifier'])
    mode=dict(width=1280,height=720,fps=30,subtype='MJPG')
    monkeypatch.setattr(gui,'probe_capabilities',lambda d:dict(modes=[mode],autofocus=dict(supported=True,manual=True,current=False),error=''))
    window.run=lambda work,success:success(work())
    def accept(dialog):
        combos=dialog.findChildren(gui.ComboBox)
        combos[0].setCurrentIndex(1)
        combos[1].setCurrentIndex(1)
        return W.QDialog.Accepted
    monkeypatch.setattr(W.QDialog,'exec',accept)
    window.camera_options(window.camera_a)
    assert window.camera_profile(device['identifier'])==dict(mode=mode,autofocus=True)
    assert saved[-1]['camera_profiles'][device['identifier']]['mode']==mode
    assert '1280' in window.camera_profile_labels[0][1].text()
    assert window.camera_profile('unknown')=={}
    window.timer.stop();window.close()


def test_50_fps_only_within_the_same_format_range():
    modes=normalize_formats([
        dict(width=640,height=480,min_framerate=60,max_framerate=15,media_type_str='MJPG'),
        dict(width=1920,height=1080,min_framerate=30,max_framerate=15,media_type_str='MJPG')])
    candidates=[m for m in modes if m['fps']==50]
    assert len(candidates)==1 and candidates[0]['width']==640
    assert candidates[0]['range_candidate'] is True
    actual,_,warning=configure_capture(Capture(negotiate=True),{'mode':candidates[0]})
    assert actual['fps']==30 and 'inne parametry' in warning
