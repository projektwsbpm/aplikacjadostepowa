"""Participant UI: no SQL, management screens, zone selection or role switching."""
import base64
import json
import os
import queue
import socket
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QGridLayout, QLabel, QPushButton, QLineEdit
from .terminal_transport import TerminalConnection
from .intercom_discovery import discover


def bundle_dir():
    return Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent


class Bus(QObject):
    status = Signal(dict)
    error = Signal(str)
    connected = Signal(str)


class TerminalWorker:
    def __init__(self, bus, profile):
        self.bus, self.profile = bus, profile
        self.stop = threading.Event()
        self.commands = queue.Queue(10)
        self.cameras = []
        self.path = Path(os.getenv('LOCALAPPDATA', str(Path.home()/'.local/share')))/'FaceAccessManipulator'/profile['certificate_sha256']/ 'device.json'
        self.device = json.loads(self.path.read_text('utf-8')) if self.path.exists() else {}
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def enqueue(self, action, data=None):
        try: self.commands.put_nowait((action,data or {}))
        except queue.Full: self.bus.error.emit('Poczekaj na zakończenie operacji.')

    def run(self):
        from .cameras import Camera, detect_devices
        import cv2
        try:
            devices = detect_devices()[:2]
            if not devices:
                raise ValueError('Nie znaleziono kamery. Podłącz kamerę i uruchom manipulator ponownie.')
            self.cameras = [Camera(dict(d,id=i+1)) for i,d in enumerate(devices)]
        except Exception as exc:
            self.bus.error.emit(str(exc))
            return
        while not self.stop.is_set():
            try:
                host = discover(self.profile['port'],self.profile['invitation'],self.stop)
                conn = TerminalConnection(host,self.profile)
                if not self.device:
                    self.device = conn.request('join',dict(invitation=self.profile['invitation'],name=socket.gethostname()))
                    self.path.parent.mkdir(parents=True,exist_ok=True)
                    tmp = self.path.with_suffix('.tmp')
                    tmp.write_text(json.dumps(self.device),encoding='utf-8')
                    tmp.replace(self.path)
                def request(action, data=None):
                    return conn.request(action, dict(data or {}, controller_id=self.device['controller_id']), self.device['token'])
                request('connect',{'camera_count':len(self.cameras)})
                # Clear old results and any unfinished attempt on every reconnect.
                request('cancel')
                while not self.commands.empty():
                    self.commands.get_nowait()
                self.bus.connected.emit(self.device['controller_id'])
                while not self.stop.is_set():
                    started = time.monotonic()
                    frames = []
                    for camera in self.cameras:
                        frame = camera.snapshot()['frame']
                        if frame is None:
                            frames.append(None)
                            continue
                        h,w = frame.shape[:2]
                        scale = min(1, 960/max(h,w))
                        if scale<1: frame = cv2.resize(frame,(int(w*scale),int(h*scale)))
                        ok, jpeg = cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,85])
                        frames.append(base64.b64encode(jpeg).decode() if ok else None)
                    request('frames',{'frames':frames})
                    try: action,data = self.commands.get_nowait()
                    except queue.Empty: action = None
                    if action:
                        try: request(action,data)
                        except ConnectionError as exc:
                            self.bus.error.emit(str(exc))
                    self.bus.status.emit(request('status'))
                    self.stop.wait(max(0,.1-(time.monotonic()-started)))
            except Exception as exc:
                self.bus.error.emit('Brak połączenia z centralą: '+str(exc))
                self.stop.wait(2)
        for camera in self.cameras:
            camera.stop()


class TerminalWindow(QWidget):
    def __init__(self, smoke=False):
        super().__init__()
        self.setWindowTitle('Face Access — Manipulator')
        self.resize(540,720)
        self.setStyleSheet('QWidget{background:#15202b;color:#f5f7fa;font-size:20px} QPushButton{background:#304458;border:1px solid #6c859b;border-radius:8px;padding:12px} QPushButton:disabled{color:#7b8995} QLineEdit{background:#243445;padding:12px}')
        layout = QVBoxLayout(self)
        self.identity = QLabel('Łączenie z centralą…')
        self.identity.setWordWrap(True)
        self.identity.setStyleSheet('font-size:13px')
        layout.addWidget(self.identity)
        self.message = QLabel('Uruchamianie manipulatora…')
        self.message.setWordWrap(True)
        self.message.setMinimumHeight(130)
        layout.addWidget(self.message)
        self.start = QPushButton('Rozpocznij próbę wejścia')
        layout.addWidget(self.start)
        self.pin = QLineEdit()
        self.pin.setEchoMode(QLineEdit.Password)
        self.pin.setMaxLength(32)
        self.pin.setReadOnly(True)
        layout.addWidget(self.pin)
        grid = QGridLayout()
        self.digits = []
        for i,text in enumerate(['1','2','3','4','5','6','7','8','9','⌫','0','OK']):
            button=QPushButton(text)
            button.clicked.connect(lambda checked=False,t=text:self.key(t))
            grid.addWidget(button,i//3,i%3)
            self.digits.append(button)
        layout.addLayout(grid)
        self.cancel = QPushButton('Anuluj')
        layout.addWidget(self.cancel)
        self.bell = QPushButton('🔔 Dzwonek')
        layout.addWidget(self.bell)
        self.bus = Bus()
        self.worker = None
        self.connected = False
        self.error_until = 0
        self.bus.status.connect(self.show_status)
        self.bus.error.connect(self.error)
        self.bus.connected.connect(self.on_connected)
        self.start.clicked.connect(lambda:self.send('start'))
        self.cancel.clicked.connect(lambda:self.send('cancel'))
        self.bell.clicked.connect(self.ring)
        self.disable()
        self.watchdog = QTimer(self)
        self.watchdog.timeout.connect(self.check_connection)
        self.watchdog.start(500)
        self.last_status = 0
        if not smoke:
            try:
                profile=json.loads((bundle_dir()/'terminal-profile.json').read_text('utf-8'))
                self.worker=TerminalWorker(self.bus,profile)
            except Exception as exc:
                self.error('Brak poprawnej paczki uczestnika. Poproś prowadzącego o eksport z centrali. '+str(exc))

    def disable(self):
        for widget in [self.start,self.cancel,self.bell,*self.digits]: widget.setEnabled(False)
        self.pin.clear()

    def check_connection(self):
        if self.connected and time.monotonic()-self.last_status>4:
            self.connected=False
            self.disable()
            self.message.setText('Utracono połączenie z centralą. Dostęp zablokowany.')
            self.message.setStyleSheet('color:#ff7373;font-size:24px;font-weight:bold')

    def on_connected(self,cid):
        self.identity.setText('Manipulator: '+cid+'\nStrefę przypisuje prowadzący w administracji.')
        self.last_status=time.monotonic()
        self.connected=True
        self.error_until=0

    def show_status(self,state):
        from .polish import label
        self.last_status=time.monotonic()
        self.connected=True
        pending=state.get('outcome')=='pending'
        busy=state.get('busy',False)
        self.start.setEnabled(not busy and not pending)
        self.cancel.setEnabled(busy or pending)
        self.bell.setEnabled(True)
        for button in self.digits: button.setEnabled(pending and not busy)
        if not pending:self.pin.clear()
        if time.monotonic()<self.error_until:return
        outcome=state.get('outcome')
        text=label(state.get('reason',''))
        if pending: text+='\nPozostało: '+str(state['pin_seconds'])+' s'
        color='#74e6a3' if outcome=='granted' else '#ff7373' if outcome in ('denied','error','retry') else '#f5f7fa'
        self.message.setStyleSheet(f'color:{color};font-size:24px;font-weight:bold')
        self.message.setText(text)

    def error(self,text):
        self.error_until=time.monotonic()+3
        self.message.setStyleSheet('color:#ff7373;font-size:24px;font-weight:bold')
        self.message.setText(text)
        if text.startswith('Brak połączenia'):
            self.connected=False
            self.disable()

    def send(self,action,data=None):
        if self.worker and self.connected:
            self.worker.enqueue(action,data)
            if action in ('pin','cancel'):self.pin.clear()

    def key(self,text):
        if text=='OK':self.send('pin',{'pin':self.pin.text()})
        elif text=='⌫':self.pin.setText(self.pin.text()[:-1])
        else:self.pin.setText((self.pin.text()+text)[:32])

    def ring(self):
        self.send('bell')
        sound=bundle_dir()/'sounds'/'doorbell.wav'
        if sound.exists() and sys.platform=='win32':
            import winsound
            winsound.PlaySound(str(sound),winsound.SND_FILENAME|winsound.SND_ASYNC)

    def closeEvent(self,event):
        if self.worker:self.worker.stop.set()
        event.accept()


def main():
    app=QApplication(sys.argv)
    window=TerminalWindow('--smoke-test' in sys.argv)
    window.show()
    if '--smoke-test' in sys.argv:QTimer.singleShot(100,app.quit)
    return app.exec()
