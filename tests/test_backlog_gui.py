import os
import pytest


def test_admin_tab_visibility_and_demo_lifecycle(monkeypatch,tmp_path):
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from PySide6 import QtWidgets as W
    from accesscontrol import gui
    from accesscontrol.demo_storage import DemoDatabase
    app=W.QApplication.instance() or W.QApplication([])
    monkeypatch.setattr(gui,'load_config',lambda:{})
    monkeypatch.setattr(gui,'load_password',lambda _: '')
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    window=gui.MainWindow(startup=False)
    try:
        window.timer.stop()
        db=DemoDatabase({});window.db=db;window.demo_active=True;window.config=dict(db.config)
        window.operator_list=db.operators()
        window.accounts.blockSignals(True)
        for account in window.operator_list:window.accounts.addItem(account['display_name'],account['id'])
        window.accounts.blockSignals(False)
        def select(name):
            account=next(a for a in window.operator_list if a['role_name']==name)
            window.accounts.blockSignals(True);window.accounts.setCurrentIndex(window.accounts.findData(account['id']));window.accounts.blockSignals(False)
            window.permissions=db.permissions(account['id']);window.apply_permissions()
        select('Administrator')
        assert not window.tabs.isTabVisible(window.security_index)
        assert not window.tabs.isTabVisible(window.reception_index)
        assert window.tabs.isTabVisible(window.availability_index)
        select('Reception')
        window.device_mode.setCurrentIndex(window.device_mode.findData('reception'))
        assert window.tabs.isTabVisible(window.reception_index)
        assert not window.tabs.isTabVisible(1)
        assert not window.tabs.isTabVisible(window.availability_index)
        select('Security')
        window.device_mode.setCurrentIndex(window.device_mode.findData('security_station'))
        assert window.tabs.isTabVisible(window.security_index)
        assert not window.tabs.isTabVisible(window.reception_index)
    finally:window.close()
