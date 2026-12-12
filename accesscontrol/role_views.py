"""Role-specific widgets for the demonstration controller."""
import base64
import json
import cv2
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from .demo_roles import ACCESS_RESULTS, access_result, local_stamp
from .polish import label
from .zones import ZONES, zone_title


class ServicePreview(W.QGroupBox):
    def __init__(self,letters='AB'):
        super().__init__('Podgląd kamer')
        self.letters=letters
        layout=W.QVBoxLayout(self)
        self.frames=[]
        for letter in self.letters:
            caption=W.QLabel(f'Kamera {letter}')
            caption.setWordWrap(True)
            frame=W.QLabel('Brak obrazu')
            frame.setAlignment(C.Qt.AlignCenter)
            frame.setMinimumSize(250,142)
            frame.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Ignored)
            frame.setStyleSheet('background:#0b1220;')
            layout.addWidget(caption)
            layout.addWidget(frame,1)
            self.frames.append((caption,frame))
        self.last=[None,None]

    def render(self,snapshots):
        for index,(caption,preview) in enumerate(self.frames):
            snapshot=snapshots[index] if index<len(snapshots) else None
            name=f'Kamera {"AB"[index]}'
            if snapshot is None:
                title=f'{name} — nie skonfigurowano'
                image=None
            else:
                title=f'{name} — {snapshot["device"]["name"]} ({label(snapshot["state"])})'
                image=snapshot['frame']
            if title!=caption.text():
                caption.setText(title)
            if image is None:
                self.last[index]=None
                if preview.text()!='Brak obrazu':
                    preview.setText('Brak obrazu')
                continue
            target=C.QSize(image.shape[1],image.shape[0]).scaled(preview.size(),C.Qt.KeepAspectRatio)
            signature=(snapshot.get('timestamp'),target)
            if signature==self.last[index] or target.isEmpty():
                continue
            self.last[index]=signature
            image=cv2.flip(cv2.resize(image,(target.width(),target.height()),interpolation=cv2.INTER_LINEAR),1)
            pix=G.QImage(image.data,image.shape[1],image.shape[0],image.strides[0],G.QImage.Format_BGR888)
            preview.setPixmap(G.QPixmap.fromImage(pix))


class SecurityView(W.QWidget):
    acknowledge=C.Signal(int)

    def __init__(self):
        super().__init__()
        self.zones=dict(ZONES)
        self.attempts=[]
        self.alerts=[]
        self.writable=False
        layout=W.QVBoxLayout(self)
        controls=W.QHBoxLayout()
        self.result_filter=W.QComboBox()
        self.result_filter.addItem('Wszystkie wyniki',None)
        for key,text in ACCESS_RESULTS.items():
            self.result_filter.addItem(text,key)
        self.zone_filter=W.QComboBox()
        self.zone_filter.addItem('Wszystkie strefy',None)
        for zone in ZONES:
            self.zone_filter.addItem(zone_title(zone),zone)
        controls.addWidget(self.result_filter)
        controls.addWidget(self.zone_filter)
        controls.addStretch()
        layout.addLayout(controls)
        self.attempt_table=self.make_table(('Czas lokalny','Osoba','Strefa','Wynik','Metoda','Powód'))
        layout.addWidget(self.attempt_table,2)
        layout.addWidget(W.QLabel('Alerty dla ochrony (symulacja)'))
        self.alert_table=self.make_table(('Czas lokalny','Alert','Manipulator','Strefa','Przyjęcie do wiadomości'))
        layout.addWidget(self.alert_table,1)
        self.confirm=W.QPushButton('Przyjmij alert do wiadomości')
        self.confirm.clicked.connect(self.confirm_alert)
        self.confirm.setEnabled(False)
        layout.addWidget(self.confirm)
        self.show_evidence=W.QPushButton('Wyświetl zdjęcie z rozszerzonego alertu')
        self.show_evidence.setEnabled(False);self.show_evidence.clicked.connect(self.open_evidence)
        layout.addWidget(self.show_evidence)
        self.alert_table.itemSelectionChanged.connect(self.update_confirmation)
        self.result_filter.currentIndexChanged.connect(self.render_attempts)
        self.zone_filter.currentIndexChanged.connect(self.render_attempts)

    @staticmethod
    def make_table(headers):
        table=W.QTableWidget(0,len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    @staticmethod
    def show_rows(table,rows):
        table.setRowCount(len(rows))
        for index,row in enumerate(rows):
            for column,text in enumerate(row):
                table.setItem(index,column,W.QTableWidgetItem(text))
        table.resizeColumnsToContents()

    def set_zones(self,zones):
        selected=self.zone_filter.currentData()
        self.zones=dict(zones)
        with C.QSignalBlocker(self.zone_filter):
            self.zone_filter.clear()
            self.zone_filter.addItem('Wszystkie strefy',None)
            for zone in self.zones:
                self.zone_filter.addItem(zone_title(zone,self.zones),zone)
            index=self.zone_filter.findData(selected)
            self.zone_filter.setCurrentIndex(max(0,index))
        self.render_attempts()

    def zone_label(self,zone):
        return zone_title(zone,self.zones) if zone is not None else 'Nieustalona'

    def set_records(self,attempts,alerts):
        previous=self.selected_alert()
        self.attempts=attempts
        self.alerts=alerts
        self.render_attempts()
        self.alert_table.clearSelection()
        self.show_rows(self.alert_table,[
            (local_stamp(alert['created_at']),label(alert['event_type'])+(' · rozszerzony' if self.alert_details(alert).get('extended_alert') else ''),alert.get('controller_name') or 'Nieustalony',
             self.zone_label(alert.get('zone_id')),
             f"{alert['acknowledged_by']} — {local_stamp(alert['acknowledged_at'])}"
             if alert['acknowledged_at'] else 'Nowy')
            for alert in alerts])
        if previous and previous['id'] is not None:
            for index,alert in enumerate(alerts):
                if alert['id']==previous['id']:
                    self.alert_table.selectRow(index)
                    break
        self.update_confirmation()

    def render_attempts(self):
        rows=[]
        for attempt in self.attempts:
            result=access_result(attempt)
            zone=attempt.get('zone_id')
            if self.result_filter.currentData() not in (None,result) or self.zone_filter.currentData() not in (None,zone):
                continue
            name=' '.join(part for part in (attempt.get('first_name'),attempt.get('last_name')) if part)
            rows.append((local_stamp(attempt['started_at']),name or 'Nieustalona',self.zone_label(zone),
                         ACCESS_RESULTS[result],label(attempt['method']),
                         label(attempt['reason_code']) if attempt['reason_code'] else ''))
        self.show_rows(self.attempt_table,rows)

    def selected_alert(self):
        indexes=self.alert_table.selectionModel().selectedRows()
        return self.alerts[indexes[0].row()] if indexes and indexes[0].row()<len(self.alerts) else None

    @staticmethod
    def alert_details(alert):
        try:
            data=alert.get('details_json') or {}
            return json.loads(data) if isinstance(data,str) else data
        except (TypeError,ValueError):return {}

    def open_evidence(self):
        alert=self.selected_alert()
        if not alert:return
        details=self.alert_details(alert)
        try:
            photo=base64.b64decode(details['photo_jpeg_b64'],validate=True)
            if len(photo)>160_000:raise ValueError('Zdjęcie przekracza limit.')
            pix=G.QPixmap();ok=pix.loadFromData(photo,'JPEG')
            if not ok:raise ValueError('Nieprawidłowe zdjęcie.')
        except (TypeError,ValueError,KeyError):
            W.QMessageBox.information(self,'Alert rozszerzony','Zdjęcie jest niedostępne.');return
        dialog=W.QDialog(self);dialog.setWindowTitle('Rozszerzony alert — zdjęcie (symulacja)')
        layout=W.QVBoxLayout(dialog);view=W.QLabel();view.setPixmap(G.QPixmap.fromImage(pix.toImage().mirrored(True,False)))
        layout.addWidget(view);dialog.exec()

    def update_confirmation(self):
        alert=self.selected_alert()
        details=self.alert_details(alert) if alert else {}
        self.show_evidence.setEnabled(bool(details.get('photo_jpeg_b64')))
        self.confirm.setEnabled(bool(self.writable and alert and alert['id'] is not None and not alert['acknowledged_at']))

    def confirm_alert(self):
        alert=self.selected_alert()
        if self.confirm.isEnabled() and alert:
            self.acknowledge.emit(alert['id'])


class ReceptionView(W.QWidget):
    action=C.Signal(str)
    waiting_action=C.Signal(str)
    leave_mode=C.Signal()

    def __init__(self):
        super().__init__()
        layout=W.QVBoxLayout(self)
        self.status=W.QLabel('Oczekiwanie na dzwonek — strefa 1 — Recepcja')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.preview=ServicePreview('A')
        self.preview.setTitle('Kamera przy manipulatorze')
        views=W.QHBoxLayout()
        views.addWidget(self.preview,1)
        self.waiting_panel=W.QWidget()
        waiting_layout=W.QVBoxLayout(self.waiting_panel)
        waiting_layout.setContentsMargins(0,0,0,0)
        self.waiting_preview=ServicePreview('B')
        self.waiting_preview.setTitle('Oczekujące wejście')
        waiting_layout.addWidget(self.waiting_preview,1)
        waiting_actions=W.QHBoxLayout()
        self.waiting_open=W.QPushButton('Otwórz drzwi')
        self.waiting_security=W.QPushButton('Wezwij ochronę')
        self.waiting_open.clicked.connect(lambda:self.waiting_action.emit('open'))
        self.waiting_security.clicked.connect(lambda:self.waiting_action.emit('security'))
        waiting_actions.addWidget(self.waiting_open)
        waiting_actions.addWidget(self.waiting_security)
        waiting_layout.addLayout(waiting_actions)
        views.addWidget(self.waiting_panel,1)
        self.waiting_panel.hide()
        layout.addLayout(views,1)
        row=W.QHBoxLayout()
        self.intercom=W.QPushButton('Interkom')
        self.intercom.setToolTip('Rozmowa z drugim komputerem przez sieć lokalną')
        self.open_door=W.QPushButton('Otwórz drzwi')
        self.open_door.setToolTip('Symulacja otwarcia drzwi do strefy Recepcja')
        row.addWidget(self.intercom)
        row.addWidget(self.open_door)
        self.security=W.QPushButton('Wezwij ochronę')
        row.addWidget(self.security)
        self.security.clicked.connect(lambda:self.action.emit('security'))
        layout.addLayout(row)
        layout.addWidget(W.QLabel('Głos wymaga połączenia dwóch komputerów LAN. Otwarcie drzwi i powiadomienia ochrony: symulacja.'))
        self.leave_button=W.QPushButton('Wyłącz tryb recepcji')
        self.leave_button.clicked.connect(self.leave_mode.emit)
        self.leave_button.hide()
        layout.addWidget(self.leave_button)
        self._intercom_active=False
        self.intercom.clicked.connect(self.toggle_intercom)
        self.open_door.clicked.connect(lambda:self.action.emit('open'))
        self.set_call(None,False)

    def set_reception_mode(self,enabled):
        self.leave_button.setVisible(bool(enabled))

    def set_waiting_call(self,call,can_act):
        self.waiting_panel.setVisible(bool(call))
        self.waiting_open.setEnabled(bool(call and can_act))
        self.waiting_security.setEnabled(bool(call and can_act))

    def toggle_intercom(self):
        self.action.emit('end' if self._intercom_active else 'intercom')

    def set_call(self,call,can_act,*,audio_ready=False):
        self._intercom_active=bool(call and call.get('intercom'))
        self.preview.setVisible(bool(call))
        self.intercom.setEnabled(bool(call and can_act))
        self.open_door.setEnabled(bool(call and can_act))
        self.security.setEnabled(bool(call and can_act))
        self.intercom.setText('Zakończ rozmowę' if self._intercom_active else 'Interkom')
        audio_status = 'Interkom — rozmowa aktywna' if audio_ready else 'Łączenie głosu…'
        self.status.setText(audio_status if self._intercom_active else
                            'Dzwonek: osoba oczekuje przy wejściu do Recepcji' if call else
                            'Oczekiwanie na dzwonek — strefa 1 — Recepcja')
        if not call:
            self.preview.render(())
