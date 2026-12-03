# INSTALL: py -m pip install -r requirements.txt
# BUILD: powershell -ExecutionPolicy Bypass -File build_calibration.ps1
"""Read-only, single-person SFace calibration companion."""
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal, Qt, QTimer, QSize
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QComboBox, QPushButton, QProgressBar, QPlainTextEdit, QFileDialog, QMessageBox,
    QDoubleSpinBox, QInputDialog, QLineEdit, QSizePolicy)
from accesscontrol.config import load_config, load_password, model_directory, camera_profile
from accesscontrol.database import Database, rows
from accesscontrol.cameras import Camera, FaceEngine, detect_devices
from accesscontrol.camera_modes import DEFAULT_MODE, mode_text, probe_capabilities
from accesscontrol.calibration_report import REPORT_FORMAT
from accesscontrol.antispoof import AntiSpoofEngine, MODEL_NAME
from accesscontrol.rules import raw_score, score_percent

VERSION = '1.1.0'
DURATION = 30
INTERVAL = 0.3


def summarize(samples, margin):
    scores = [s['score'] for s in samples if s['accepted']]
    if not scores:
        return {'accepted': 0, 'proposed_threshold': None}
    minimum = min(scores)
    return dict(accepted=len(scores), minimum=minimum, median=float(np.median(scores)),
                maximum=max(scores), proposed_threshold=round(max(0, minimum-margin), 2)
                if len(scores) >= 20 else None, margin=margin)


class Task(QThread):
    result = Signal(object)
    failed = Signal(str)
    update = Signal(object)

    def __init__(self, action):
        super().__init__()
        self.action = action
        self.camera = None

    def run(self):
        try:
            self.result.emit(self.action(self))
        except Exception as exc:
            self.failed.emit(str(exc))


def collect(task, context, person, device, stage, margin):
    engine, pad, settings = context['engine'], context['pad'], context['settings']
    baseline = np.frombuffer(person['embedding'], dtype='<f4').copy()
    norm = np.linalg.norm(baseline)
    if not np.isfinite(baseline).all() or norm <= 0:
        raise ValueError('Niepoprawny zapisany wzorzec twarzy.')
    baseline /= norm
    camera = Camera({**device, 'id': 0})
    task.camera = camera
    samples = []
    started = time.monotonic()
    last = -1
    try:
        # Do not consume the 30-second test while the camera starts.
        while time.monotonic()-started < 10:
            if task.isInterruptionRequested():
                return None
            snap = camera.snapshot()
            if snap['frame'] is not None:
                break
            time.sleep(.05)
        else:
            raise ValueError('Brak obrazu. Zamknij główną aplikację, sprawdź kamerę i jej przesłonę.')
        started = time.monotonic()
        while time.monotonic()-started < DURATION and not task.isInterruptionRequested():
            tick = time.monotonic()
            snap = camera.snapshot()
            frame = snap['frame']
            sample = dict(seconds=round(tick-started, 3), stage=stage, accepted=False)
            if frame is None:
                sample['reason'] = 'Brak świeżego obrazu / zasłonięta kamera'
            elif snap['timestamp'] == last:
                sample['reason'] = 'Powtórzona klatka'
            else:
                last = snap['timestamp']
                count, vector, boxes = engine.extract_details(frame)
                sample['face_count'] = count
                if count != 1:
                    sample['reason'] = 'Brak twarzy' if count == 0 else 'Więcej niż jedna twarz'
                else:
                    if vector.size != baseline.size:
                        raise ValueError('Wymiary wzorca nie odpowiadają bieżącemu modelowi.')
                    sample['cosine'] = float(np.dot(vector, baseline))
                    sample['score'] = raw_score(sample['cosine'])
                    x, y, w, h = boxes[0]
                    crop = frame[max(0,y):max(0,y+h), max(0,x):max(0,x+w)]
                    sharpness = float(cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()) if crop.size else 0
                    sample['sharpness'] = sharpness
                    sample['box'] = list(boxes[0])
                    sample['antispoof'] = pad.evaluate(frame, boxes[0], settings['antispoof_threshold'])
                    if min(w,h) < 80:
                        sample['reason'] = 'Twarz zbyt mała — podejdź bliżej'
                    elif sharpness < 20:
                        sample['reason'] = 'Nieostry obraz twarzy'
                    elif sample['antispoof']['state'] != 'live':
                        sample['reason'] = 'Antyspoofing: '+sample['antispoof']['state']
                    else:
                        sample.update(accepted=True, reason='Przyjęto', embedding=vector.tolist())
            samples.append(sample)
            task.update.emit(dict(seconds=sample['seconds'], sample=sample, accepted=sum(s['accepted'] for s in samples)))
            delay = INTERVAL-(time.monotonic()-tick)
            if delay > 0:
                time.sleep(delay)
    finally:
        task.camera = None
        camera.stop()
        camera.thread.join(timeout=2)
    if task.isInterruptionRequested():
        return None
    return dict(format=REPORT_FORMAT, app_version=VERSION,
        created_utc=datetime.now(timezone.utc).isoformat(), duration_seconds=DURATION,
        user_id=person['user_id'], person=person['name'], template_id=person['template_id'],
        model_identifier=engine.identifier, baseline=baseline.tolist(), camera=device,
        settings=settings, stage=stage, samples=samples, summary=summarize(samples, margin),
        rejected=dict(Counter(s['reason'] for s in samples if not s['accepted'])),
        scope='Jedna osoba; bez oceny wyników innych osób. Punkty podobieństwa, nie procent pewności.')


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Kalibracja twarzy — '+VERSION)
        self.resize(880, 820)
        self.context = None
        self.report = None
        self.task = None
        self.pending_people = False
        self.camera_modes = {}
        self.last_preview = None
        self.preview_timer = QTimer(self)
        self.preview_timer.setTimerType(Qt.PreciseTimer)
        self.preview_timer.timeout.connect(self.refresh_preview)
        layout = QVBoxLayout(self)
        intro = QLabel('Zamknij główną aplikację, aby zwolnić kamerę. Wzorzec i konfiguracja zostaną odczytane z jej bazy.\n30 sekund, około 100 próbek. Lekko obracaj głowę, zmieniaj ułożenie włosów, załóż / zdejmij okulary.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.reload = QPushButton('Połącz ponownie / wczytaj modele')
        layout.addWidget(self.reload)
        self.operator = QComboBox()
        self.person = QComboBox()
        self.device = QComboBox()
        self.choose_mode = QPushButton('Wybierz tryb kamery')
        self.capture_info = QLabel()
        self.capture_info.setWordWrap(True)
        self.orientation = QComboBox()
        self.orientation.addItem('Oryginalny',None)
        self.orientation.addItem('Odbicie lustrzane',1)
        self.orientation.addItem('Odbicie pionowe',0)
        self.orientation.addItem('Obrót o 180°',-1)
        self.stage = QComboBox()
        self.stage.addItems(['Różne warianty wyglądu', 'Bez okularów', 'W okularach', 'Zmiana fryzury'])
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0,10)
        self.margin.setValue(2)
        for title, control in [('Operator',self.operator), ('Osoba / zapisany wzorzec',self.person), ('Kamera',self.device), ('Orientacja podglądu',self.orientation), ('Opis sesji',self.stage), ('Margines poniżej minimum (punkty)',self.margin)]:
            row=QHBoxLayout(); row.addWidget(QLabel(title)); row.addWidget(control); layout.addLayout(row)
        camera_row = QHBoxLayout()
        camera_row.addWidget(self.choose_mode)
        camera_row.addWidget(self.capture_info,1)
        layout.addLayout(camera_row)
        self.preview = QLabel('Podgląd pojawi się po rozpoczęciu testu')
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(480, 270)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        layout.addWidget(self.preview,1)
        self.progress = QProgressBar(); self.progress.setRange(0,30); layout.addWidget(self.progress)
        self.status = QLabel('Wczytywanie konfiguracji…'); self.status.setWordWrap(True); layout.addWidget(self.status)
        row=QHBoxLayout()
        self.start=QPushButton('Rozpocznij test — 30 sekund')
        self.stop=QPushButton('Anuluj')
        self.export=QPushButton('Zapisz dump JSON')
        for b in (self.start,self.stop,self.export): row.addWidget(b)
        layout.addLayout(row)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); layout.addWidget(self.log)
        self.start.setEnabled(False); self.stop.setEnabled(False); self.export.setEnabled(False)
        self.choose_mode.setEnabled(False)
        self.choose_mode.clicked.connect(self.probe_camera_modes)
        self.device.currentIndexChanged.connect(self.update_camera_mode)
        self.reload.clicked.connect(self.load)
        self.operator.currentIndexChanged.connect(self.load_people)
        self.start.clicked.connect(self.begin)
        self.stop.clicked.connect(self.cancel)
        self.export.clicked.connect(self.save)
        QTimer.singleShot(0,self.load)

    def busy(self, active):
        for w in (self.reload,self.operator,self.person,self.device,self.stage,self.margin): w.setEnabled(not active)
        self.start.setEnabled(not active and self.person.count()>0 and self.device.count()>0)
        self.choose_mode.setEnabled(not active and self.device.count()>0)
        self.stop.setEnabled(active)
        self.export.setEnabled(not active and self.report is not None)

    def launch(self, action, callback):
        self.busy(True)
        self.task=Task(action)
        self.task.result.connect(callback)
        self.task.failed.connect(self.failure)
        self.task.update.connect(self.update_sample)
        self.task.finished.connect(self.finished)
        self.task.start()

    def finished(self):
        self.preview_timer.stop()
        self.busy(False)
        if self.pending_people:
            self.pending_people=False
            QTimer.singleShot(0,self.load_people)

    def load(self):
        if self.task and self.task.isRunning(): return
        self.report=None; self.person.clear(); self.device.clear(); self.context=None
        self.choose_mode.setEnabled(False); self.start.setEnabled(False); self.export.setEnabled(False)
        try:
            cfg=load_config()
            if not cfg.get('server') or not cfg.get('database'):
                raise ValueError('Najpierw skonfiguruj połączenie z bazą w głównej aplikacji.')
            password=load_password(cfg)
            if not cfg.get('integrated',True) and not password:
                password,ok=QInputDialog.getText(self,'Połączenie SQL','Hasło do bazy (tylko na tę sesję):',QLineEdit.Password)
                if not ok: return
            def setup(task):
                db=Database(cfg,password)
                _,settings=db.settings()
                folder=model_directory()
                engine=FaceEngine(folder/'face_detection_yunet_2023mar.onnx',folder/'face_recognition_sface_2021dec.onnx')
                pad=AntiSpoofEngine(folder/MODEL_NAME)
                operators=[o for o in db.operators() if {'users.view','settings.manage'} <= db.permissions(o['id'])]
                return dict(db=db,settings=settings,engine=engine,pad=pad,operators=operators,devices=detect_devices(),config=cfg)
            self.launch(setup,self.loaded)
        except Exception as exc: self.failure(str(exc))

    def loaded(self, context):
        self.context=context
        self.operator.blockSignals(True); self.operator.clear()
        for o in context['operators']: self.operator.addItem(o['display_name'],o['id'])
        self.operator.blockSignals(False)
        self.device.clear()
        for d in context['devices']: self.device.addItem(d['name'],d)
        self.status.setText('Połączono. Wybierz osobę i kamerę. Baza pozostaje bez zmian.')
        # Launch after the setup worker has finished.
        self.pending_people=True

    def load_people(self):
        if not self.context or self.operator.currentData() is None: return
        if self.task and self.task.isRunning(): return
        operator=self.operator.currentData(); context=self.context
        self.person.clear()
        def query(task):
            db=context['db']
            with db.transaction() as cur:
                db.authorize(cur,operator,'users.view'); db.authorize(cur,operator,'settings.manage')
                return rows(cur.execute('''SELECT f.id AS template_id,f.user_id,f.embedding,
                    u.first_name+' '+u.last_name AS name FROM dbo.face_templates f
                    JOIN dbo.users u ON u.id=f.user_id
                    WHERE f.model_identifier=? AND u.status<>'deleted' ORDER BY u.id,f.id''',context['engine'].identifier))
        self.launch(query,self.people_loaded)

    def people_loaded(self, people):
        for p in people: self.person.addItem(f"{p['name']} — wzorzec {p['template_id']}",p)
        if not people: self.status.setText('Brak wzorców zgodnych z modelem SFace z tego folderu.')

    def capture_profile(self, device):
        identifier = device['identifier']
        profile = dict(camera_profile(self.context['config'], identifier))
        if identifier in self.camera_modes:
            profile['mode'] = self.camera_modes[identifier]
        return profile

    def update_camera_mode(self):
        device = self.device.currentData()
        if device is None:
            self.capture_info.clear()
            return
        mode = self.capture_profile(device).get('mode') or DEFAULT_MODE
        self.capture_info.setText('Wybrany tryb: ' + mode_text(mode))

    def probe_camera_modes(self):
        device = self.device.currentData()
        if device is not None:
            self.launch(lambda task: probe_capabilities(device),
                        lambda capabilities: self.select_camera_mode(device, capabilities))

    def select_camera_mode(self, device, capabilities):
        modes = capabilities['modes']
        if not modes:
            QMessageBox.information(self,'Tryb kamery',capabilities['error'] or 'Brak dostępnych trybów.')
            return
        titles = [mode_text(mode) for mode in modes]
        current = mode_text(self.capture_profile(device).get('mode') or DEFAULT_MODE)
        selected, accepted = QInputDialog.getItem(self,'Tryb kamery','Rozdzielczość i FPS',
            titles,titles.index(current) if current in titles else 0,False)
        if accepted:
            self.camera_modes[device['identifier']] = modes[titles.index(selected)]
            self.update_camera_mode()

    def begin(self):
        self.report=None; self.log.clear(); self.progress.setValue(0)
        context=self.context; person=self.person.currentData(); device=self.device.currentData()
        device=dict(device,capture=self.capture_profile(device))
        stage=self.stage.currentText(); margin=self.margin.value()
        self.last_preview=None
        self.preview.setText('Oczekiwanie na obraz…')
        self.update_camera_mode()
        self.status.setText('Uruchamianie kamery…')
        self.launch(lambda task: collect(task,context,person,device,stage,margin),self.completed)
        mode=device['capture'].get('mode') or DEFAULT_MODE
        self.preview_timer.start(max(16,round(1000 / mode['fps'])))

    def refresh_preview(self):
        camera = self.task.camera if self.task else None
        if camera is None:
            return
        snapshot = camera.snapshot(copy_frame=False)
        frame = snapshot['frame']
        if frame is None:
            if self.last_preview is not None:
                self.preview.setText('Brak aktualnego obrazu z kamery.')
                self.last_preview = None
            return
        orientation = self.orientation.currentData()
        target = QSize(frame.shape[1],frame.shape[0]).scaled(self.preview.contentsRect().size(),Qt.KeepAspectRatio)
        signature = snapshot['timestamp'],orientation,target
        if signature == self.last_preview or target.isEmpty():
            return
        self.last_preview = signature
        image = cv2.resize(frame,(target.width(),target.height()),interpolation=cv2.INTER_LINEAR)
        if orientation is not None:
            image = cv2.flip(image,orientation)
        preview = QImage(image.data,image.shape[1],image.shape[0],image.strides[0],QImage.Format_BGR888)
        self.preview.setPixmap(QPixmap.fromImage(preview))
        if snapshot['actual_mode']:
            fps = snapshot['measured_fps']
            info = f"Odczyt sterownika: {mode_text(snapshot['actual_mode'])} · zmierzone: {fps:.1f} FPS"
            if snapshot['mode_warning']:
                info += ' · ' + snapshot['mode_warning']
            if info != self.capture_info.text():
                self.capture_info.setText(info)

    def update_sample(self, update):
        if 'sample' in update:
            s=update['sample']; score=f" | podobieństwo {s['score']:.2f}" if 'score' in s else ''
            self.progress.setValue(int(update['seconds']))
            self.status.setText(f"Przyjęte próbki: {update['accepted']} | {s['reason']}{score}")
            self.log.appendPlainText(f"{s['seconds']:5.1f} s | {s['reason']}{score}")

    def completed(self, report):
        if report is None:
            self.status.setText('Anulowano. Nie zapisano sesji.'); return
        self.report=report; self.progress.setValue(30)
        summary=report['summary']
        if summary['accepted']:
            message=f"Przyjęto {summary['accepted']} próbek. Minimum {summary['minimum']:.2f}, mediana {summary['median']:.2f}, maksimum {summary['maximum']:.2f}."
        else: message='Nie przyjęto żadnych próbek.'
        proposal=summary['proposed_threshold']
        if proposal is not None:
            message+=f' Proponowany próg: {proposal:.2f} SFace → {score_percent(proposal / 100):.2f} pkt decyzji.'
        else:
            message+=' Za mało próbek do propozycji progu (minimum 20).'
        message+=' Baza nie została zmieniona. Zapisz dump do analizy.'
        self.status.setText(message); self.log.appendPlainText('\n'+message)
        self.log.appendPlainText(report['scope'])
        self.log.appendPlainText('Odrzucone: '+json.dumps(report['rejected'],ensure_ascii=False))

    def save(self):
        path,_=QFileDialog.getSaveFileName(self,'Zapisz dump — zawiera wektory biometryczne',
            f"kalibracja_{self.report['user_id']}_{datetime.now():%Y%m%d_%H%M%S}.json",'JSON (*.json)')
        if path:
            try:
                Path(path).write_text(json.dumps(self.report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
                self.status.setText('Zapisano dump: '+path)
            except Exception as exc: self.failure(str(exc))

    def cancel(self):
        if self.task: self.task.requestInterruption()
        self.status.setText('Kończenie operacji…')

    def failure(self, message):
        self.status.setText('Błąd: '+message)
        self.log.appendPlainText('Błąd: '+message)

    def closeEvent(self,event):
        if self.task and self.task.isRunning():
            self.cancel(); event.ignore()
            self.task.finished.connect(self.close)
        else: event.accept()


def main():
    app=QApplication(sys.argv)
    if '--smoke-test' in sys.argv:
        # Exercise widget construction without SQL, keyring or camera access.
        Window.load=lambda self: None
        window=Window(); window.show()
        QTimer.singleShot(100,app.quit)
        return app.exec()
    window=Window(); window.show()
    return app.exec()


if __name__=='__main__':
    raise SystemExit(main())
