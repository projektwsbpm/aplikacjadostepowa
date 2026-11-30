"""Three-tab desktop application. Slow work runs outside the Qt GUI thread."""
import json
import logging
from logging.handlers import RotatingFileHandler
import sys
import threading
import time
from pathlib import Path
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from . import __version__
from .config import APP_DIR, DEFAULT_SETTINGS, PERMISSIONS, load_config, save_config, load_password, store_password
from .database import Database
from .cameras import detect_devices
from .service import AccessService


class Bus(C.QObject):
    done=C.Signal(object,object,object)


def button(text,callback):
    result=W.QPushButton(text)
    result.clicked.connect(callback)
    return result


def form_dialog(parent,title,fields):
    """Fields: (key, label, widget). Return entered values on acceptance."""
    dialog=W.QDialog(parent)
    dialog.setWindowTitle(title)
    layout=W.QFormLayout(dialog)
    for _,label,widget in fields:
        layout.addRow(label,widget)
    buttons=W.QDialogButtonBox(W.QDialogButtonBox.Save|W.QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)
    if dialog.exec()!=W.QDialog.Accepted:
        return None
    values={}
    for key,_,widget in fields:
        if isinstance(widget,W.QComboBox):
            values[key]=widget.currentData()
        elif isinstance(widget,W.QCheckBox):
            values[key]=widget.isChecked()
        else:
            values[key]=widget.text()
    return values


def choices(items,current=None):
    widget=W.QComboBox()
    for label,value in items:
        widget.addItem(label,value)
    if current is not None:
        widget.setCurrentIndex(widget.findData(current))
    return widget


def secret():
    field=W.QLineEdit()
    field.setEchoMode(W.QLineEdit.Password)
    return field


class MainWindow(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f'Face Access Control {__version__}')
        self.resize(1150,840)
        self.config=load_config()
        self.db=None
        self.service=None
        self.permissions=set()
        self.settings=dict(DEFAULT_SETTINGS)
        self.busy=False
        self.devices=[]
        self.people=[]
        self.role_list=[]
        self.operator_list=[]
        self.seen_events=set()
        self.camera_log_busy=False
        self.bus=Bus(self)
        self.bus.done.connect(self._done)
        APP_DIR.mkdir(parents=True,exist_ok=True)
        self.logger=logging.getLogger('accesscontrol')
        self.logger.setLevel(logging.INFO)
        if not self.logger.handlers:
            handler=RotatingFileHandler(APP_DIR/'application.log',maxBytes=2_000_000,backupCount=3,encoding='utf-8')
            handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
            self.logger.addHandler(handler)
        central=W.QWidget()
        root=W.QVBoxLayout(central)
        top=W.QHBoxLayout()
        top.addWidget(W.QLabel('Demonstration operator:'))
        self.accounts=W.QComboBox()
        self.accounts.setMinimumWidth(300)
        self.accounts.currentIndexChanged.connect(self.switch_operator)
        top.addWidget(self.accounts)
        self.connection_label=W.QLabel('Database not connected')
        top.addWidget(self.connection_label)
        top.addStretch()
        self.refresh_button=button('Refresh',self.refresh)
        top.addWidget(self.refresh_button)
        root.addLayout(top)
        self.tabs=W.QTabWidget()
        root.addWidget(self.tabs)
        self.build_controller()
        self.build_management()
        self.build_diagnostics()
        self.setCentralWidget(central)
        self.setStyleSheet('''QWidget {font-size:13px;background:#17202d;color:#e2e8f0;} QMainWindow,QDialog {background:#17202d;color:#e2e8f0;}
            QLabel,QGroupBox,QCheckBox {color:#e2e8f0;} QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QTableWidget,QTextEdit {
            background:#253247;color:#e2e8f0;border:1px solid #475569;padding:5px;}
            QPushButton {background:#334155;color:#f8fafc;border:1px solid #52647d;border-radius:5px;padding:8px 14px;}
            QPushButton:hover {background:#475569;} QPushButton:disabled {color:#8290a4;background:#253247;}
            QTabWidget::pane {border:1px solid #475569;} QTabBar::tab {background:#253247;color:#e2e8f0;padding:12px;}
            QTabBar::tab:selected {background:#365783;} QHeaderView::section {background:#334155;color:white;padding:6px;}
            QGroupBox {border:1px solid #475569;margin-top:10px;padding-top:12px;}''')
        self.timer=C.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.reset_timer=C.QTimer(self)
        self.reset_timer.setSingleShot(True)
        self.reset_timer.timeout.connect(self.reset_controller)
        self.log(f'Face Access Control {__version__} started. Notification delivery is simulated.','technical')
        self.apply_permissions()
        self.tabs.setCurrentIndex(2)

    @property
    def operator(self):
        return self.accounts.currentData()

    def run(self,work,success=None,exclusive=True):
        if exclusive and self.busy:
            return
        if exclusive:
            self.busy=True
            self.apply_permissions()
        def execute():
            try:
                result=work()
                self.bus.done.emit((success,exclusive),result,None)
            except Exception as exc:
                self.bus.done.emit((success,exclusive),None,exc)
        threading.Thread(target=execute,daemon=True).start()

    @C.Slot(object,object,object)
    def _done(self,context,result,error):
        callback,exclusive=context
        if exclusive:
            self.busy=False
        if error:
            message=str(error)
            if self.password.text():
                message=message.replace(self.password.text(),'[redacted]')
            self.log(message,'error')
            if exclusive:
                self.display('Błąd — dostęp zablokowany','#ef4444')
                W.QMessageBox.warning(self,'Operation failed',message)
        elif callback:
            try:
                callback(result)
            except Exception as exc:
                self.log(str(exc),'error')
                W.QMessageBox.warning(self,'Operation failed',str(exc))
        self.apply_permissions()

    def log(self,message,kind='info'):
        self.logger.info('%s %s',kind.upper(),message)
        colors={'success':'#4ade80','error':'#f87171','info':'#facc15','technical':'#60a5fa'}
        scroll=self.terminal.verticalScrollBar()
        follow=scroll.value()>=scroll.maximum()-4
        cursor=self.terminal.textCursor()
        cursor.movePosition(G.QTextCursor.End)
        fmt=G.QTextCharFormat()
        fmt.setForeground(G.QColor(colors.get(kind,colors['technical'])))
        cursor.insertText(time.strftime('%H:%M:%S')+'  '+message+'\n',fmt)
        if follow:
            scroll.setValue(scroll.maximum())

    def build_controller(self):
        panel=W.QWidget()
        layout=W.QVBoxLayout(panel)
        layout.addStretch()
        self.screen=W.QLabel('Naciśnij przycisk, aby rozpocząć')
        self.screen.setAlignment(C.Qt.AlignCenter)
        self.screen.setMinimumHeight(180)
        self.screen.setWordWrap(True)
        self.screen.setStyleSheet('background:#0b1220;border:3px solid #475569;border-radius:16px;font-size:32px;color:#f8fafc;')
        layout.addWidget(self.screen)
        self.scan_button=button('Rozpocznij skanowanie',self.scan)
        self.scan_button.setMinimumHeight(65)
        layout.addWidget(self.scan_button)
        self.pin_panel=W.QWidget()
        pin_layout=W.QVBoxLayout(self.pin_panel)
        self.pin_input=secret()
        self.pin_input.setMaxLength(8)
        self.pin_input.setAlignment(C.Qt.AlignCenter)
        self.pin_input.setValidator(G.QRegularExpressionValidator(C.QRegularExpression('[0-9]{0,8}')))
        self.pin_input.returnPressed.connect(self.submit_pin)
        pin_layout.addWidget(self.pin_input)
        keys=W.QGridLayout()
        for i,label in enumerate(['1','2','3','4','5','6','7','8','9','⌫','0','OK']):
            handler=self.submit_pin if label=='OK' else (self.pin_input.backspace if label=='⌫' else lambda checked=False,t=label:self.pin_input.insert(t))
            keys.addWidget(button(label,handler),i//3,i%3)
        pin_layout.addLayout(keys)
        layout.addWidget(self.pin_panel)
        self.pin_panel.hide()
        self.cancel_button=button('Anuluj',self.cancel_attempt)
        layout.addWidget(self.cancel_button)
        layout.addStretch()
        layout.addWidget(W.QLabel('Simulated wall controller • only entry attempts are recorded'))
        self.tabs.addTab(panel,'1 · Controller')

    def build_management(self):
        self.management=W.QWidget()
        layout=W.QVBoxLayout(self.management)
        self.actions={}
        bar=W.QHBoxLayout()
        for title,permission,callback in [('Add person','users.create',self.add_person),('Edit','users.edit',self.edit_person),
                ('Delete','users.delete',self.delete_person),('Enroll face','users.edit',self.enroll),
                ('Change PIN','pins.change',self.change_pin),('Test PIN','pins.test',self.test_pin)]:
            control=button(title,callback)
            bar.addWidget(control)
            self.actions[control]=permission
        layout.addLayout(bar)
        self.people_table=self.table()
        layout.addWidget(self.people_table,2)
        bar=W.QHBoxLayout()
        for title,permission,callback in [('New role','roles.manage',self.add_role),('Edit role','roles.manage',self.edit_role),
                ('Permission conflicts','roles.manage',self.edit_conflicts),('Add operator','operators.manage',self.add_operator),
                ('Edit operator','operators.manage',self.edit_operator)]:
            control=button(title,callback)
            bar.addWidget(control)
            self.actions[control]=permission
        layout.addLayout(bar)
        layout.addWidget(W.QLabel('Entry history — all outcomes, newest 500 records (no exits)'))
        self.history_table=self.table()
        layout.addWidget(self.history_table,2)
        self.tabs.addTab(self.management,'2 · Management')

    def build_diagnostics(self):
        self.diagnostics=W.QWidget()
        layout=W.QVBoxLayout(self.diagnostics)
        scroll=W.QScrollArea()
        scroll.setWidgetResizable(True)
        contents=W.QWidget()
        body=W.QVBoxLayout(contents)
        self.config_group=W.QGroupBox('SQL Server connection')
        form=W.QFormLayout(self.config_group)
        self.server=W.QLineEdit(self.config.get('server',r'.\SQLEXPRESS'))
        self.database=W.QLineEdit(self.config.get('database','FaceAccessControl'))
        self.username=W.QLineEdit(self.config.get('username',''))
        self.password=secret()
        try:
            self.password.setText(load_password(self.config))
        except Exception:
            pass
        self.integrated=W.QCheckBox('Windows integrated authentication')
        self.integrated.setChecked(self.config.get('integrated',True))
        self.trust=W.QCheckBox('Trust server certificate (local classroom setup)')
        self.trust.setChecked(self.config.get('trust_certificate',False))
        self.remember=W.QCheckBox('Remember SQL password in Windows Credential Manager')
        self.create_db=W.QCheckBox('Create database if missing (requires server permission)')
        for label,widget in [('Server / instance',self.server),('Database',self.database),('',self.integrated),('SQL login',self.username),('SQL password',self.password),('',self.trust),('',self.remember),('',self.create_db)]:
            form.addRow(label,widget)
        bar=W.QHBoxLayout()
        bar.addWidget(button('Connect / test',self.connect_db))
        bar.addWidget(button('Initialize database',self.initialize_db))
        form.addRow(bar)
        body.addWidget(self.config_group)
        self.camera_group=W.QGroupBox('Two cameras and local recognition models')
        form=W.QFormLayout(self.camera_group)
        self.camera_a=W.QComboBox()
        self.camera_b=W.QComboBox()
        form.addRow('Camera A',self.camera_a)
        form.addRow('Camera B',self.camera_b)
        bar=W.QHBoxLayout()
        bar.addWidget(button('Detect cameras',self.detect))
        self.start_camera_button=button('Start selected cameras',self.start_cameras)
        bar.addWidget(self.start_camera_button)
        form.addRow(bar)
        default_models=Path(sys.executable).parent/'models' if getattr(sys,'frozen',False) else Path(__file__).resolve().parent.parent/'models'
        self.detector=W.QLineEdit(self.config.get('detector_path',str(default_models/'face_detection_yunet_2023mar.onnx')))
        self.recognizer=W.QLineEdit(self.config.get('recognizer_path',str(default_models/'face_recognition_sface_2021dec.onnx')))
        for label,field in [('YuNet ONNX',self.detector),('SFace ONNX',self.recognizer)]:
            row=W.QHBoxLayout()
            row.addWidget(field)
            row.addWidget(button('Browse',lambda checked=False,f=field:self.browse_model(f)))
            form.addRow(label,row)
        form.addRow(button('Load / validate models',self.load_models))
        self.camera_state=W.QLabel('Cameras not started')
        form.addRow(self.camera_state)
        body.addWidget(self.camera_group)
        self.settings_group=W.QGroupBox('Decision thresholds and timing')
        form=W.QFormLayout(self.settings_group)
        self.setting_fields={}
        for key,value in DEFAULT_SETTINGS.items():
            field=W.QSpinBox() if isinstance(value,int) else W.QDoubleSpinBox()
            field.setRange(0,10000 if isinstance(value,int) else 300)
            field.setValue(value)
            self.setting_fields[key]=field
            form.addRow(key.replace('_',' ').capitalize(),field)
        form.addRow(W.QLabel('Match index = clipped cosine × 100; provisional scale, not probability.'))
        form.addRow(button('Save settings',self.save_settings))
        form.addRow(button('Apply history retention',self.apply_retention))
        body.addWidget(self.settings_group)
        scroll.setWidget(contents)
        layout.addWidget(scroll,3)
        header=W.QHBoxLayout()
        header.addWidget(W.QLabel('Diagnostic log — notifications are recorded as SIMULATED'))
        header.addStretch()
        header.addWidget(button('Scroll to bottom',lambda:self.terminal.verticalScrollBar().setValue(self.terminal.verticalScrollBar().maximum())))
        layout.addLayout(header)
        self.terminal=W.QTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.document().setMaximumBlockCount(3000)
        self.terminal.setMinimumHeight(150)
        layout.addWidget(self.terminal,2)
        self.tabs.addTab(self.diagnostics,'3 · Diagnostics / configuration')

    @staticmethod
    def table():
        widget=W.QTableWidget()
        widget.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        widget.setSelectionMode(W.QAbstractItemView.SingleSelection)
        widget.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        widget.horizontalHeader().setStretchLastSection(True)
        return widget

    @staticmethod
    def fill_table(widget,records):
        widget.clear()
        columns=list(records[0]) if records else []
        widget.setColumnCount(len(columns))
        widget.setHorizontalHeaderLabels([x.replace('_',' ').title() for x in columns])
        widget.setRowCount(len(records))
        for row,record in enumerate(records):
            for col,key in enumerate(columns):
                widget.setItem(row,col,W.QTableWidgetItem('' if record[key] is None else str(record[key])))
        widget.resizeColumnsToContents()

    def apply_permissions(self):
        bootstrap=self.db is None
        pending=bool(self.service and self.service.pending)
        self.accounts.setEnabled(not self.busy and not pending)
        self.refresh_button.setEnabled(bool(self.db) and not self.busy)
        self.scan_button.setEnabled(bool(self.db) and not self.busy and not pending)
        self.pin_panel.setEnabled(not self.busy)
        self.cancel_button.setEnabled(bool(self.service and (pending or self.service.active_attempt)))
        self.management.setEnabled(not self.busy)
        self.tabs.setTabEnabled(1,bool(self.permissions-{'diagnostics.view','settings.manage'}))
        self.tabs.setTabEnabled(2,bootstrap or bool(self.permissions & {'diagnostics.view','settings.manage'}))
        for control,permission in self.actions.items():
            control.setEnabled(permission in self.permissions and not self.busy)
        self.people_table.setVisible('users.view' in self.permissions)
        self.history_table.setVisible('history.view' in self.permissions)
        allowed=(bootstrap or 'settings.manage' in self.permissions) and not self.busy and not pending
        self.config_group.setEnabled(allowed)
        self.camera_group.setEnabled(allowed)
        self.settings_group.setEnabled(not bootstrap and allowed)
        self.terminal.setVisible(bootstrap or 'diagnostics.view' in self.permissions)
        self.start_camera_button.setEnabled(bool(self.db) and allowed)

    def config_values(self):
        return dict(self.config,server=self.server.text().strip(),database=self.database.text().strip(),
                    username=self.username.text().strip(),integrated=self.integrated.isChecked(),
                    trust_certificate=self.trust.isChecked(),detector_path=self.detector.text().strip(),recognizer_path=self.recognizer.text().strip())

    def connect_db(self,initialize=False):
        cfg=self.config_values()
        db=Database(cfg,self.password.text())
        op=self.operator
        create=self.create_db.isChecked()
        def work():
            if initialize:
                db.initialize(op,create)
            db.test()
            db.settings()
            db.expire_stale_attempts()
            return db
        def done(database):
            if self.service:
                self.service.stop_cameras()
            self.db=database
            self.config=cfg
            self.service=AccessService(db,cfg)
            save_config(cfg)
            if self.remember.isChecked() and not cfg['integrated']:
                try:
                    store_password(cfg,self.password.text())
                except Exception as exc:
                    self.log('Password could not be saved: '+str(exc),'error')
            self.connection_label.setText(f"Connected: {cfg['database']}")
            self.log('Database connected; schema initialized.' if initialize else 'Database connected.','success')
            self.refresh()
        self.run(work,done)

    def initialize_db(self):
        self.connect_db(True)

    def refresh(self):
        if not self.db or self.busy:
            return
        db=self.db
        selected=self.operator
        def work():
            operators=db.operators()
            op=selected if any(o['id']==selected for o in operators) else (operators[0]['id'] if operators else None)
            perms=db.permissions(op) if op else set()
            _,settings=db.settings()
            return dict(operators=operators,op=op,permissions=perms,settings=settings,
                        people=db.people(op) if 'users.view' in perms else [],
                        history=db.history(op) if 'history.view' in perms else [],
                        events=db.events(op) if 'diagnostics.view' in perms else [],
                        roles=db.roles() if perms & {'roles.manage','operators.manage'} else [])
        def done(data):
            self.permissions=data['permissions']
            self.settings=data['settings']
            self.people=data['people']
            self.role_list=data['roles']
            self.operator_list=data['operators']
            self.accounts.blockSignals(True)
            self.accounts.clear()
            for op in self.operator_list:
                self.accounts.addItem(f"{op['display_name']} — {op['role_name']}",op['id'])
            self.accounts.setCurrentIndex(self.accounts.findData(data['op']))
            self.accounts.blockSignals(False)
            for key,field in self.setting_fields.items():
                field.setValue(self.settings[key])
            self.fill_table(self.people_table,self.people)
            self.fill_table(self.history_table,data['history'])
            for event in reversed(data['events']):
                identity=(event['id'],event.get('recipient_type'))
                if identity in self.seen_events:
                    continue
                self.seen_events.add(identity)
                notified=f"; notified {event['recipient_type']} ({event['notification_status']})" if event.get('recipient_type') else ''
                text=f"{event['created_at']} · {event['event_type']} · user={event.get('subject_user_id')} · {event['details_json'] or ''}{notified}"
                kind='success' if event['event_type']=='access_granted' else ('error' if event['severity'] in ('warning','error') or event['event_type']=='access_denied' else 'technical')
                self.log(text,kind)
        self.run(work,done)

    def switch_operator(self):
        self.permissions=set()
        self.fill_table(self.people_table,[])
        self.fill_table(self.history_table,[])
        self.apply_permissions()
        self.refresh()

    def selected_person(self):
        row=self.people_table.currentRow()
        if row<0 or row>=len(self.people):
            W.QMessageBox.information(self,'Person','Select a person first.')
            return None
        return self.people[row]

    def mutated(self,message):
        self.log(message,'success')
        self.refresh()

    def add_person(self):
        self.person_dialog()

    def edit_person(self):
        person=self.selected_person()
        if person:
            self.person_dialog(person)

    def person_dialog(self,person=None):
        fields=[('first','First name',W.QLineEdit(person['first_name'] if person else '')),
                ('last','Last name',W.QLineEdit(person['last_name'] if person else '')),
                ('status','Status',choices([('Active','active'),('Blocked','blocked')],person['status'] if person else 'active'))]
        if not person:
            fields.append(('pin','Unique PIN (4–8 digits)',secret()))
        values=form_dialog(self,'Edit person' if person else 'Add person',fields)
        if values:
            db,op=self.db,self.operator
            self.run(lambda:db.save_person(op,values['first'],values['last'],values['status'],person['id'] if person else None,values.get('pin')),lambda _:self.mutated('Person saved.'))

    def delete_person(self):
        person=self.selected_person()
        if person and W.QMessageBox.question(self,'Delete person','Delete credentials and face template, anonymize this person, and retain entry history?')==W.QMessageBox.Yes:
            db,op=self.db,self.operator
            self.run(lambda:db.delete_person(op,person['id']),lambda _:self.mutated('Person deleted; history retained.'))

    def pin_dialog(self,test=False):
        person=self.selected_person()
        if not person:
            return
        values=form_dialog(self,'Test PIN' if test else 'Change PIN',[('pin','PIN',secret())])
        if values:
            db,op=self.db,self.operator
            work=lambda:db.test_pin(op,person['id'],values['pin']) if test else db.change_pin(op,person['id'],values['pin'])
            def done(result):
                if test:
                    W.QMessageBox.information(self,'PIN test','PIN matches.' if result else 'PIN does not match.')
                self.mutated('PIN tested.' if test else 'PIN changed.')
            self.run(work,done)

    def change_pin(self):
        self.pin_dialog()

    def test_pin(self):
        self.pin_dialog(True)

    def enroll(self):
        person=self.selected_person()
        if not person:
            return
        cameras=self.service.cameras
        if not cameras:
            W.QMessageBox.information(self,'Enrollment','Start the cameras in Diagnostics first.')
            return
        values=form_dialog(self,'Face enrollment — look at the selected camera',[
            ('camera','Capture camera',choices([(c.device['name'],c.device['id']) for c in cameras]))])
        if values:
            service,op=self.service,self.operator
            self.run(lambda:service.enroll(op,person['id'],values['camera']),lambda _:self.mutated('Face enrolled.'))

    def add_role(self):
        self.role_dialog()

    def edit_role(self):
        custom=[r for r in self.role_list if not r['is_builtin']]
        if not custom:
            W.QMessageBox.information(self,'Roles','Create a custom role first. Built-in roles are read-only.')
            return
        values=form_dialog(self,'Choose role',[('role','Role',choices([(r['name'],r['id']) for r in custom]))])
        if values:
            role=next(r for r in custom if r['id']==values['role'])
            self.run(lambda:self.db.role_codes(role['id']),lambda codes:self.role_dialog(role,codes))

    def role_dialog(self,role=None,codes=()):
        fields=[('name','Role name',W.QLineEdit(role['name'] if role else ''))]
        for code,label in PERMISSIONS.items():
            checkbox=W.QCheckBox(label)
            checkbox.setChecked(code in codes)
            fields.append((code,code,checkbox))
        values=form_dialog(self,'Custom role',fields)
        if values:
            db,op=self.db,self.operator
            selected=[code for code in PERMISSIONS if values[code]]
            self.run(lambda:db.save_role(op,values['name'],selected,role['id'] if role else None),lambda _:self.mutated('Role saved and available for operator assignment.'))

    def edit_conflicts(self):
        items=[(code,code) for code in PERMISSIONS]
        values=form_dialog(self,'Conflicting permissions (custom roles)',[
            ('left','Permission A',choices(items)),('right','Permission B',choices(items)),
            ('remove','Remove this conflict',W.QCheckBox())])
        if values:
            db,op=self.db,self.operator
            self.run(lambda:db.save_conflict(op,**values),lambda _:self.mutated('Permission conflict updated.'))

    def add_operator(self):
        self.operator_dialog()

    def edit_operator(self):
        values=form_dialog(self,'Choose operator',[('op','Operator',choices([(o['display_name'],o['id']) for o in self.operator_list]))])
        if values:
            self.operator_dialog(next(o for o in self.operator_list if o['id']==values['op']))

    def operator_dialog(self,operator=None):
        current=next((r['id'] for r in self.role_list if operator and r['name']==operator['role_name']),None)
        values=form_dialog(self,'Operator account',[
            ('login','Login',W.QLineEdit(operator['login'] if operator else '')),
            ('display','Display name',W.QLineEdit(operator['display_name'] if operator else '')),
            ('role','Role',choices([(r['name'],r['id']) for r in self.role_list],current))])
        if values:
            db,op=self.db,self.operator
            self.run(lambda:db.save_operator(op,**values,target=operator['id'] if operator else None),lambda _:self.mutated('Operator saved.'))

    def browse_model(self,field):
        path,_=W.QFileDialog.getOpenFileName(self,'Select local model',field.text(),'ONNX model (*.onnx)')
        if path:
            field.setText(path)

    def detect(self):
        def done(devices):
            self.devices=devices
            for combo in (self.camera_a,self.camera_b):
                combo.clear()
                for device in devices:
                    combo.addItem(device['name'],device['identifier'])
            if len(devices)>1:
                self.camera_b.setCurrentIndex(1)
            saved=self.config.get('cameras',[])
            for combo,device in zip((self.camera_a,self.camera_b),saved):
                index=combo.findData(device['identifier'])
                if index>=0:
                    combo.setCurrentIndex(index)
            self.log(f'Detected {len(devices)} camera(s).','info')
        self.run(detect_devices,done)

    def start_cameras(self):
        ids=[self.camera_a.currentData(),self.camera_b.currentData()]
        if None in ids or len(set(ids))!=2:
            W.QMessageBox.warning(self,'Cameras','Select two different cameras.')
            return
        devices=[next(d for d in self.devices if d['identifier']==identifier) for identifier in ids]
        db,op=self.db,self.operator
        def done(registered):
            self.config.update(self.config_values())
            self.config['cameras']=registered
            save_config(self.config)
            self.service.config=self.config
            self.service.start_cameras(registered)
            self.log('Both camera workers started.','info')
        self.run(lambda:db.register_cameras(op,devices),done)

    def load_models(self):
        if not self.service:
            W.QMessageBox.information(self,'Models','Connect to the initialized database first.')
            return
        self.config.update(self.config_values())
        save_config(self.config)
        self.service.config=self.config
        self.run(self.service.load_models,lambda identifier:self.log('Models loaded: '+identifier,'success'))

    def save_settings(self):
        settings={key:field.value() for key,field in self.setting_fields.items()}
        db,op=self.db,self.operator
        self.run(lambda:db.save_settings(op,settings),lambda _:self.mutated('Settings saved as a new revision.'))

    def apply_retention(self):
        years=self.settings['access_history_retention_years']
        if W.QMessageBox.question(self,'History retention',f'Permanently remove completed attempts and events older than {years} years?')==W.QMessageBox.Yes:
            db,op=self.db,self.operator
            self.run(lambda:db.apply_retention(op),lambda count:self.mutated(f'Retention applied; removed {count} completed attempts.'))

    def display(self,message,color='#f8fafc'):
        self.screen.setText(message)
        self.screen.setStyleSheet(f'background:#0b1220;border:3px solid {color};border-radius:16px;font-size:32px;color:{color};')

    def reset_controller(self):
        if not self.busy and not (self.service and self.service.pending):
            self.display('Naciśnij przycisk, aby rozpocząć')

    def scan(self):
        if not self.service or self.busy:
            return
        self.reset_timer.stop()
        self.display('Skanowanie…','#60a5fa')
        self.run(self.service.scan,self.show_result)
        self.cancel_button.setEnabled(True)

    def show_result(self,result):
        outcome,reason=result['outcome'],result['reason']
        self.pin_input.clear()
        self.pin_panel.setVisible(outcome=='pending')
        if outcome=='pending':
            self.display('Sprawdź kamerę — podaj PIN' if reason=='camera_check_pin' else 'Podaj PIN','#facc15')
            self.pin_input.setFocus()
        elif outcome=='granted':
            self.display('Zatwierdzono','#4ade80')
        elif outcome=='retry':
            self.display('Spróbuj ponownie — jedna osoba przed kamerą','#facc15')
        else:
            self.display('Dostęp odrzucony','#f87171')
        self.log(f'Entry attempt: {outcome}; reason={reason}','success' if outcome=='granted' else ('error' if outcome in ('denied','error') else 'info'))
        if outcome!='pending':
            self.reset_timer.start(int(self.settings['message_display_seconds']*1000))
        self.refresh()

    def submit_pin(self):
        if self.busy or not self.service or not self.service.pending:
            return
        pin=self.pin_input.text()
        self.pin_input.clear()
        self.run(lambda:self.service.submit_pin(pin),self.show_result)

    def cancel_attempt(self):
        if not self.service:
            return
        if self.busy:
            self.service.cancel.set()
        elif self.service.pending:
            self.run(self.service.cancel_pending,lambda _:self.show_result(dict(outcome='retry',reason='cancelled')))

    def tick(self):
        if not self.service:
            return
        snapshots=self.service.snapshots(self.settings)
        self.camera_state.setText(' | '.join(f"{s['device']['name']}: {s['state']}" for s in snapshots) or 'Cameras not started')
        if not self.camera_log_busy:
            changes=self.service.camera_changes(self.settings)
            if changes:
                db=self.db
                self.camera_log_busy=True
                for _,kind,details,recipients in changes:
                    self.log(f"{kind}: {details}; notifications (simulated): {', '.join(recipients) or 'none'}",'error' if recipients else 'technical')
                def record():
                    try:
                        for args in changes:
                            db.camera_event(*args)
                    finally:
                        self.camera_log_busy=False
                self.run(record,exclusive=False)
        if self.service.pending and not self.busy and time.monotonic()>self.service.pending['expires']:
            self.run(lambda:self.service.cancel_pending('pin_timeout'),lambda _:self.show_result(dict(outcome='denied',reason='pin_timeout')))

    def closeEvent(self,event):
        if self.busy:
            if self.service:
                self.service.cancel.set()
            W.QMessageBox.information(self,'Please wait','Finishing the active operation. Close the window again when it finishes.')
            event.ignore()
            return
        if self.service and self.service.pending:
            self.run(lambda:self.service.cancel_pending('application_closed'),lambda _:self.close())
            event.ignore()
            return
        if self.service:
            self.service.stop_cameras()
        event.accept()


def main():
    app=W.QApplication(sys.argv)
    app.setApplicationName('Face Access Control')
    app.setStyle('Fusion')
    APP_DIR.mkdir(parents=True,exist_ok=True)
    instance_lock=C.QLockFile(str(APP_DIR/'application.lock'))
    if not instance_lock.tryLock(100):
        W.QMessageBox.information(None,'Face Access Control','The application is already running.')
        return 1
    window=MainWindow()
    window.show()
    if '--smoke-test' in sys.argv:
        C.QTimer.singleShot(750,app.quit)
    return app.exec()
