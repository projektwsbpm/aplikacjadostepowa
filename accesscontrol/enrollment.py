"""Live enrollment dialog. Inference is isolated from the GUI thread."""
import threading
import time
import cv2
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from .face_conflicts import FaceConflict
from .enrollment_scan import EnrollmentScan
from .polish import error_text
from .rules import validate_pin
from .gui_messages import set_message, style_warning


class PreviewBus(C.QObject):
    ready=C.Signal(object)


class EnrollmentDialog(W.QDialog):
    def __init__(self,parent,service,person=None):
        super().__init__(parent)
        self.service=service
        self.person=person
        self.creating=creating=person is None
        self.db=parent.db
        self.operator=parent.operator
        self.ready_to_scan=not creating
        self.generation=0
        self.saving=False
        self.captured=None
        self.scan=None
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
            self.person_status=W.QComboBox()
            for title,value in [('Aktywna','active'),('Zablokowana','blocked')]:
                self.person_status.addItem(title,value)
            form.addRow('Status',self.person_status)
            self.verify=W.QPushButton('Sprawdź dane i włącz skanowanie')
            form.addRow(self.verify)
            self.verify.clicked.connect(self.check_data)
            from .zones import ZONES,zone_title
            zones=getattr(parent,'zones',ZONES)
            for zone in zones:
                field=W.QCheckBox(zone_title(zone,zones))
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
        self.preview.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Ignored)
        self.preview.setStyleSheet('background:#0b1220;')
        layout.addWidget(self.preview,1)
        self.status=W.QLabel('Ustaw jedną twarz przed kamerą i spójrz w obiektyw.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.capture=W.QPushButton('Gotowy do skanowania')
        self.capture.setEnabled(False)
        self.capture.clicked.connect(self.capture_face)
        layout.addWidget(self.capture)
        self.saved=W.QLabel('Twarz nie została jeszcze dodana.')
        self.saved.setWordWrap(True)
        self.saved.setTextFormat(C.Qt.PlainText)
        layout.addWidget(self.saved)
        self.scan_progress=W.QProgressBar()
        self.scan_progress.setRange(0,0)
        self.scan_progress.setTextVisible(False)
        self.scan_progress.hide()
        layout.addWidget(self.scan_progress)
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
        self.preview_timer.start(20)
        self.finished.connect(self.stop_preview)
        if creating:
            for field in (self.first,self.last,self.pin):
                field.textChanged.connect(self.data_changed)
            self.data_changed()
        self.request_sample()

    def data_changed(self):
        self.ready_to_scan=False
        self.reset_capture()
        self.preview.setText('Skanowanie rozpocznie się po sprawdzeniu danych.')
        set_message(self.status,'Wpisz imię, nazwisko i PIN, a następnie sprawdź dane.')
        self.verify.setEnabled(bool(self.first.text().strip() and self.last.text().strip() and self.pin.text()))

    def check_data(self):
        if not self.first.text().strip() or not self.last.text().strip():
            set_message(self.status,'Podaj imię i nazwisko.',error=True)
            return
        pin=self.pin.text()
        try:
            validate_pin(pin)
        except ValueError as exc:
            set_message(self.status,error_text(exc),error=True)
            return
        revision=self.generation
        self.verify.setEnabled(False)
        set_message(self.status,'Sprawdzanie dostępności PIN-u…')
        def check():
            try:
                self.db.check_registration_pin(self.operator,pin)
            except Exception as exc:
                return error_text(exc)
        def checked(message):
            if self.closed or revision!=self.generation:
                return
            if message:
                set_message(self.status,message,error=True)
                self.verify.setEnabled(True)
                return
            self.ready_to_scan=True
            set_message(self.status,'Dane sprawdzone. Ustaw jedną twarz przed kamerą.')
            self.request_sample()
        self.parent().run(check,checked,exclusive=False)

    def reset_capture(self):
        self.generation+=1
        self.scan=None
        self.scan_progress.hide()
        self.capture.setText('Gotowy do skanowania')
        self.captured=None
        self.candidate=None
        self.capture.setEnabled(False)
        self.save.setEnabled(False)
        set_message(self.saved,'Twarz nie została jeszcze dodana.')
        self.analysis=None
        self.last_preview_timestamp=None
        self.preview.clear()

    def request_sample(self):
        if self.closed or self.inflight or not self.ready_to_scan or self.saving:
            return
        self.advance_scan(time.monotonic())
        self.inflight=True
        analyze=self.scan is not None
        camera_id=self.camera.currentData()
        service=self.service
        generation=self.generation
        def work():
            try:
                sample=service.enrollment_sample(camera_id,analyze=analyze)
            except Exception as exc:
                sample=dict(camera_id=camera_id,count=None,frame=None,embedding=None,
                    reason=error_text(exc),diagnostic=error_text(exc),sampled_at=time.monotonic())
            if not self.closed:
                self.bus.ready.emit(dict(sample,generation=generation))
        threading.Thread(target=work,daemon=True).start()

    @C.Slot(object)
    def show_sample(self,sample):
        self.inflight=False
        if (self.closed or self.saving or not self.ready_to_scan or sample.get('generation',self.generation)!=self.generation
                or sample['camera_id']!=self.camera.currentData()):
            return
        self.analysis=sample
        self.candidate=sample if (sample['count']==1 and sample['embedding'] is not None
                                  and not sample.get('quality_issue')) else None
        if self.scan is not None:
            self.scan.add(sample)
            set_message(self.status,'Utrzymaj twarz w kadrze.' if self.candidate else sample['reason'],error=self.candidate is None)
        else:
            set_message(self.status,sample['reason'],error=self.candidate is None)
            self.capture.setEnabled(self.candidate is not None)
        # Log transitions immediately, unchanged failures at most every five seconds.
        signature=(sample['camera_id'],sample['count'],sample['reason'])
        now=time.monotonic()
        if signature!=self.last_diagnostic or (sample['count']!=1 and now-self.last_diagnostic_at>=5):
            self.parent().log('Rejestracja twarzy: '+sample['diagnostic'],'technical' if sample['count']==1 else 'info')
            self.last_diagnostic=signature
            self.last_diagnostic_at=now

    def refresh_preview(self):
        """Render the latest frame at up to 50 Hz without waiting for inference."""
        if self.closed or not self.ready_to_scan or self.saving:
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
        target=C.QSize(frame.shape[1],frame.shape[0]).scaled(self.preview.contentsRect().size(),C.Qt.KeepAspectRatio)
        if target.isEmpty():
            return
        bgr=cv2.resize(frame,(target.width(),target.height()),interpolation=cv2.INTER_LINEAR)
        mirrored=cv2.flip(bgr,1)
        image=G.QImage(mirrored.data,mirrored.shape[1],mirrored.shape[0],mirrored.strides[0],G.QImage.Format_BGR888)
        self.preview.setPixmap(G.QPixmap.fromImage(image))

    def capture_face(self):
        if not self.ready_to_scan or self.saving or self.scan is not None:
            return
        sample=self.candidate
        camera=next((c for c in self.service.cameras if c.device['id']==self.camera.currentData()),None)
        if camera is None or camera.snapshot()['frame'] is None:
            self.candidate=None
            self.capture.setEnabled(False)
            set_message(self.status,'Brak poprawnego obrazu z kamery. Odsłoń kamerę lub sprawdź połączenie.',error=True)
            return
        if not sample or time.monotonic()-sample['sampled_at']>1:
            self.capture.setEnabled(False)
            set_message(self.status,'Obraz jest nieaktualny. Zaczekaj na nową klatkę i spróbuj ponownie.',error=True)
            self.parent().log('Rejestracja twarzy: odrzucono nieaktualną klatkę.','info')
            return
        self.generation+=1
        self.captured=None
        self.scan=EnrollmentScan(time.monotonic())
        self.save.setEnabled(False)
        self.capture.setEnabled(False)
        set_message(self.saved,'Skanowanie… Spójrz prosto w kamerę.')
        self.scan_progress.show()
        self.request_sample()

    def advance_scan(self,now):
        scan=self.scan
        if scan is None or now<scan.deadline:
            return
        if scan.phase=='neutral' and scan.neutral:
            scan.begin_smile(now)
            set_message(self.saved,'😊 Uśmiechnij się i przytrzymaj uśmiech.')
            return
        self.scan=None
        self.scan_progress.hide()
        if not scan.neutral:
            set_message(self.saved,'Brak ostrego ujęcia. Ustaw twarz w kadrze i rozpocznij skanowanie ponownie.',error=True)
            return
        self.captured=scan.result()
        self.capture.setText('Skanuj ponownie')
        count=len(self.captured[1])
        neutral_count=len(scan.neutral)
        message=('Twarz zeskanowana. Możesz zapisać formularz. '
                 f'Wzorce neutralne: {neutral_count}. Wzorce z uśmiechem: {count-neutral_count}.')
        set_message(self.saved,message)
        self.save.setEnabled(True)
        self.parent().log(f'Rejestracja twarzy: przygotowano do zapisu {count} wzorców.','success')

    def accept(self):
        if self.ready_to_scan and self.captured is not None and not self.saving:
            self.save_capture()

    def save_capture(self,approved=()):
        self.saving=True
        self.setEnabled(False)
        set_message(self.saved,'Sprawdzanie i zapisywanie wzorca…')
        status=self.person_status.currentData() if self.creating else None
        model,embedding=self.captured
        first,last,pin=self.first.text().strip(),self.last.text().strip(),self.pin.text()
        zones=([z for z,field in self.zone_fields.items() if field.isChecked()]
               if 'users.zones' in self.parent().permissions else None)
        def work():
            try:
                if self.creating:
                    self.db.save_person(self.operator,first,last,pin=pin,model=model,
                                        embedding=embedding,zones=zones,approved=approved,status=status)
                else:
                    self.db.enroll(self.operator,self.person['id'],model,embedding,approved=approved)
            except Exception as exc:
                return exc
        def finished(error):
            self.saving=False
            self.setEnabled(True)
            if error is None:
                super(EnrollmentDialog,self).accept()
                return
            set_message(self.saved,error_text(error),error=True)
            if isinstance(error,FaceConflict):
                if self.confirm_conflict(error):
                    self.save_capture(error.approval)
        self.parent().run(work,finished,exclusive=False)

    def confirm_conflict(self,conflict):
        prompt=W.QMessageBox(self)
        prompt.setWindowTitle('Podobna twarz w bazie')
        prompt.setIcon(W.QMessageBox.Warning)
        style_warning(prompt)
        prompt.setTextFormat(C.Qt.PlainText)
        prompt.setText('Twarz pasuje do zapisanych osób:')
        people={}
        for uid,name,score,_ in conflict.matches:
            people.setdefault(uid,f'{name} (ID {uid}) — wynik {score:.1f}/100')
        prompt.setInformativeText('\n'.join(people.values()))
        consent=W.QCheckBox('Akceptuję podobieństwo i chcę zapisać twarz.')
        prompt.setCheckBox(consent)
        confirm=prompt.addButton('Zapisz mimo podobieństwa',W.QMessageBox.AcceptRole)
        cancel=prompt.addButton('Wróć do formularza',W.QMessageBox.RejectRole)
        prompt.setDefaultButton(cancel)
        confirm.setEnabled(False)
        consent.toggled.connect(confirm.setEnabled)
        prompt.exec()
        return prompt.clickedButton() is confirm and consent.isChecked()

    def reject(self):
        if not self.saving:
            super().reject()

    def closeEvent(self,event):
        if self.saving:
            event.ignore()
        else:
            super().closeEvent(event)

    def stop_preview(self,*_):
        self.closed=True
        self.scan=None
        self.timer.stop()
        self.preview_timer.stop()
        self.analysis=None
        self.candidate=None
