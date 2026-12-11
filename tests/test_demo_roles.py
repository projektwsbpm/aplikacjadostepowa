from types import SimpleNamespace
import pytest

from accesscontrol.config import DEFAULT_SETTINGS
from accesscontrol.demo_roles import access_result
from accesscontrol.service import AccessService


def test_service_scan_logs_both_camera_failures_without_access_attempt():
    logged=[]
    db=SimpleNamespace(permissions=lambda operator:{'service.mode'} if operator==7 else set(),
        record_event=lambda kind,details,**kw:logged.append((kind,details)))
    service=AccessService(db,{})
    service.engine=object()
    service.antispoof=object()
    service.snapshots=lambda settings:[
        {'device':{'name':'A'},'frame':None,'image_issue':'dark'},
        {'device':{'name':'B'},'frame':None},
    ]
    with pytest.raises(PermissionError):
        service.service_scan(8,DEFAULT_SETTINGS)
    failures=service.service_scan(7,DEFAULT_SETTINGS)
    assert failures==[
        {'camera':'A','reason':'camera_scan_obscured'},
        {'camera':'B','reason':'camera_unavailable'},
    ]
    assert logged==[('service_scan_failed',failure) for failure in failures]


def test_security_distinguishes_conditional_grants_from_other_decisions():
    assert access_result({'decision':'granted','method':'face'})=='granted'
    for method in ('pin','face_pin'):
        assert access_result({'decision':'granted','method':method})=='conditional'
    assert access_result({'decision':'denied','method':'pin'})=='denied'
    assert access_result({'decision':'retry','method':'face'})=='incomplete'


def test_demo_switch_clears_previews_and_limits_visible_logs(tmp_path,monkeypatch):
    from PySide6 import QtWidgets as W
    from accesscontrol import gui
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{})
    app=W.QApplication.instance() or W.QApplication([])
    window=gui.MainWindow()
    window.timer.stop()
    operators=[
        {'id':7,'display_name':'Serwis','role_name':'Service'},
        {'id':8,'display_name':'Ochrona','role_name':'Security'},
    ]
    window.db=SimpleNamespace(online=True,zones=lambda:[dict(id=1,name='Recepcja'),dict(id=2,name='Biura')],operators=lambda:operators,
        permissions=lambda operator:{'service.mode'} if operator==7 else {'history.view','security.alerts'},
        settings=lambda:(1,DEFAULT_SETTINGS),events=lambda *args,**kw:[],
        history=lambda *args:[dict(started_at='2026-12-05T12:00:00+00:00',first_name='Test',
            last_name='Osoba',zone_id=2,decision='granted',method='face_pin',reason_code='pin_match')],
        security_alerts=lambda *args:[])
    def run_inline(work,callback,**kwargs):
        callback(work())
        window.apply_permissions()
    window.run=run_inline
    window.refresh()
    window.tabs.setCurrentIndex(0)
    window.apply_permissions()
    assert not window.service_banner.isHidden() and window.service_preview_timer.isActive()
    assert not window.tabs.isTabVisible(1) and not window.tabs.isTabVisible(2)
    assert window.tabs.isTabVisible(window.diagnostics_index)
    window.log('Dane firmowe z logu administratora')
    window.show_health_event('database_offline','error')
    assert 'Dane firmowe' not in window.service_terminal.toPlainText()
    assert 'SQL offline' in window.service_terminal.toPlainText()
    window.show_service_result([{'camera':'A','reason':'camera_unavailable'},
                                {'camera':'B','reason':'no_usable_face'}])
    assert 'Kamera niedostępna' in window.screen.text()
    assert 'B —' in window.service_terminal.toPlainText()
    window.accounts.setCurrentIndex(window.accounts.findData(8))
    assert window.tabs.currentIndex()==window.security_index
    assert window.security_view.attempt_table.item(0,2).text()=='2 — Biura'
    assert window.security_view.attempt_table.item(0,3).text()=='Dopuszczono warunkowo'
    assert window.service_banner.isHidden() and window.service_preview.isHidden()
    assert not window.service_preview_timer.isActive()
    assert window.tabs.isTabVisible(window.security_index) and not window.tabs.isTabVisible(window.diagnostics_index)
    window.close()
