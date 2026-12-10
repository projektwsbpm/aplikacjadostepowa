from accesscontrol.input_guard import StartRequestGuard


def test_spam_window_deduplication_and_quiet_rearm():
    now=[0.0]
    guard=StartRequestGuard(lambda:now[0])
    for t in [0,2,4,6]:
        now[0]=t
        assert not guard.press()
    now[0]=10
    assert guard.press()
    for t in [11,20,30,40,50]:
        now[0]=t
        assert not guard.press()
    for t in [80,81,82,83]:
        now[0]=t
        assert not guard.press()
    now[0]=84
    assert guard.press()
    fresh=StartRequestGuard(lambda:now[0])
    for t in [0,3,6,9,12]:
        now[0]=t
        assert not fresh.press()


def test_button_and_space_count_while_busy_without_new_scan(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from PySide6 import QtWidgets as W,QtCore as C,QtTest as T
    from accesscontrol import gui
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    monkeypatch.setattr(gui,'load_config',lambda:{})
    app=W.QApplication.instance() or W.QApplication([])
    window=gui.MainWindow()
    window.timer.stop()
    alerts=[]
    window.db=SimpleNamespace(record_start_spam=lambda:alerts.append(1))
    window.service=SimpleNamespace(pending=None,active_attempt=1,cameras=[],stop_cameras=lambda:None)
    window.busy=True
    window.apply_permissions()
    window.tabs.setCurrentIndex(0)
    def run(work,success=None,exclusive=True):
        assert exclusive is False
        result=work()
        if success: success(result)
    monkeypatch.setattr(window,'run',run)
    before=window.screen.text()
    for i in range(10):
        if i%2:
            T.QTest.keyPress(window.screen,C.Qt.Key_Space)
            T.QTest.keyRelease(window.screen,C.Qt.Key_Space)
        else: window.scan_button.click()
    assert alerts==[1]
    assert window.screen.text()==before
    window.busy=False
    window.close();window.deleteLater()
    C.QCoreApplication.sendPostedEvents(None,C.QEvent.DeferredDelete)
    globals()['_qt_app']=app
