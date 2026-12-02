"""Live enrollment dialog. Inference is isolated from the GUI thread."""
import threading
import time
import cv2
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from .polish import error_text
from .rules import validate_pin


class PreviewBus(C.QObject):
    ready=C.Signal(object)


class EnrollmentDialog(W.QDialog):
    def __init__(self,parent,service,creating=True):
        super().__init__(parent)
        self.service=service
        self.creating=creating
        self.captured=None
        self.candidate=None
        self.inflight=False
        self.closed=False
        self.analysis=None
        self.last_preview_timestamp=None
        self.last_diagnostic=None
        self.last_diagnostic_at=0.0
        self.setWindowTitle('Dodaj osobę i twarz' if creating else 'Zarejestruj twarz')
        self.resize(740,760 if creating else 650)
        layout=W.QVBoxLayout(self)
        self.first=W.QLineEdit()
        self.last=W.QLineEdit()
        self.pin=W.QLineEdit()
        self.pin.setEchoMode(W.QLineEdit.Password)
        self.pin.setMaxLength(8)
        self.zone_fields={}
        if creating:
            form=W.QFormLayout()
            form.addRow('Imię',self.first)
            form.addRow('Nazwisko',self.last)
            form.addRow('Unikalny PIN (4–8 cyfr)',self.pin)
            from .zones import ZONES,zone_title
            for zone in ZONES:
                field=W.QCheckBox(zone_title(zone))
                field.setChecked(zone==1 and 'users.zones' in getattr(parent,'permissions',set()))
                field.setEnabled('users.zones' in getattr(parent,'permissions',set()))
                self.zone_fields[zone]=field
                form.addRow('Dostęp do strefy',field)
            layout.addLayout(form)
        # Reuse wheel-safe selector without introducing a module import cycle.
        from .gui import ComboBox
        self.camera=ComboBox()
        for cam in service.cameras:
            self.camera.addItem(cam.device['name'],cam.device['id'])
        layout.addWidget(W.QLabel('Kamera rejestrująca'))
        layout.addWidget(self.camera)
        self.preview=W.QLabel('Oczekiwanie na obraz…')
        self.preview.setAlignment(C.Qt.AlignCenter)
        self.preview.setMinimumSize(480,300)
        self.preview.setStyleSheet('background:#0b1220;')
        layout.addWidget(self.preview,1)
        self.status=W.QLabel('Ustaw jedną twarz przed kamerą i spójrz w obiektyw.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.capture=W.QPushButton('Dodaj twarz')
        self.capture.setEnabled(False)
        self.capture.clicked.connect(self.capture_face)
        layout.addWidget(self.capture)
        self.saved=W.QLabel('Twarz nie została jeszcze dodana.')
        layout.addWidget(self.saved)
        self.buttons=W.QDialogButtonBox(W.QDialogButtonBox.Save|W.QDialogButtonBox.Cancel)
        self.save=self.buttons.button(W.QDialogButtonBox.Save)
        self.save.setText('Zapisz osobę' if creating else 'Zapisz twarz')
        self.buttons.button(W.QDialogButtonBox.Cancel).setText('Anuluj')
        self.save.setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.camera.currentIndexChanged.connect(self.reset_capture)
        self.bus=PreviewBus(self)
        self.bus.ready.connect(self.show_sample)
        self.timer=C.QTimer(self)
        self.timer.timeout.connect(self.request_sample)
        self.timer.start(250)
        self.preview_timer=C.QTimer(self)
        self.preview_timer.setTimerType(C.Qt.PreciseTimer)
        self.preview_timer.timeout.connect(self.refresh_preview)
        self.preview_timer.start(33)
        self.finished.connect(self.stop_preview)
        self.request_sample()

    def reset_capture(self):
        self.captured=None
        self.candidate=None
        self.capture.setEnabled(False)
        self.save.setEnabled(False)
        self.saved.setText('Twarz nie została jeszcze dodana.')
        self.analysis=None
        self.last_preview_timestamp=None
        self.preview.clear()

    def request_sample(self):
        if self.closed or self.inflight:
            return
        self.inflight=True
        camera_id=self.camera.currentData()
        service=self.service
        def work():
            try:
                sample=service.enrollment_sample(camera_id)
            except Exception as exc:
                sample=dict(camera_id=camera_id,count=None,frame=None,embedding=None,
                    reason=error_text(exc),diagnostic=error_text(exc),sampled_at=time.monotonic())
            if not self.closed:
                self.bus.ready.emit(sample)
        threading.Thread(target=work,daemon=True).start()

    @C.Slot(object)
    def show_sample(self,sample):
        self.inflight=False
        if self.closed or sample['camera_id']!=self.camera.currentData():
            return
        self.analysis=sample
        self.status.setText(sample['reason'])
        self.candidate=sample if sample['count']==1 and sample['embedding'] is not None else None
        self.capture.setEnabled(self.candidate is not None)
        # Log transitions immediately, unchanged failures at most every five seconds.
        signature=(sample['camera_id'],sample['count'],sample['reason'])
        now=time.monotonic()
        if signature!=self.last_diagnostic or (sample['count']!=1 and now-self.last_diagnostic_at>=5):
            self.parent().log('Rejestracja twarzy: '+sample['diagnostic'],'technical' if sample['count']==1 else 'info')
            self.last_diagnostic=signature
            self.last_diagnostic_at=now

    def refresh_preview(self):
        """Render cached camera frames at ~30 Hz without waiting for inference."""
        if self.closed:
            return
        camera_id=self.camera.currentData()
        camera=next((c for c in self.service.cameras if c.device['id']==camera_id),None)
        snapshot=camera.snapshot() if camera is not None else None
        frame=snapshot['frame'] if snapshot else None
        if frame is None:
            self.last_preview_timestamp=None
            self.preview.setText('Nie wykryto twarzy, sprawdź czy kamera jest włączona'
                if snapshot and snapshot.get('image_issue') else 'Brak aktualnego obrazu z wybranej kamery.')
            self.candidate=None
            self.capture.setEnabled(False)
            return
        stamp=snapshot['timestamp']
        if stamp==self.last_preview_timestamp:
            return
        self.last_preview_timestamp=stamp
        # Only recent inference rectangles may be overlaid on the live image.
        analysis=self.analysis
        if (analysis and analysis['camera_id']==camera_id
                and time.monotonic()-analysis['sampled_at']<=0.5
                and analysis.get('frame') is not None
                and analysis['frame'].shape==frame.shape):
            for x,y,w,h in analysis.get('boxes',[]):
                cv2.rectangle(frame,(x,y),(x+w,y+h),(0,200,0) if analysis['count']==1 else (0,180,255),2)
        rgb=cv2.cvtColor(cv2.flip(frame,1),cv2.COLOR_BGR2RGB)
        image=G.QImage(rgb.data,rgb.shape[1],rgb.shape[0],rgb.strides[0],G.QImage.Format_RGB888).copy()
        self.preview.setPixmap(G.QPixmap.fromImage(image).scaled(self.preview.size(),C.Qt.KeepAspectRatio,C.Qt.FastTransformation))

    def capture_face(self):
        sample=self.candidate
        camera=next((c for c in self.service.cameras if c.device['id']==self.camera.currentData()),None)
        if camera is None or camera.snapshot()['frame'] is None:
            self.candidate=None
            self.capture.setEnabled(False)
            self.status.setText('Brak poprawnego obrazu z kamery. Odsłoń kamerę lub sprawdź połączenie.')
            return
        if not sample or time.monotonic()-sample['sampled_at']>1:
            self.capture.setEnabled(False)
            self.status.setText('Obraz jest nieaktualny. Zaczekaj na nową klatkę i spróbuj ponownie.')
            self.parent().log('Rejestracja twarzy: odrzucono nieaktualną klatkę.','info')
            return
        self.captured=(sample['model'],sample['embedding'].copy())
        self.saved.setText('Twarz dodana poprawnie. Możesz zapisać formularz.')
        self.save.setEnabled(True)
        self.parent().log('Przechwycono twarz do formularza; dane nie są jeszcze zapisane w bazie.','success')

    def accept(self):
        if self.captured is None:
            self.status.setText('Najpierw dodaj twarz.')
            return
        if self.creating:
            try:
                if not self.first.text().strip() or not self.last.text().strip():
                    raise ValueError('Podaj imię i nazwisko.')
                validate_pin(self.pin.text())
            except ValueError as exc:
                self.status.setText(error_text(exc))
                return
        super().accept()

    def stop_preview(self,*_):
        self.closed=True
        self.timer.stop()
        self.preview_timer.stop()
        self.analysis=None
        self.candidate=None
