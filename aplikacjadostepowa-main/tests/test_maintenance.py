import os
import time
import pytest
from accesscontrol.maintenance import run_isolated, initialize_database, smoke_test


def _crash_worker(channel):
    channel.send(('progress','sprawdzanie schematu'))
    os._exit(23)


def _hung_worker(channel):
    time.sleep(20)


def test_worker_success_native_exit_and_timeout():
    smoke_test()
    stages=[]
    with pytest.raises(RuntimeError,match='0x00000017'):
        run_isolated(_crash_worker,progress=stages.append)
    assert stages==['sprawdzanie schematu']
    with pytest.raises(TimeoutError):
        run_isolated(_hung_worker,timeout=0.3)


def test_initialization_errors_and_stages_survive_worker(tmp_path,monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    stages=[]
    with pytest.raises(RuntimeError):
        initialize_database({'database':'invalid-name'},'private-test-password',progress=stages.append)
    log=(tmp_path/'FaceAccessControl'/'sql-initialization.log').read_text(encoding='utf-8')
    assert 'sprawdzanie parametrów' in log
    assert 'błąd inicjalizacji' in log
    assert 'private-test-password' not in log
    assert len(stages)>=3


def test_gui_initialization_retains_connection_on_worker_failure(tmp_path,monkeypatch):
    from PySide6 import QtWidgets as W
    from accesscontrol import gui
    monkeypatch.setattr(gui,'load_config',lambda:{})
    monkeypatch.setattr(gui,'APP_DIR',tmp_path)
    app=W.QApplication.instance() or W.QApplication([])
    w=gui.MainWindow()
    w.server.setText('test-server');w.database.setText('ExistingDatabase')
    previous=object();w.db=previous
    def fail(*args): raise RuntimeError('Proces inicjalizacji SQL zakończył się awaryjnie')
    monkeypatch.setattr(gui,'initialize_database',fail)
    work=[]
    w.run=lambda callback,done:work.append(callback)
    w.initialize_db()
    with pytest.raises(RuntimeError):work[0]()
    assert w.db is previous
    assert 'żądanie inicjalizacji' in w.terminal.toPlainText()
    w.db=None;w.timer.stop();w.close()


def test_windows_broken_pipe_after_success(monkeypatch):
    from accesscontrol import maintenance
    context=maintenance.multiprocessing.get_context('spawn')
    class WindowsPipe:
        finished=False
        def __init__(self, pipe): self.pipe=pipe
        def poll(self, timeout=0):
            if self.finished: raise BrokenPipeError('writer closed')
            return self.pipe.poll(timeout)
        def recv(self):
            message=self.pipe.recv()
            self.finished=message[0]=='ok'
            return message
        def close(self): self.pipe.close()
    class WindowsContext:
        def Pipe(self, **kwargs):
            receiver,sender=context.Pipe(**kwargs)
            return WindowsPipe(receiver),sender
        def Process(self, **kwargs): return context.Process(**kwargs)
    monkeypatch.setattr(maintenance.multiprocessing,'get_context',lambda _:WindowsContext())
    smoke_test()
