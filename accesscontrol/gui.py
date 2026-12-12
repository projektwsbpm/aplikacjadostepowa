"""Four-tab desktop application. Slow work runs outside the Qt GUI thread."""
import json
import logging
from logging.handlers import RotatingFileHandler
import sys
import threading
import time
import uuid
import socket
import hashlib
import re
from pathlib import Path
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from .checkbox_style import apply_checkbox_style
from .gui_messages import warning, style_warning
from . import __version__
from .config import APP_DIR, DEFAULT_DOORBELL_SOUND, DEFAULT_SETTINGS, PERMISSIONS, load_config, save_config, load_password, store_password, store_password_in_vault, model_directory, camera_profile
from .database import Database
from .sql_server_picker import SqlServerPicker
from .maintenance import initialize_database
from .resilient import ResilientDatabase, EntryStorageUnavailable
from .boot import boot_system
from .cameras import detect_devices, sface_model_identifier
from .calibration_report import load_threshold_proposal
from .rules import validate_settings
from .camera_modes import probe_capabilities, mode_text
from .service import AccessService
from .availability_view import AvailabilityView
from .demo_storage import DemoDatabase, MemoryGuardStore
from .pin_guard import PinGuard
from .service_access import service_guard, pin_verifier, verify_service_pin, evidence
from .input_guard import StartRequestGuard
from .power import PowerMonitor, read_power_status
from datetime import datetime, timezone
from .controller_widgets import StatusRing, CameraSymbols
from .event_history import EventHistoryDialog
from .demo_roles import SERVICE_EVENTS
from .role_views import SecurityView, ServicePreview, ReceptionView
from .reception_lan import ReceptionLAN
from .zones import ZONES, zone_title
from .polish import label, details_text, error_text, TIMESTAMP_FORMAT, SETTING_LABELS, PERMISSION_LABELS


class NoWheelMixin:
    """Let the enclosing scroll area handle wheel input, even while focused."""
    def wheelEvent(self, event):
        event.ignore()


class ComboBox(NoWheelMixin, W.QComboBox):
    pass


class SpinBox(NoWheelMixin, W.QSpinBox):
    pass


class DoubleSpinBox(NoWheelMixin, W.QDoubleSpinBox):
    pass


class Bus(C.QObject):
    done=C.Signal(object,object,object)
    scan_event=C.Signal(object)
    health_event=C.Signal(str,str)
    sql_stage=C.Signal(str)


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
    buttons.button(W.QDialogButtonBox.Save).setText('Zapisz')
    buttons.button(W.QDialogButtonBox.Cancel).setText('Anuluj')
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
    widget=ComboBox()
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
    def __init__(self, startup=False):
        super().__init__()
        self.setWindowTitle(f'Face Access Control {__version__}')
        self.resize(1150,840)
        self.demo_active=False
        self.service_console_active=False
        self.service_instruction=False
        self.service_pin_prompt=False
        self.service_errors=[]
        self.service_error_index=0
        self._space_pressed=False
        self._space_long=False
        self._service_guard=None
        self.config=load_config()
        if 'controller_id' not in self.config:
            self.config['controller_id']=str(uuid.uuid4())
            self.config['controller_name']=socket.gethostname()
            if startup and '--demo' not in sys.argv: self.persist_config(self.config)
        self.booting=startup and '--demo' not in sys.argv
        self.boot_started=time.monotonic()
        self.session_started_at=datetime.now(timezone.utc).replace(tzinfo=None)
        self.boot_checks_done=False
        self.health_busy=False
        self.last_sql_background_error=''
        self.health_due=0.0
        self.intercom_endpoint_id=str(uuid.uuid4())
        self.intercom_peer_due=0.0
        self.intercom_peer_busy=False
        self.intercom_target=None
        self.reception_peers={}
        self.active_reception_link=None
        self.waiting_reception_link=None
        self.reception_call_order=[]
        self.reception_talking=False
        self.reception_auto_answer=None
        self.db=None
        self.service=None
        self.permissions=set()
        self.settings=dict(DEFAULT_SETTINGS)
        self.busy=False
        self.devices=[]
        self.people=[]
        self.zones=dict(ZONES)
        self.role_list=[]
        self.operator_list=[]
        self.seen_events=set()
        self.camera_log_busy=False
        self.start_guard=StartRequestGuard()
        self.power_monitor=PowerMonitor()
        self.power_events=[]
        self.power_log_busy=False
        self.power_retry_at=0.0
        self.restore_cameras_pending=False
        self.bus=Bus(self)
        self.bus.done.connect(self._done)
        self.bus.scan_event.connect(self.show_scan_event)
        self.bus.health_event.connect(self.show_health_event)
        self.bus.sql_stage.connect(self.show_sql_stage)
        APP_DIR.mkdir(parents=True,exist_ok=True)
        self.logger=logging.getLogger('accesscontrol')
        self.logger.setLevel(logging.INFO)
        if not self.logger.handlers:
            handler=RotatingFileHandler(APP_DIR/'application.log',maxBytes=2_000_000,backupCount=3,encoding='utf-8')
            handler.setFormatter(logging.Formatter('%(asctime)s %(message)s', datefmt=TIMESTAMP_FORMAT))
            self.logger.addHandler(handler)
        central=W.QWidget()
        root=W.QVBoxLayout(central)
        top=W.QHBoxLayout()
        self.operator_label=W.QLabel('Operator / tryb:')
        top.addWidget(self.operator_label)
        self.accounts=ComboBox()
        self.accounts.setMinimumWidth(300)
        self.accounts.currentIndexChanged.connect(self.switch_operator)
        top.addWidget(self.accounts)
        self.device_mode=choices([
            ('Wyłączone','off'),
            ('Recepcja — stanowisko','reception'),
            ('Recepcja — manipulator','controller'),
            ('Ochrona — stanowisko','security_station'),
            ('Ochrona — manipulator','security_controller'),
        ],self.config.get('device_role',self.config.get('intercom_mode','off')))
        self.device_mode.currentIndexChanged.connect(lambda index:self.sync_device_mode(index,source='top'))
        self.device_mode.hide()
        self.connection_label=W.QLabel('Brak połączenia z bazą')
        top.addWidget(self.connection_label)
        self.battery_label=W.QLabel('Bateria: —')
        top.addWidget(self.battery_label)
        self.mode_label=W.QLabel('')
        self.mode_label.setStyleSheet('color:#facc15;font-weight:bold;')
        top.addWidget(self.mode_label)
        top.addStretch()
        self.refresh_button=button('Odśwież',self.refresh)
        top.addWidget(self.refresh_button)
        root.addLayout(top)
        self.tabs=W.QTabWidget()
        root.addWidget(self.tabs)
        self.build_controller()
        self.build_management()
        self.build_diagnostics()
        self.security_view=SecurityView()
        self.security_view.acknowledge.connect(self.acknowledge_alert)
        self.security_index=self.tabs.addTab(self.security_view,'Ochrona')
        self.reception_view=ReceptionView()
        self.reception_view.action.connect(self.reception_action)
        self.reception_view.waiting_action.connect(self.reception_waiting_action)
        self.reception_view.leave_mode.connect(self.stop_reception_lan)
        self.reception_index=self.tabs.addTab(self.reception_view,'Recepcja')
        self.availability_view=AvailabilityView(self)
        self.availability_index=self.tabs.addTab(self.availability_view,'4 · Harmonogram pracy manipulatora')
        # Stable order: controller, management, configuration, schedule,
        # diagnostics. Role-specific views remain after these five tabs.
        self.diagnostics_index=self.tabs.indexOf(self.diagnostics)
        self.tabs.removeTab(self.diagnostics_index)
        self.availability_index=self.tabs.indexOf(self.availability_view)
        self.tabs.removeTab(self.availability_index)
        self.availability_index=self.tabs.insertTab(3,self.availability_view,'4 · Harmonogram pracy manipulatora')
        self.diagnostics_index=self.tabs.insertTab(4,self.diagnostics,'5 · Diagnostyka')
        self.security_index=self.tabs.indexOf(self.security_view)
        self.reception_index=self.tabs.indexOf(self.reception_view)
        self.reception_lan=ReceptionLAN(self)
        W.QApplication.instance().aboutToQuit.connect(self.reception_lan.stop)
        self.reception_timer=C.QTimer(self)
        self.reception_timer.timeout.connect(self.update_reception)
        self.reception_timer.start(100)
        self.service_preview_timer=C.QTimer(self)
        self.service_preview_timer.timeout.connect(self.update_service_preview)
        self.tabs.currentChanged.connect(self.update_role_preview)
        self.tabs.currentChanged.connect(lambda _:self.focus_pending_pin())
        self.tabs.currentChanged.connect(self.on_controller_tab_changed)
        self.space_timer=C.QTimer(self)
        self.space_timer.setSingleShot(True)
        self.space_timer.setInterval(5000)
        self.space_timer.timeout.connect(self.long_space)
        W.QApplication.instance().installEventFilter(self)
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
        self.log(f'Uruchomiono Face Access Control {__version__}. Powiadomienia są symulowane.','technical')
        self.apply_permissions()
        self.tabs.setCurrentIndex(self.diagnostics_index)
        if '--demo' in sys.argv:
            C.QTimer.singleShot(0,self.start_demo)
        elif self.booting:
            C.QTimer.singleShot(0,self.begin_boot)

    @C.Slot(str,str)
    def show_health_event(self, message, kind):
        self.log(label(message),kind,service_event=message if message in SERVICE_EVENTS else None)

    @C.Slot(str)
    def show_sql_stage(self,message):
        self.log(message,'technical')

    def sync_device_mode(self,index,source='top'):
        """Keep the visible device selector and LAN transport selector equal.

        Previously the lower selector called this method with its own index,
        but the method read the *top* selector anyway.  Selecting a reception
        station therefore silently reverted to ``off`` and the reception
        screen appeared to do nothing.  The source argument makes the two
        controls authoritative in the direction in which the user changed
        them, while the re-entry guard prevents signal recursion.
        """
        if not hasattr(self,'lan_mode') or getattr(self,'_syncing_device_mode',False):
            return
        self._syncing_device_mode=True
        try:
            if source=='lan':
                value=self.lan_mode.currentData()
                top_value=value
            else:
                value=self.device_mode.currentData()
                top_value=value
            value_for_lan=value if value in ('off','controller','reception') else 'off'
            with C.QSignalBlocker(self.lan_mode):
                self.lan_mode.setCurrentIndex(self.lan_mode.findData(value_for_lan))
            with C.QSignalBlocker(self.device_mode):
                self.device_mode.setCurrentIndex(self.device_mode.findData(top_value))
            if hasattr(self,'config'):
                self.config['device_role']=top_value
                self.config['intercom_mode']=value_for_lan
            # Choosing a real station is an action, not merely a label
            # change.  Start it after the combo signal returns so the normal
            # validation (token, SQL heartbeat/IP) is used exactly once.
            if (source in ('top','lan') and value_for_lan!='off' and
                    getattr(self,'db',None) is not None and not getattr(self,'demo_active',False) and
                    'settings.manage' in getattr(self,'permissions',set()) and not getattr(self,'busy',False)):
                C.QTimer.singleShot(0,self.start_reception_lan)
        finally:
            self._syncing_device_mode=False
        if getattr(self,'demo_active',False):
            # DEMO has no LAN transport.  The selector still represents the
            # actual demonstrator station and must switch to the matching
            # built-in role instead of opening a dead configuration window.
            role_name={'controller':'Reception','reception':'Reception',
                       'security_controller':'Security','security_station':'Security'}.get(top_value)
            if top_value=='off':
                role_name='Administrator'
            account=next((item for item in self.operator_list if item.get('role_name')==role_name),None)
            if account and self.accounts.currentData()!=account['id']:
                self.accounts.setCurrentIndex(self.accounts.findData(account['id']))
            self.mode_label.setText('DEMO — '+({'controller':'RECEPCJA · MANIPULATOR',
                                                'reception':'RECEPCJA · STACJA',
                                                'security_controller':'OCHRONA · MANIPULATOR',
                                                'security_station':'OCHRONA · STACJA'}.get(top_value,'KONTROLER')))
            self.apply_permissions()

    def move_diagnostics_last(self):
        index=self.tabs.indexOf(self.diagnostics)
        target=4
        if index<0:
            self.diagnostics_index=index
            return
        if index != target:
            self.tabs.removeTab(index)
            self.diagnostics_index=self.tabs.insertTab(min(target,self.tabs.count()),self.diagnostics,'5 · Diagnostyka')
        else:
            self.diagnostics_index=index
            self.tabs.setTabText(index,'5 · Diagnostyka')
        self.security_index=self.tabs.indexOf(self.security_view)
        self.reception_index=self.tabs.indexOf(self.reception_view)
        self.availability_index=self.tabs.indexOf(self.availability_view)

    def begin_boot(self):
        self.log('BOOT: rozpoczęcie autotestu systemu (minimum 10 sekund).','info')
        def done(result):
            self.db=result['db']
            self.move_diagnostics_last()
            self.service=result['service']
            self.configure_security_capture()
            self.devices=result['devices']
            if self.db:
                self.settings=dict(self.db.cache['settings'])
                self.connection_label.setText('SQL online' if self.db.online else 'SQL offline — karta SD')
            elif result.get('sql_error'):
                error=result['sql_error']
                self.connection_label.setText('SQL offline — brak połączenia')
                self.display('SQL: brak połączenia\n'+error,'#f87171')
                self.log('SQL: '+error,'error',service_event='sql_connection_failed')
            for combo in (self.camera_a,self.camera_b):
                combo.clear()
                for device in self.devices: combo.addItem(device['name'],device['identifier'])
            for combo,device in zip((self.camera_a,self.camera_b),self.config.get('cameras',[])):
                combo.setCurrentIndex(combo.findData(device['identifier']))
            self.boot_checks_done=True
            self.refresh()
        password=self.password.text()
        self.run(lambda:boot_system(dict(self.config),password,self.bus.health_event.emit),done)

    def finish_boot_if_ready(self):
        if not self.booting or not self.boot_checks_done or self.busy or time.monotonic()-self.boot_started<10:
            return
        self.booting=False
        self.log('BOOT zakończony. Szczegóły sprawdzeń powyżej.','info')
        self.apply_permissions()
        self.tabs.setCurrentIndex(0)
        if not self.service:
            self.display('Wymagana konfiguracja','#facc15')

    def persist_config(self, config):
        if not getattr(self,'demo_active',False): save_config(config)

    def configure_security_capture(self):
        if self.db and self.service:
            service=self.service
            self.db.set_security_capture(lambda:evidence(service.snapshots(self.settings)))

    def start_demo(self):
        if self.db is not None or self.busy or self.booting:return
        self.demo_active=True
        # No production credentials, service PIN, or identifiers enter the RAM backend.
        cfg={k:v for k,v in self.config.items() if k not in ('server','database','username','trust_certificate','integrated','intercom_token','intercom_host','service_pin_verifier')}
        cfg.update(service_console_enabled=False,extended_security_alerts=False,intercom_mode='off')
        self.password.clear()
        self.server.clear();self.database.clear();self.username.clear()
        self.reception_lan.stop()
        def work():
            db=DemoDatabase(cfg,self.bus.health_event.emit)
            try:devices=detect_devices()
            except Exception:devices=[]
            return db,devices
        def done(result):
            self.db, self.devices=result
            self.move_diagnostics_last()
            self.config=dict(self.db.config)
            self.service=AccessService(self.db,self.config)
            self.configure_security_capture()
            self._service_guard=PinGuard(MemoryGuardStore())
            self.service_enabled.setChecked(False)
            self.extended_alerts.setChecked(False)
            self.bell_visible.setChecked(bool(self.config.get('doorbell_visible',True)))
            self.service_pin_field.clear()
            for key,field in self.simulation_fields.items():
                with C.QSignalBlocker(field):field.setChecked(bool(self.config.get(key)))
            for combo in (self.camera_a,self.camera_b):
                combo.clear()
                for device in self.devices:combo.addItem(device['name'],device['identifier'])
            if len(self.devices)>1:self.camera_b.setCurrentIndex(1)
            self.restore_cameras_pending=bool(cfg.get('cameras'))
            self.mode_label.setText('DEMO — DANE WYŁĄCZNIE W RAM')
            self.connection_label.setText('DEMO — bez SQL')
            self.setWindowTitle(f'Face Access Control {__version__} — DEMO RAM')
            self.terminal.clear();self.service_terminal.clear()
            self.log('Uruchomiono odizolowane demo; osoby, wzorce, PIN-y, strefy i logi znikną po zamknięciu.','success')
            self.refresh()
        self.run(work,done)

    def change_simulation(self):
        if self.busy or (self.service and self.service.pending): return
        self.config.update({key:field.isChecked() for key,field in self.simulation_fields.items()})
        self.config['sd_capacity_mb']=self.sd_capacity.value()
        self.persist_config(self.config)
        if isinstance(self.db,ResilientDatabase):
            db=self.db;cfg=dict(self.config)
            def work():
                db.card.capacity=cfg['sd_capacity_mb']*1024*1024
                db.set_flags(cfg)
                return db.health()
            self.run(work,lambda _:self.refresh())
        else:
            self.log('Zapisano ustawienia symulacji. Zostaną sprawdzone przy połączeniu lub następnym starcie.','info')

    def toggle_camera_failure(self, enabled):
        if not self.service or len(self.service.cameras)!=2:
            return
        self.service.simulate_camera_failure=enabled
        self.log('Włączono symulację awarii obu kamer.' if enabled
                 else 'Wyłączono symulację awarii obu kamer.')

    def poll_backend(self):
        if self.booting or self.health_busy or self.busy or not isinstance(self.db,ResilientDatabase) or time.monotonic()<self.health_due:
            return
        db=self.db
        self.health_busy=True
        self.health_due=time.monotonic()+10
        def work():
            try:
                online=db.health()
                return online,getattr(db,'last_health_error','')
            except Exception as exc: return False,error_text(exc)
            finally: self.health_busy=False
        def done(result):
            online,error=result
            self.connection_label.setText(('DEMO RAM' if online else 'DEMO RAM — symulacja offline') if self.demo_active else ('SQL online' if online else 'SQL offline — karta SD'))
            if error:
                if error!=self.last_sql_background_error:
                    self.last_sql_background_error=error
                    self.log('SQL: '+error,'error',service_event='sql_connection_failed')
                    self.display('SQL offline\nsprawdź diagnostykę','#f87171')
            else:
                self.last_sql_background_error=''
            try:
                status=db.card.status()
                self.sd_status.setText(f"Karta SD: {status['percent']:.1f}% z {status['capacity']//(1024*1024)} MB | {db.card.root}")
            except OSError as exc:
                self.sd_status.setText(str(exc))
            if self.tabs.currentIndex()==self.security_index and not self.busy:
                self.refresh()
        self.run(work,done,exclusive=False)

    def auto_connect(self):
        if self.db is not None or self.busy:
            return
        if not self.config.get('server') or not self.config.get('database'):
            return
        if not self.config.get('integrated',True) and not self.password.text():
            self.log('Automatyczne połączenie: brak zapamiętanego hasła SQL. Podaj hasło w Konfiguracji i kliknij „Połącz / sprawdź”.','info')
            return
        self.log('Automatyczne łączenie z zapamiętaną bazą danych…','info')
        self.connection_label.setText('Łączenie z bazą…')
        self.connect_db()

    @property
    def operator(self):
        selection=self.accounts.currentData()
        return selection[0] if isinstance(selection,tuple) else selection

    @property
    def reception_panel_mode(self):
        return ('reception.control' in self.permissions and not self.administrator_mode
                and not self.security_mode and not self.service_mode
                and self.config.get('device_role')!='controller')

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
            if self.db is None:
                self.demo_active=False
                self.connection_label.setText('Brak połączenia z bazą')
            message=error_text(error)
            if self.password.text():
                message=message.replace(self.password.text(),'[redacted]')
            lowered=message.lower()
            sql_failure=('sql' in lowered or 'połącz' in lowered or 'firewall' in lowered
                         or 'odmowa dostępu' in lowered or 'connection' in lowered)
            self.log(message,'error',service_event='sql_connection_failed' if sql_failure else None)
            if self.booting:
                self.boot_checks_done=True
            elif isinstance(error,EntryStorageUnavailable):
                self.reset_timer.stop()
                self.display('System niedostępny —\nskontaktuj się\nz ochroną','#ef4444')
            elif exclusive:
                self.display('Błąd — dostęp zablokowany','#ef4444')
                warning(self,'Operacja nie powiodła się',message)
        elif callback:
            try:
                callback(result)
            except Exception as exc:
                self.log(error_text(exc),'error')
                warning(self,'Operacja nie powiodła się',error_text(exc))
        self.apply_permissions()

    def log(self,message,kind='info',persist=True,*,service_event=None):
        if persist and not getattr(self,'demo_active',False): self.logger.info('%s %s',kind.upper(),message)
        colors={'success':'#4ade80','error':'#f87171','info':'#facc15','technical':'#60a5fa'}
        terminals=[self.terminal]
        if service_event in SERVICE_EVENTS:
            terminals.append(self.service_terminal)
        for terminal in terminals:
            scroll=terminal.verticalScrollBar()
            follow=scroll.value()>=scroll.maximum()-4
            cursor=terminal.textCursor()
            cursor.movePosition(G.QTextCursor.End)
            fmt=G.QTextCharFormat();fmt.setForeground(G.QColor(colors.get(kind,colors['technical'])))
            cursor.insertText(time.strftime('%H:%M:%S')+'  ',fmt)
            # Keep the event readable while marking each diagnostic value by
            # its own state instead of painting the whole row one colour.
            parts=[]; pos=0
            pattern=re.compile(r'(Problem z kadrem:\s*(?:tak|nie)|Wykryto obrys:\s*(?:tak|nie)|Obrys potwierdzony[^;\n]*:\s*(?:tak|nie)|Zaakceptowana|Odmowa|odrzucona|Podejrzenie|Błąd|Nie wykryto|brak obrazu|offline|online|\bOK\b)',re.I)
            value_colors={'tak':'#f87171','nie':'#4ade80','zaakceptowana':'#4ade80','odmowa':'#f87171','odrzucona':'#f87171','podejrzenie':'#f87171','błąd':'#f87171','nie wykryto':'#4ade80','brak obrazu':'#f87171','offline':'#f87171','online':'#4ade80','ok':'#4ade80'}
            for match in pattern.finditer(message):
                if match.start()>pos: cursor.insertText(message[pos:match.start()],fmt)
                part=match.group(0); p=G.QTextCharFormat(); key=part.lower().split(':')[-1].strip()
                if key in ('tak','nie') and ':' in part: key=part.lower().rsplit(':',1)[-1].strip()
                p.setForeground(G.QColor(value_colors.get(key,colors.get(kind,colors['technical']))))
                cursor.insertText(part,p);pos=match.end()
            cursor.insertText(message[pos:]+'\n',fmt)
            if follow:
                scroll.setValue(scroll.maximum())

    def build_controller(self):
        panel=W.QWidget()
        columns=W.QHBoxLayout(panel)
        controller=W.QWidget()
        columns.addWidget(controller,1)
        self.service_preview=ServicePreview()
        self.service_preview.hide()
        columns.addWidget(self.service_preview,1)
        layout=W.QVBoxLayout(controller)
        layout.setSpacing(6)
        layout.addSpacing(12)
        self.service_banner=W.QLabel('Tryb serwisowy')
        self.service_banner.setStyleSheet('color:#facc15;font-size:19px;font-weight:bold;')
        self.service_banner.hide()
        layout.addWidget(self.service_banner,0,C.Qt.AlignHCenter)
        layout.addWidget(CameraSymbols(),0,C.Qt.AlignHCenter)
        self.screen=StatusRing()
        self.screen.clicked.connect(self.scan)
        self.scan_button=self.screen
        layout.addWidget(self.screen,0,C.Qt.AlignHCenter)
        self.controller_call_status=W.QLabel()
        self.controller_call_status.setStyleSheet('font-size:19px;font-weight:bold;')
        self.controller_call_status.hide()
        layout.addWidget(self.controller_call_status,0,C.Qt.AlignHCenter)
        self.pin_panel=W.QWidget()
        self.pin_panel.setFixedWidth(280)
        pin_layout=W.QVBoxLayout(self.pin_panel)
        pin_layout.setContentsMargins(0,0,0,0)
        self.pin_input=secret()
        self.pin_input.setMaxLength(8)
        self.pin_input.setAlignment(C.Qt.AlignCenter)
        self.pin_input.setValidator(G.QRegularExpressionValidator(C.QRegularExpression('[0-9]{0,8}')))
        self.pin_input.returnPressed.connect(self.submit_pin)
        pin_layout.addWidget(self.pin_input)
        keys=W.QGridLayout()
        for i,label in enumerate(['1','2','3','4','5','6','7','8','9','⌫','0','OK']):
            handler=lambda checked=False,t=label:self.keypad_press(t)
            key_button=button(label,handler)
            key_button.setMinimumHeight(36)
            key_button.setFocusPolicy(C.Qt.NoFocus)
            keys.addWidget(key_button,i//3,i%3)
        pin_layout.addLayout(keys)
        layout.addWidget(self.pin_panel,0,C.Qt.AlignHCenter)
        self.pin_panel.hide()
        self.service_navigation=W.QWidget()
        service_buttons=W.QHBoxLayout(self.service_navigation)
        for text,step in [('4 · Poprzedni',-1),('6 · Następny',1),('0 · Wyjście',0)]:
            service_buttons.addWidget(button(text,lambda checked=False,n=step:self.navigate_service(n)))
        layout.addWidget(self.service_navigation,0,C.Qt.AlignHCenter)
        self.service_navigation.hide()
        self.cancel_button=button('Anuluj',self.cancel_attempt)
        self.cancel_button.setFixedWidth(280)
        layout.addWidget(self.cancel_button,0,C.Qt.AlignHCenter)
        layout.addStretch()
        self.doorbell_button=button('🔔',self.ring_doorbell)
        self.doorbell_button.setAccessibleName('Dzwonek')
        self.doorbell_button.setToolTip('Zadzwoń')
        self.doorbell_button.setFixedSize(64,48)
        self.doorbell_button.setStyleSheet('font-size:24px;')
        self.doorbell_button.setFocusPolicy(C.Qt.NoFocus)
        layout.addWidget(self.doorbell_button,0,C.Qt.AlignHCenter)
        self.controller_hint=W.QLabel('Symulowany kontroler ścienny')
        layout.addWidget(self.controller_hint,0,C.Qt.AlignHCenter)
        self.tabs.addTab(panel,'1 · Kontroler')

    def build_management(self):
        self.management=W.QWidget()
        layout=W.QVBoxLayout(self.management)
        self.actions={}
        bar=W.QHBoxLayout()
        for title,permission,callback in [('Dodaj osobę','users.create',self.add_person),('Edytuj','users.edit',self.edit_person),
                ('Usuń','users.delete',self.delete_person),('Zarejestruj twarz','users.edit',self.enroll),
                ('Strefy użytkownika','users.zones',self.edit_user_zones),('Zmień PIN','pins.change',self.change_pin),('Sprawdź PIN','pins.test',self.test_pin)]:
            control=button(title,callback)
            bar.addWidget(control)
            self.actions[control]=permission
        layout.addLayout(bar)
        self.people_table=self.table()
        layout.addWidget(self.people_table,2)
        layout.addWidget(W.QLabel('Historia prób wejścia — wszystkie wyniki, ostatnie 500 wpisów (bez wyjść)'))
        self.history_table=self.table()
        layout.addWidget(self.history_table,2)
        self.identity_group=W.QGroupBox('Operatorzy aplikacji i role uprawnień')
        identity_layout=W.QVBoxLayout(self.identity_group)
        explanation=W.QLabel('Operator to konto obsługi aplikacji. Administrator to operator z rolą Administrator.\nOsoby korzystające z kontrolera dodaje się osobno przyciskiem „Dodaj osobę”.')
        explanation.setWordWrap(True)
        identity_layout.addWidget(explanation)
        self.identity_tabs=W.QTabWidget()
        identity_layout.addWidget(self.identity_tabs)
        for title,table_name,actions in [
            ('Operatorzy','operators_table',[('Dodaj operatora','operators.manage',self.add_operator),('Edytuj zaznaczonego operatora','operators.manage',self.edit_operator)]),
            ('Role i uprawnienia','roles_table',[('Dodaj rolę','roles.manage',self.add_role),('Edytuj zaznaczoną rolę','roles.manage',self.edit_role),('Usuń zaznaczoną rolę','roles.manage',self.delete_role)])]:
            page=W.QWidget()
            page_layout=W.QVBoxLayout(page)
            bar=W.QHBoxLayout()
            for title_action,permission,callback in actions:
                control=button(title_action,callback)
                bar.addWidget(control)
                self.actions[control]=permission
            page_layout.addLayout(bar)
            table=self.table()
            setattr(self,table_name,table)
            page_layout.addWidget(table)
            self.identity_tabs.addTab(page,title)
        layout.addWidget(self.identity_group,2)
        self.controller_zone_group=W.QGroupBox('Przypisanie manipulatora do strefy')
        zone_layout=W.QHBoxLayout(self.controller_zone_group)
        zone_layout.addWidget(W.QLabel('Manipulator obsługuje jedną strefę; użytkownik może mieć dostęp do kilku.'))
        zone_button=button('Wybierz manipulator i strefę',self.assign_controller_zone)
        self.actions[zone_button]='controllers.zones'
        zone_layout.addWidget(zone_button)
        create_zone_button=button('Dodaj strefę',self.create_zone)
        self.actions[create_zone_button]='zones.manage'
        zone_layout.addWidget(create_zone_button)
        layout.addWidget(self.controller_zone_group)
        self.tabs.addTab(self.management,'2 · Zarządzanie')

    def build_diagnostics(self):
        self.configuration=W.QWidget()
        layout=W.QVBoxLayout(self.configuration)
        scroll=W.QScrollArea()
        scroll.setWidgetResizable(True)
        contents=W.QWidget()
        body=W.QVBoxLayout(contents)
        self.config_group=W.QGroupBox('Połączenie z SQL Server')
        form=W.QFormLayout(self.config_group)
        self.server_picker=SqlServerPicker(self.config.get('server',r'.\SQLEXPRESS'))
        self.server=self.server_picker.lineEdit()
        self.database=W.QLineEdit(self.config.get('database','FaceAccessControl'))
        self.username=W.QLineEdit(self.config.get('username',''))
        self.password=secret()
        try:
            self.password.setText(load_password(self.config))
        except Exception:
            pass
        self.integrated=W.QCheckBox('Uwierzytelnianie Windows')
        self.integrated.setChecked(self.config.get('integrated',True))
        self.trust=W.QCheckBox('Ufaj certyfikatowi serwera (lokalne środowisko szkolne)')
        self.trust.setChecked(self.config.get('trust_certificate',False))
        self.remember=W.QCheckBox('Zapisz także w Menedżerze poświadczeń Windows')
        self.create_db=W.QCheckBox('Utwórz bazę, jeśli nie istnieje (wymaga uprawnień na serwerze)')
        for label,widget in [('Serwer / instancja',self.server_picker),('Baza danych',self.database),('',self.integrated),('Login SQL',self.username),('Hasło SQL',self.password),('',self.trust),('',self.remember),('',self.create_db)]:
            form.addRow(label,widget)
        bar=W.QHBoxLayout()
        bar.addWidget(button('Połącz / sprawdź',self.connect_db))
        bar.addWidget(button('Inicjalizuj bazę',self.initialize_db))
        form.addRow(bar)
        self.demo_button=button('Uruchom odizolowane DEMO bez SQL',self.start_demo)
        form.addRow(self.demo_button)
        demo_note=W.QLabel('Dane demonstracyjne są ulotne. Powrót do SQL wymaga ponownego uruchomienia programu.')
        demo_note.setWordWrap(True);form.addRow(demo_note)
        body.addWidget(self.config_group)
        self.camera_group=W.QGroupBox('Kamery i lokalne modele rozpoznawania')
        form=W.QFormLayout(self.camera_group)
        self.camera_a=ComboBox()
        self.camera_b=ComboBox()
        self.camera_profile_labels=[]
        for title,combo in (('Kamera A',self.camera_a),('Kamera B',self.camera_b)):
            row=W.QHBoxLayout()
            row.addWidget(combo,1)
            row.addWidget(button('Możliwości i tryb',lambda checked=False,c=combo:self.camera_options(c)))
            form.addRow(title,row)
            summary=W.QLabel()
            summary.setWordWrap(True)
            self.camera_profile_labels.append((combo,summary))
            combo.currentIndexChanged.connect(self.update_camera_profile_labels)
            form.addRow(summary)
        self.single_camera=W.QCheckBox('Tryb awaryjny do testów — jedna kamera (A)')
        self.single_camera.setChecked(bool(self.config.get('single_camera_test',False)))
        self.single_camera.toggled.connect(lambda enabled:self.camera_b.setEnabled(not enabled))
        self.camera_b.setEnabled(not self.single_camera.isChecked())
        form.addRow(self.single_camera)
        note=W.QLabel('Zmiana trybu działa po kliknięciu „Uruchom wybrane kamery”. W trybie jednej kamery jej awaria nie włącza samego PIN-u.')
        note.setWordWrap(True)
        form.addRow(note)
        bar=W.QHBoxLayout()
        bar.addWidget(button('Wykryj kamery',self.detect))
        self.start_camera_button=button('Uruchom wybrane kamery',self.start_cameras)
        bar.addWidget(self.start_camera_button)
        form.addRow(bar)
        default_models=model_directory()
        self.detector=W.QLineEdit(str(default_models/'face_detection_yunet_2023mar.onnx'))
        self.recognizer=W.QLineEdit(str(default_models/'face_recognition_sface_2021dec.onnx'))
        for title,field in [('YuNet ONNX',self.detector),('SFace ONNX',self.recognizer)]:
            field.setReadOnly(True)
            form.addRow(title,field)
        location=W.QLabel('Modele są zawsze odczytywane z folderu models obok aplikacji, w tym oba modele antyspoofingu.')
        location.setWordWrap(True)
        form.addRow(location)
        form.addRow(button('Wczytaj / sprawdź modele',self.load_models))
        self.camera_state=W.QLabel('Kamery nie są uruchomione')
        self.camera_state.setWordWrap(True)
        form.addRow(self.camera_state)
        body.addWidget(self.camera_group)
        self.doorbell_group=W.QGroupBox('Dzwonek manipulatora')
        bell_form=W.QFormLayout(self.doorbell_group)
        self.doorbell_path=W.QLineEdit(self.config.get('doorbell_sound_path',''))
        self.doorbell_path.setPlaceholderText('Nazwa pliku.wav — w folderze sounds obok aplikacji')
        bell_form.addRow('Plik WAV (PCM; LAN do 16 MB)',self.doorbell_path)
        bell_buttons=W.QHBoxLayout()
        bell_buttons.addWidget(button('Wybierz plik',self.choose_doorbell_sound))
        bell_buttons.addWidget(button('Zapisz dźwięk',self.save_doorbell_sound))
        bell_buttons.addWidget(button('Odtwórz testowo',self.test_doorbell_sound))
        bell_form.addRow(bell_buttons)
        body.addWidget(self.doorbell_group)
        self.service_config_group=W.QGroupBox('Serwis lokalny i alerty ochrony')
        service_form=W.QFormLayout(self.service_config_group)
        self.service_pin_field=secret();self.service_pin_field.setMaxLength(8)
        self.service_pin_field.setValidator(G.QRegularExpressionValidator(C.QRegularExpression('[0-9]{0,8}')))
        self.service_pin_field.setPlaceholderText('8 cyfr; puste = nie zmieniaj')
        self.service_enabled=W.QCheckBox('Zezwalaj na uruchomienie trybu serwisowego przytrzymaniem spacji')
        self.service_enabled.setChecked(bool(self.config.get('service_console_enabled',False)))
        self.bell_visible=W.QCheckBox('Wyświetlaj dzwonek na manipulatorze')
        self.bell_visible.setChecked(bool(self.config.get('doorbell_visible',True)))
        self.extended_alerts=W.QCheckBox('Rozszerzone alerty ochrony ze zdjęciem (symulacja)')
        self.extended_alerts.setChecked(bool(self.config.get('extended_security_alerts',False)))
        service_form.addRow('Nowy PIN serwisowy',self.service_pin_field)
        service_form.addRow(self.service_enabled);service_form.addRow(self.bell_visible);service_form.addRow(self.extended_alerts)
        service_form.addRow(button('Zapisz ustawienia serwisu i ochrony',self.save_service_options))
        body.addWidget(self.service_config_group)
        self.lan_group=W.QGroupBox('Tryb urządzenia i interkom — dwa komputery LAN')
        lan_form=W.QFormLayout(self.lan_group)
        self.lan_mode=choices([('Wyłączone (lokalne demo)','off'),
                               ('Recepcja — manipulator (komputer przy wejściu)','controller'),
                               ('Recepcja — stacja (komputer recepcji)','reception')],self.config.get('intercom_mode','off'))
        self.lan_mode.currentIndexChanged.connect(lambda _: self.sync_device_mode(self.lan_mode.currentIndex(),source='lan'))
        self.lan_host=W.QLineEdit(self.config.get('intercom_host',''))
        self.lan_host.setPlaceholderText('Automatyczne wykrywanie — pozostaw puste')
        self.lan_port=SpinBox();self.lan_port.setRange(1024,65535)
        self.lan_port.setValue(int(self.config.get('intercom_port',47861)))
        self.lan_token=W.QLineEdit(self.config.get('intercom_token',uuid.uuid4().hex))
        # The device mode is selected once at the top of the window; keeping a
        # second visible selector here caused the two controls to disagree.
        self.lan_mode.hide()
        for title,field in [('IP (opcjonalnie)',self.lan_host),
                            ('Port TCP i UDP',self.lan_port),('Wspólny kod parowania',self.lan_token)]:
            lan_form.addRow(title,field)
        self.echo_guard=W.QCheckBox('Eliminacja echa akustycznego (AEC)')
        self.echo_guard.setChecked(bool(self.config.get('intercom_echo_guard',True)))
        self.echo_guard.setToolTip('Usuwa z mikrofonu echo odtwarzane przez głośniki. Przy słuchawkach można wyłączyć.')
        lan_form.addRow(self.echo_guard)
        lan_form.addRow(button('Zapisz i uruchom połączenie',self.start_reception_lan))
        lan_form.addRow(button('Rozłącz',self.stop_reception_lan))
        self.lan_status=W.QLabel('Nie połączono. Wybierz typ urządzenia: Recepcja — manipulator albo Recepcja — stacja.')
        self.lan_status.setWordWrap(True)
        lan_form.addRow(self.lan_status)
        body.addWidget(self.lan_group)
        self.settings_group=W.QGroupBox('Progi decyzji i czasy')
        form=W.QFormLayout(self.settings_group)
        self.setting_fields={}
        for key,value in DEFAULT_SETTINGS.items():
            field=SpinBox() if isinstance(value,int) else DoubleSpinBox()
            field.setRange(0,10000 if isinstance(value,int) else 300)
            if key in ('battery_monitor_threshold','battery_critical_threshold'):
                field.setRange(1,100)
            elif key=='antispoof_threshold':
                field.setRange(0.5,0.99)
                field.setSingleStep(0.01)
            field.setValue(value)
            self.setting_fields[key]=field
            form.addRow(SETTING_LABELS[key],field)
        form.addRow(W.QLabel('Dopasowanie: skala 0–100 pkt po kalibracji (51 SFace → 80 pkt); nie jest prawdopodobieństwem.'))
        form.addRow(button('Wczytaj raport kalibracji JSON',self.import_calibration))
        form.addRow(button('Zapisz ustawienia',self.save_settings))
        form.addRow(button('Przywróć domyślne',self.restore_default_settings))
        form.addRow(button('Usuń historię starszą niż okres retencji',self.apply_retention))
        body.addWidget(self.settings_group)
        self.simulation_group=W.QGroupBox('Wirtualna karta SD i symulacje awarii')
        simulation_layout=W.QFormLayout(self.simulation_group)
        self.sd_capacity=SpinBox()
        self.sd_capacity.setRange(1,1024)
        self.sd_capacity.setValue(int(self.config.get('sd_capacity_mb',64)))
        simulation_layout.addRow('Pojemność karty SD (MB)',self.sd_capacity)
        self.simulation_fields={}
        for key,title in [('simulate_db_failure','Symuluj awarię bazy SQL'),
                          ('simulate_sd_failure','Symuluj awarię karty SD'),
                          ('simulate_sd_full','Symuluj przepełnienie karty SD'),
                          ('simulate_controller_offline','Symuluj manipulator offline ponad 24 h (monitor przy bazie)')]:
            field=W.QCheckBox(title)
            field.setChecked(bool(self.config.get(key,False)))
            self.simulation_fields[key]=field
            simulation_layout.addRow(field)
            field.toggled.connect(self.change_simulation)
        self.simulate_battery=W.QCheckBox('Symuluj spadek baterii (po wykryciu pracy na baterii)')
        self.simulate_battery.setToolTip('Po rzeczywistym odłączeniu zasilacza: alert monitoringu, po 5 s alert krytyczny.')
        simulation_layout.addRow(self.simulate_battery)
        self.camera_failure=W.QCheckBox('Symuluj awarię obu kamer (wejście tylko PIN-em)')
        self.camera_failure.toggled.connect(self.toggle_camera_failure)
        simulation_layout.addRow(self.camera_failure)
        self.sd_capacity.editingFinished.connect(self.change_simulation)
        self.sd_status=W.QLabel('Karta SD: oczekiwanie na sprawdzenie')
        self.sd_status.setWordWrap(True)
        simulation_layout.addRow(self.sd_status)
        note=W.QLabel('Czyszczenie od 90%: tylko logi potwierdzone w SQL. Niewysłane wpisy pozostają na karcie. Brak miejsca i brak SQL blokują wejścia. Powiadomienia są symulowane.')
        note.setWordWrap(True)
        simulation_layout.addRow(note)
        body.addWidget(self.simulation_group)
        scroll.setWidget(contents)
        layout.addWidget(scroll)
        self.tabs.addTab(self.configuration,'3 · Konfiguracja')
        self.diagnostics=W.QWidget()
        layout=W.QVBoxLayout(self.diagnostics)
        header=W.QHBoxLayout()
        header.addWidget(W.QLabel('Bieżące uruchomienie — powiadomienia są SYMULOWANE'))
        self.log_history_button=button('Przeglądaj historię logów',self.open_event_history)
        header.addWidget(self.log_history_button)
        header.addStretch()
        header.addWidget(button('Przewiń na dół',self.scroll_diagnostics_down))
        layout.addLayout(header)
        self.terminal=W.QTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.document().setMaximumBlockCount(3000)
        self.terminal.setMinimumHeight(150)
        layout.addWidget(self.terminal,2)
        self.service_terminal=W.QTextEdit()
        self.service_terminal.setReadOnly(True)
        self.service_terminal.document().setMaximumBlockCount(3000)
        self.service_terminal.hide()
        layout.addWidget(self.service_terminal,2)
        self.tabs.addTab(self.diagnostics,'4 · Diagnostyka')

    def open_event_history(self):
        if not self.db or not self.permissions&{'diagnostics.view','service.mode'}:
            return
        EventHistoryDialog(self.db,self.operator,self).exec()

    @property
    def administrator_mode(self):
        account=next((o for o in self.operator_list if o['id']==self.operator),None)
        return bool(account and account.get('role_name')=='Administrator')

    @property
    def service_mode(self):
        return 'service.mode' in self.permissions and 'diagnostics.view' not in self.permissions

    @property
    def security_mode(self):
        return 'security.alerts' in self.permissions and 'settings.manage' not in self.permissions

    def scroll_diagnostics_down(self):
        terminal=self.service_terminal if self.service_mode else self.terminal
        terminal.verticalScrollBar().setValue(terminal.verticalScrollBar().maximum())

    def update_role_preview(self,*_):
        preview=(self.service_mode or self.service_console_active) and self.tabs.currentIndex()==0
        self.service_preview.setVisible(preview)
        if preview:
            self.service_preview_timer.start(100)
        else:
            self.service_preview_timer.stop()
            self.service_preview.render(())

    def update_service_preview(self):
        if (self.service_mode or self.service_console_active) and self.tabs.currentIndex()==0:
            snapshots=self.service.snapshots(self.settings,copy_frame=False) if self.service else ()
            self.service_preview.render(snapshots)

    def acknowledge_alert(self,event_id):
        if 'security.alerts' in self.permissions and self.db and self.db.online:
            db,operator=self.db,self.operator
            self.run(lambda:db.acknowledge_security_alert(operator,event_id),lambda _:self.refresh())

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
        widget.setHorizontalHeaderLabels([label(x) for x in columns])
        widget.setRowCount(len(records))
        for row,record in enumerate(records):
            for col,key in enumerate(columns):
                widget.setItem(row,col,W.QTableWidgetItem('' if record[key] is None else (label(record[key]) if key in ('status','method','decision','reason_code') else str(record[key]))))
        widget.resizeColumnsToContents()

    def apply_permissions(self):
        bootstrap=self.db is None
        pending=bool(self.service and self.service.pending)
        self.accounts.setEnabled(not self.busy and not pending and not self.service_pin_prompt and not self.service_console_active)
        self.refresh_button.setEnabled(bool(self.db) and not self.busy)
        self.scan_button.setEnabled(bool(self.db) and not self.booting and not self.service_pin_prompt and not self.service_console_active)  # Count presses even while a scan/PIN is pending.
        self.pin_panel.setEnabled(not self.busy and (self.service_pin_prompt or self.service_console_active or not self.service_mode))
        self.cancel_button.setEnabled(bool(self.service_pin_prompt or self.service_console_active or (self.service and (pending or self.service.active_attempt or (self.service_mode and self.busy)))))
        self.management.setEnabled(not self.busy)
        service_mode=self.service_mode
        restricted=service_mode or self.security_mode
        management_codes=set(self.actions.values())|{'users.view','history.view'}
        management=not restricted and bool(self.permissions&management_codes)
        configuration=not restricted and (bootstrap or 'settings.manage' in self.permissions)
        diagnostics=self.booting or bootstrap or (not self.security_mode and bool(self.permissions&{'diagnostics.view','service.mode'}))
        for index,visible in ((self.tabs.indexOf(self.management),management),
                              (self.tabs.indexOf(self.configuration),configuration),
                              (self.diagnostics_index,diagnostics),
                              (self.security_index,'security.alerts' in self.permissions and not service_mode and not self.administrator_mode),
                              (self.availability_index,not restricted and 'settings.manage' in self.permissions)):
            self.tabs.setTabVisible(index,visible)
            self.tabs.setTabEnabled(index,visible)
        # Operator roles select the station view. LAN mode only controls the
        # transport, so a Reception/Security operator must not fall back to
        # the wall-controller screen just because LAN is disconnected.
        reception_only=self.reception_panel_mode
        reception_controller=('reception.control' in self.permissions and not self.administrator_mode
                              and not restricted and self.config.get('device_role')=='controller')
        security_only=self.security_mode and not service_mode
        if reception_only:
            for index in range(self.tabs.count()):
                self.tabs.setTabVisible(index,index==self.reception_index)
                self.tabs.setTabEnabled(index,index==self.reception_index)
            self.tabs.setCurrentIndex(self.reception_index)
        elif security_only:
            for index in range(self.tabs.count()):
                self.tabs.setTabVisible(index,index==self.security_index)
                self.tabs.setTabEnabled(index,index==self.security_index)
            self.tabs.setCurrentIndex(self.security_index)
        elif reception_controller:
            for index in range(self.tabs.count()):
                self.tabs.setTabVisible(index,index==0)
                self.tabs.setTabEnabled(index,index==0)
            self.tabs.setCurrentIndex(0)
        else:
            self.tabs.setTabVisible(0,True)
            self.tabs.setTabEnabled(0,True)
        self.update_reception()
        current=self.tabs.currentIndex()
        if current<0 or not self.tabs.isTabVisible(current) or not self.tabs.isTabEnabled(current):
            self.tabs.setCurrentIndex(0)
        for control,permission in self.actions.items():
            control.setEnabled(permission in self.permissions and not self.busy)
        self.controller_zone_group.setVisible(bool(self.permissions&{'controllers.zones','zones.manage'}))
        self.identity_group.setVisible(bool(self.permissions & {'roles.manage','operators.manage'}))
        self.people_table.setVisible('users.view' in self.permissions)
        self.history_table.setVisible('history.view' in self.permissions)
        allowed=(bootstrap or 'settings.manage' in self.permissions) and not self.busy and not pending
        self.config_group.setEnabled(allowed and not self.demo_active)
        self.demo_button.setEnabled(allowed and bootstrap and not self.booting and not self.demo_active)
        self.service_config_group.setEnabled(allowed and not bootstrap)
        # Leave the schedule controls clickable while SQL is offline so the
        # user receives a truthful reason in the log instead of a dead button.
        self.availability_view.setEnabled(allowed and not bootstrap)
        bell_layout=self.doorbell_button.parentWidget().layout()
        bell_anchor=self.pin_panel if reception_controller else self.controller_hint
        if bell_layout.indexOf(self.doorbell_button)+1!=bell_layout.indexOf(bell_anchor):
            bell_layout.removeWidget(self.doorbell_button)
            bell_layout.insertWidget(bell_layout.indexOf(bell_anchor),self.doorbell_button,0,C.Qt.AlignHCenter)
        self.doorbell_button.setVisible((reception_controller or bool(self.config.get('doorbell_visible',True))) and not self.service_console_active and not self.service_pin_prompt)
        self.camera_group.setEnabled(allowed)
        self.doorbell_group.setEnabled(allowed)
        self.lan_group.setEnabled(allowed and not self.demo_active)
        offline=isinstance(self.db,ResilientDatabase) and not self.db.online
        self.settings_group.setEnabled(not bootstrap and allowed and not offline)
        self.simulation_group.setEnabled(allowed and not self.booting)
        if not allowed and self.simulate_battery.isChecked():
            # Keep a running simulation while the worker is busy; role changes stop it below.
            if not (bootstrap or 'settings.manage' in self.permissions):
                self.simulate_battery.setChecked(False)
        two_cameras=bool(self.service and len(self.service.cameras)==2)
        with C.QSignalBlocker(self.camera_failure):
            self.camera_failure.setChecked(two_cameras and self.service.simulate_camera_failure)
        self.camera_failure.setEnabled(two_cameras)
        if offline:
            for control in self.actions: control.setEnabled(False)
        if self.booting: self.tabs.setCurrentIndex(self.diagnostics_index)
        self.log_history_button.setEnabled(bool(self.db) and bool(self.permissions&{'diagnostics.view','service.mode'}) and not self.busy and not self.booting)
        self.terminal.setVisible(not service_mode and (self.booting or bootstrap or 'diagnostics.view' in self.permissions))
        self.service_terminal.setVisible(service_mode)
        self.service_banner.setVisible(service_mode or self.service_console_active)
        self.screen.set_compact(self.service_console_active)
        self.controller_hint.setText('ENTER — pokaż pierwszy błąd · 4 / 6 — poprzedni/następny · 2 — wyłącz moduł · 8 — napraw · 0 — wyjście' if self.service_console_active else 'Podaj PIN serwisowy' if self.service_pin_prompt else 'Kliknij manipulator, aby sprawdzić diagnostykę.' if service_mode else 'Symulowany kontroler ścienny')
        self.controller_hint.setVisible(not self.service_console_active)
        self.connection_label.setVisible(not self.security_mode)
        self.battery_label.setVisible(not self.security_mode)
        self.mode_label.setVisible(not self.security_mode)
        self.security_view.writable=bool(self.db and getattr(self.db,'online',False) and not self.busy and 'security.alerts' in self.permissions)
        self.security_view.update_confirmation()
        self.update_role_preview()
        self.start_camera_button.setEnabled(bool(self.db) and allowed)
        if pending and not self.busy:
            C.QTimer.singleShot(0,self.focus_pending_pin)

    def on_controller_tab_changed(self,index):
        if index!=0 and hasattr(self,'space_timer'):
            self.space_timer.stop();self._space_pressed=False;self._space_long=False
            if self.service_pin_prompt or self.service_console_active:self.exit_service_console()
        if index==getattr(self,'availability_index',-1):
            C.QTimer.singleShot(0,self.availability_view.refresh)

    def keypad_press(self,key):
        """Handle the shared on-screen keypad for PIN and service navigation."""
        if self.service_console_active:
            if key=='OK':
                self.enter_service_diagnostics()
            elif key in ('2','4','6','8','0'):
                self.navigate_service({'2':-2,'4':-1,'6':1,'8':2,'0':0}[key])
            return
        if key=='OK':
            self.submit_pin()
        elif key=='⌫':
            self.pin_input.backspace()
        else:
            self.pin_input.insert(key)

    def eventFilter(self,obj,event):
        if not hasattr(self,'space_timer') or self.tabs.currentIndex()!=0 or W.QApplication.activeModalWidget() or not isinstance(obj,W.QWidget) or not (obj is self or self.isAncestorOf(obj)):
            return super().eventFilter(obj,event)
        kind=event.type()
        if kind not in (C.QEvent.KeyPress,C.QEvent.KeyRelease):return super().eventFilter(obj,event)
        key=event.key()
        if self.service_console_active and key in (C.Qt.Key_2,C.Qt.Key_4,C.Qt.Key_6,C.Qt.Key_8,C.Qt.Key_0,C.Qt.Key_Return,C.Qt.Key_Enter):
            if kind==C.QEvent.KeyPress and not event.isAutoRepeat():
                if key in (C.Qt.Key_Return,C.Qt.Key_Enter): self.enter_service_diagnostics()
                else: self.navigate_service({C.Qt.Key_2:-2,C.Qt.Key_4:-1,C.Qt.Key_6:1,C.Qt.Key_8:2,C.Qt.Key_0:0}[key])
            return True
        if key!=C.Qt.Key_Space:return super().eventFilter(obj,event)
        if event.isAutoRepeat():return True
        if kind==C.QEvent.KeyPress:
            self._space_pressed=True;self._space_long=False;self.space_timer.start()
        else:
            was_pressed=self._space_pressed;long=self._space_long
            self.space_timer.stop();self._space_pressed=False;self._space_long=False
            if was_pressed and not long and not self.service_pin_prompt and not self.service_console_active:self.scan()
        return True

    def save_service_options(self):
        if not self.db or 'settings.manage' not in self.permissions or self.busy:return
        cfg=dict(self.config,service_console_enabled=self.service_enabled.isChecked(),doorbell_visible=self.bell_visible.isChecked(),extended_security_alerts=self.extended_alerts.isChecked())
        pin=self.service_pin_field.text();self.service_pin_field.clear()
        if cfg['service_console_enabled'] and not (pin or cfg.get('service_pin_verifier')):
            warning(self,'Serwis','Najpierw ustaw PIN serwisowy.');return
        db=self.db
        def work():
            if pin:cfg['service_pin_verifier']=pin_verifier(pin)
            self.persist_config(cfg)
            db.set_flags(cfg)
            db.record_event('service_options_changed',{k:cfg[k] for k in ('service_console_enabled','doorbell_visible','extended_security_alerts')})
            return cfg
        def done(value):
            self.config=value
            if self.service:self.service.config=value
            self.log('Zapisano ustawienia lokalnego trybu serwisowego i ochrony.','success')
        self.run(work,done)

    def service_health(self):
        errors=[]
        online=bool(self.db and self.db.online)
        if not online:errors.append('SQL offline' if not self.demo_active else 'DEMO — symulacja offline')
        if self.db:
            for state in ('sd_unavailable','sd_full','sd_write_failed','controller_simulated_offline'):
                if self.db.states.get(state):errors.append(label(state))
        if not self.service:errors.append('Usługa rozpoznawania nieuruchomiona')
        else:
            if self.service.engine is None or self.service.antispoof is None:errors.append('Modele rozpoznawania niezaładowane')
            snapshots=self.service.snapshots(self.settings,copy_frame=False)
            expected=1 if self.config.get('single_camera_test') else 2
            for i in range(expected):
                item=snapshots[i] if i<len(snapshots) else None
                if item is None:errors.append(f'Kamera {i+1}: nie skonfigurowano')
                elif item.get('state')!='online' or item.get('frame') is None or item.get('image_issue') or item.get('mode_warning'):
                    errors.append(item['device']['name']+': '+str(item.get('mode_warning') or label(item.get('image_issue') or ('camera_unavailable' if item.get('frame') is None else item['state']))))
        if self.power_monitor.previous is False:errors.append('Zasilanie awaryjne — bateria')
        return ('OFFLINE','#f87171',errors) if not online else ('ONLINE — USTERKI','#facc15',errors) if errors else ('ONLINE — SPRAWNY','#4ade80',errors)

    def long_space(self):
        self._space_long=True
        if not self._space_pressed or self.booting or not self.isActiveWindow() or W.QApplication.activeModalWidget() or self.service_console_active or self.service_pin_prompt:return
        if not self.config.get('service_console_enabled') or not self.config.get('service_pin_verifier'):
            self.service_audit('service_console_disabled',('security',));return
        if self.busy or (self.service and self.service.pending):return
        status,color,_=self.service_health()
        self.reset_timer.stop();self.service_pin_prompt=True
        self.service_audit('service_pin_auth_started')
        self.display(status+'\nPIN serwisowy',color);self.pin_input.clear();self.pin_panel.show();self.apply_permissions();self.pin_input.setFocus()

    def service_audit(self,kind,recipients=()):
        db=self.db
        # Without a configured backend, there is no SQL/SD destination; keep a clear local diagnostic.
        if not db:
            self.log(label(kind)+' — brak magazynu zdarzeń; powiadomienie niezapisane','error');return
        details={'controller_name':self.config.get('controller_name'),'zone_id':db._controller_zone(db.cache),'simulation':bool(recipients)}
        def work():
            db.record_event(kind,details,recipients,already_logged=True)
        def done(_):
            self.log(label(kind)+(' — rozszerzony alert (symulacja)' if recipients and self.config.get('extended_security_alerts') else ' — powiadomienie ochrony (symulacja)' if recipients else ''),'error' if recipients else 'info',service_event=kind)
        self.run(work,done,exclusive=False)

    def submit_service_pin(self):
        if not self.service_pin_prompt or self.busy:return
        pin=self.pin_input.text();self.pin_input.clear()
        if self._service_guard is None:
            self._service_guard=PinGuard(MemoryGuardStore()) if self.demo_active else service_guard(self.config['controller_id'])
        guard=self._service_guard;encoded=self.config.get('service_pin_verifier');db=self.db
        def work():
            result=verify_service_pin(encoded,pin,guard)
            kind={'accepted':'service_console_started','invalid':'service_pin_invalid','locked':'service_pin_limit','already_locked':'service_pin_locked'}[result]
            if db:db.record_event(kind,{'controller_name':self.config.get('controller_name'),'zone_id':db._controller_zone(db.cache)},('security',) if result=='locked' else (),already_logged=True)
            elif result=='accepted':raise OSError('Brak magazynu zdarzeń trybu serwisowego.')
            return result,kind
        def done(value):
            result,kind=value
            if not self.service_pin_prompt:return
            self.log(label(kind),'info' if result=='accepted' else 'error',service_event=kind)
            if result!='accepted':
                self.display('PIN serwisowy zablokowany' if result in ('locked','already_locked') else 'Niepoprawny PIN serwisowy','#f87171')
                return
            self.service_pin_prompt=False
            self.service_console_active=True
            self.service_instruction=True
            self.service_error_index=0
            self.pin_input.clear()
            self.pin_input.setReadOnly(True)
            self.pin_panel.show()
            self.service_navigation.hide()
            self.display('TRYB SERWISOWY\n4 — poprzedni błąd\n6 — następny błąd\n2 — wyłącz moduł\n8 — próba naprawy\nENTER — pokaż pierwszy błąd\n0 — wyjście','#facc15')
            self.apply_permissions()
        self.run(work,done)

    def navigate_service(self,step):
        if not self.service_console_active:return
        if step==0:self.exit_service_console();return
        if step==-2:
            self.disable_service_module()
            return
        if step==2:
            self.repair_service(True)
            return
        status,color,errors=self.service_health();self.service_errors=errors
        if errors:
            self.service_error_index=(self.service_error_index+(step or 0))%len(errors)
            self.display(f'{self.service_error_index+1}/{len(errors)} · '+errors[self.service_error_index],color)
        else:self.display(status,color)
        self.apply_permissions()

    def enter_service_diagnostics(self):
        if not self.service_console_active or not self.service_instruction:return
        self.service_instruction=False
        self.pin_input.clear()
        status,color,errors=self.service_health()
        self.service_errors=errors
        self.service_error_index=0
        if errors:
            self.display(f'1/{len(errors)} · '+errors[0],color)
        else:
            self.display(status,color)
        self.apply_permissions()

    def repair_service(self,next_action):
        """Run a safe, contextual repair without starting a face access attempt."""
        status,color,errors=self.service_health()
        current=errors[self.service_error_index] if errors and self.service_error_index<len(errors) else ''
        try:
            if 'kamera' in current.lower() and self.service:
                self.service.stop_cameras()
                self.service.start_cameras(getattr(self,'devices',[]))
                message='Ponownie uruchomiono kamery.'
            elif ('model' in current.lower() or 'rozpoznawania' in current.lower()) and self.service:
                self.service.load_models()
                message='Ponownie wczytano modele.'
            elif self.db:
                self.db.health()
                message='Ponownie sprawdzono SQL i kartę SD.'
            else:
                message='Brak dostępnego magazynu do naprawy.'
            self.service_audit('service_repair_succeeded')
            self.display(message,'#4ade80')
        except Exception as exc:
            self.service_audit('service_repair_failed')
            self.display('Naprawa nieudana\n'+str(exc),'#f87171')
        self.apply_permissions()

    def disable_service_module(self):
        """Disable only a failing optional module when it is safe to do so."""
        status,color,errors=self.service_health()
        current=errors[self.service_error_index] if errors and self.service_error_index<len(errors) else ''
        try:
            if 'kamera' in current.lower() and self.service:
                self.service.stop_cameras()
                message='Wyłączono moduł kamer zgłaszający błąd.'
            else:
                message='Tego modułu nie można bezpiecznie wyłączyć w trakcie pracy.'
            self.service_audit('service_module_disabled')
            self.display(message,'#facc15')
        except Exception as exc:
            self.service_audit('service_module_disable_failed')
            self.display('Nie udało się wyłączyć modułu\n'+str(exc),'#f87171')
        self.apply_permissions()

    def exit_service_console(self):
        active=self.service_console_active
        cancelled=self.service_pin_prompt and not active
        self.service_console_active=False;self.service_instruction=False;self.service_pin_prompt=False;self.pin_input.clear();self.pin_input.setReadOnly(False);self.pin_panel.hide();self.service_navigation.hide()
        if active:self.service_audit('service_console_exited')
        elif cancelled:self.service_audit('service_pin_cancelled')
        self.reset_controller();self.apply_permissions()

    def focus_pending_pin(self):
        if (not self.busy and self.service and self.service.pending and
                self.tabs.currentIndex()==0 and self.pin_panel.isVisible() and
                self.pin_input.isEnabled() and W.QApplication.activeModalWidget() is None):
            self.pin_input.setFocus(C.Qt.OtherFocusReason)

    def choose_doorbell_sound(self):
        from .sounds import sound_directory,sound_reference
        path,_=W.QFileDialog.getOpenFileName(self,'Dźwięk dzwonka — folder sounds',str(sound_directory()),'Dźwięk WAV (*.wav)')
        if path:
            try:self.doorbell_path.setText(sound_reference(path))
            except ValueError as exc:warning(self,'Dźwięk dzwonka',str(exc))

    def save_doorbell_sound(self):
        from .sounds import validate_sound,sound_reference,sound_path
        try:
            value=self.doorbell_path.text().strip()
            reference=sound_reference(value) if value else DEFAULT_DOORBELL_SOUND
            if reference and sound_path(reference).exists():validate_sound(reference)
            config=dict(self.config,doorbell_sound_path=reference)
            self.persist_config(config)
            self.config=config
            self.doorbell_path.setText(reference)
            message='Zapisano dźwięk dzwonka manipulatora.'
            if reference and not sound_path(reference).exists():
                message+=' Plik należy jeszcze umieścić w folderze sounds obok aplikacji.'
            self.log(message,'success')
        except Exception as exc:
            warning(self,'Dźwięk dzwonka',str(exc))

    def test_doorbell_sound(self):
        from .sounds import play_sound
        try:
            play_sound(self.doorbell_path.text().strip())
        except Exception as exc:
            warning(self,'Dźwięk dzwonka',str(exc))

    def start_reception_lan(self):
        if self.demo_active:
            # DEMO is intentionally local/RAM-only, but the station selector
            # still has to change the demonstrator view.
            self.sync_device_mode(self.device_mode.currentIndex(),source='top')
            return
        if 'settings.manage' not in self.permissions and self.db is not None:
            return
        selected_mode=self.device_mode.currentData()
        mode=selected_mode if selected_mode in ('controller','reception') else 'off'
        token=self.lan_token.text().strip()
        host=self.lan_host.text().strip()
        if mode!='off' and len(token)<8:
            warning(self,'Interkom LAN','Podaj ten sam kod parowania na obu komputerach (minimum 8 znaków). IP może pozostać puste.')
            return
        try:
            cfg=dict(self.config,device_role=selected_mode,intercom_mode=mode,intercom_host=host,
                     intercom_port=self.lan_port.value(),intercom_token=token,
                     intercom_echo_guard=self.echo_guard.isChecked())
            self.persist_config(cfg)
            self.config=cfg
            self.intercom_peer_due=0.0
            self.poll_reception_peer()
            self.apply_permissions()
        except Exception as exc:
            warning(self,'Interkom LAN',str(exc))

    def stop_reception_lan(self):
        self.reception_lan.stop()
        self.intercom_target=None
        self.lan_status.setText('Rozłączono')
        self.config=dict(self.config,device_role='off',intercom_mode='off')
        with C.QSignalBlocker(self.device_mode):
            self.device_mode.setCurrentIndex(self.device_mode.findData('off'))
        with C.QSignalBlocker(self.lan_mode):
            self.lan_mode.setCurrentIndex(self.lan_mode.findData('off'))
        self.persist_config(self.config)
        self.apply_permissions()
        self.update_reception()

    def update_reception(self):
        self.reception_lan.pump()
        message = self.reception_lan.controller_status()
        if self.controller_call_status.text()!=message:
            self.controller_call_status.setText(message)
        self.controller_call_status.setVisible(bool(message))
        for peer in self.reception_peers.values():
            peer.pump()
        links=[self.reception_lan,*self.reception_peers.values()]
        incoming=[link for link in links if link.mode=='reception' and link.state()['call']]
        visible=self.reception_panel_mode
        if not visible:
            incoming=[]
            self.reception_talking=False
            self.reception_auto_answer=None
        self.reception_call_order=[link for link in self.reception_call_order if link in incoming]
        self.reception_call_order.extend(link for link in incoming if link not in self.reception_call_order)
        if self.active_reception_link not in incoming:
            self.active_reception_link=next(iter(self.reception_call_order),None)
            self.reception_auto_answer=self.active_reception_link if self.reception_talking else None
            self.reception_view.preview.render(())
        active=self.active_reception_link or self.reception_lan
        self.reception_view.set_reception_mode(active.mode=='reception' or bool(self.reception_peers))
        state=active.state()
        self.tabs.setTabVisible(self.reception_index,visible)
        self.tabs.setTabEnabled(self.reception_index,visible)
        call=state['call'] if visible else None
        self.tabs.setTabText(self.reception_index,'Recepcja • Dzwonek' if call else 'Recepcja')
        pending=bool(self.service and (self.service.pending or self.service.active_attempt))
        can_act=visible and not self.busy and not pending
        if (self.reception_auto_answer is active and call and not call.get('intercom')
                and can_act and not active.awaiting and active.action('intercom')):
            self.reception_auto_answer=None
            call=active.state()['call']
        self.reception_talking=bool(self.active_reception_link and call and call.get('intercom'))
        waiting=next((link for link in self.reception_call_order if link is not active),None)
        if waiting is not self.waiting_reception_link:
            self.reception_view.waiting_preview.render(())
        self.waiting_reception_link=waiting
        self.reception_view.set_waiting_call(waiting.state()['call'] if waiting else None,
                                             can_act and waiting is not None and not waiting.awaiting)
        audio_ready = bool(call and active.audio_ready(call['id']))
        self.reception_view.set_call(call,visible and not self.busy and not pending and not active.awaiting,
                                     audio_ready=audio_ready)
        if visible and not call and not self.demo_active and self.config.get('device_role')=='reception':
            status=self.lan_status.text()
            if status:
                self.reception_view.status.setText(self.reception_view.status.text()+'\n'+status)
        if call and self.tabs.currentIndex()==self.reception_index and self.service and active.mode!='reception':
            snapshots=self.service.snapshots(self.settings,copy_frame=False)
            usable=next((s for s in snapshots if s['frame'] is not None),None)
            self.reception_view.preview.render([usable] if usable else [])
        elif not visible:
            self.reception_view.preview.render(())

    def poll_reception_peer(self):
        if self.demo_active:
            return
        mode=self.config.get('device_role')
        if mode!='reception' or self.lan_host.text().strip():
            self.sync_reception_peers((), '')
        if mode not in ('controller','reception'):
            if self.intercom_target is not None:
                self.reception_lan.stop()
                self.intercom_target=None
            return
        token=self.lan_token.text().strip()
        host=self.lan_host.text().strip()
        port=self.lan_port.value()
        if len(token)<8:
            self.lan_status.setText('Ustaw wspólny kod parowania (minimum 8 znaków).')
            return
        def start(address,peer_port):
            target=(mode,address,peer_port,token)
            if self.intercom_target!=target:
                self.reception_lan.start(*target)
                self.intercom_target=target
                self.lan_status.setText('Oczekiwanie na połączenie z drugim stanowiskiem…')
        if mode=='controller' or host:
            start(host if mode=='reception' else '',port)
        db=self.db
        if (self.intercom_peer_busy or not isinstance(db,ResilientDatabase)
                or not db.online or time.monotonic()<self.intercom_peer_due):
            return
        self.intercom_peer_busy=True
        self.intercom_peer_due=time.monotonic()+5
        endpoint=self.intercom_endpoint_id
        pairing=hashlib.sha256(token.encode()).hexdigest()
        def work():
            try:
                from .config import local_ipv4
                address=local_ipv4()
                if not address:
                    return None,'Brak lokalnego adresu IP do zgłoszenia w SQL.'
                return db.reception_peer(endpoint,mode,address,port,pairing),None
            except Exception as exc:
                return None,error_text(exc)
        def done(result):
            self.intercom_peer_busy=False
            if (db is not self.db or mode!=self.config.get('device_role')
                    or token!=self.lan_token.text().strip()):
                return
            peer,error=result
            if error:
                self.lan_status.setText('Interkom — wykrywanie przez SQL: '+error)
            elif mode=='reception' and not self.lan_host.text().strip():
                if self.intercom_target is not None:
                    self.reception_lan.stop()
                    self.intercom_target=None
                self.sync_reception_peers(peer or (),token)
                if not peer:
                    self.lan_status.setText('Oczekiwanie na manipulator recepcji zgłoszony w SQL…')
        self.run(work,done,exclusive=False)

    def sync_reception_peers(self, endpoints, token):
        desired={(host,port,token) for host,port in endpoints}
        for key in self.reception_peers.keys()-desired:
            peer=self.reception_peers.pop(key)
            peer.stop()
            peer.deleteLater()
        for key in desired-self.reception_peers.keys():
            peer=ReceptionLAN(self)
            self.reception_peers[key]=peer
            peer.start('reception',*key)

    def reception_waiting_action(self,action):
        waiting=self.waiting_reception_link
        if (waiting and action in ('open','security') and not self.busy and self.reception_panel_mode
                and not (self.service and (self.service.pending or self.service.active_attempt))):
            waiting.action(action)

    def reception_action(self,action):
        if self.administrator_mode:return
        active=self.active_reception_link or self.reception_lan
        if action=='intercom' and not (active.link and active.link.connected):
            warning(self,'Interkom','Najpierw połącz dwa komputery w konfiguracji interkomu LAN.')
            return
        if active.mode=='reception':
            if 'reception.control' in self.permissions:
                active.action(action)
            return
        if self.busy or not isinstance(self.db,ResilientDatabase):
            return
        state=self.db.reception_state()
        if not state['call'] or 'reception.control' not in self.permissions:
            return
        db,op,call_id=self.db,self.operator,state['call']['id']
        def done(result):
            if result=='security':
                self.log('Wezwano ochronę — '+('wysłano rozszerzony alert (symulacja).' if self.config.get('extended_security_alerts') else 'powiadomienie symulowane.'),'info')
            if result in ('end','security'):
                self.reception_lan.show_controller_notice('Rozmowa zakończona')
            if result=='open':
                self.display('Drzwi otwarte\nprzez recepcję (symulacja)','#4ade80')
                self.reset_timer.start(int(self.settings['message_display_seconds']*1000))
            self.update_reception()
        self.run(lambda:db.reception_action(op,call_id,action),done)

    def ring_doorbell(self):
        if self.doorbell_button.isHidden() or self.service_console_active or self.service_pin_prompt:return
        path=self.config.get('doorbell_sound_path','')
        session=self.reception_lan.peer_bell_session
        epoch=self.reception_lan.epoch
        if isinstance(self.db,ResilientDatabase) and self.reception_lan.mode!='reception':
            db=self.db
            def done(rang):
                if rang and self.reception_lan.epoch==epoch:
                    self.reception_lan.controller_notice = ('', 0)
                self.update_reception()
                if rang and path and self.reception_lan.epoch==epoch:
                    try:self.reception_lan.forward_bell(path,session)
                    except Exception as exc:self.log(str(exc),'error')
            self.run(db.ring_reception,done,exclusive=False)
        if not path:
            self.log('Dzwonek: nie wybrano pliku dźwiękowego w konfiguracji.','info')
            return
        from .sounds import play_sound
        try:
            play_sound(path)
        except Exception as exc:
            self.log('Nie udało się odtworzyć dzwonka: '+str(exc),'error')

    def config_values(self):
        return dict(self.config,server=self.server.text().strip(),database=self.database.text().strip(),
                    username=self.username.text().strip(),integrated=self.integrated.isChecked(),
                    trust_certificate=self.trust.isChecked())

    def connect_db(self,initialize=False):
        if self.demo_active:return  # Never migrate RAM data into a real database.
        if self.busy or self.health_busy or self.camera_log_busy or self.power_log_busy:
            self.log('Połączenie SQL: poczekaj na zakończenie trwającej operacji.','info')
            return
        cfg=self.config_values()
        password=self.password.text()
        op=self.operator
        create=self.create_db.isChecked()
        remember_in_vault=self.remember.isChecked()
        self.log('SQL: żądanie inicjalizacji bazy.' if initialize else 'SQL: żądanie połączenia.','technical')
        def report(message):
            # Write synchronously before native calls; UI delivery is queued.
            self.logger.info('TECHNICAL %s',message)
            self.bus.sql_stage.emit(message)
        def work():
            if not cfg.get('server') or not cfg.get('database'):
                raise ValueError('Podaj serwer SQL i nazwę bazy danych.')
            if initialize:
                initialize_database(cfg,password,op,create,report)
            report('SQL: przygotowanie połączenia i lokalnej karty SD.')
            sql=Database(cfg,password)
            db=ResilientDatabase(sql,cfg,self.bus.health_event.emit)
            report('SQL: odczyt danych i sprawdzenie magazynu lokalnego.')
            db.health()
            if not db.online:
                raise RuntimeError(db.last_health_error or 'SQL: połączenie nie zostało ustanowione. Sprawdź sql-connection.log.')
            db.settings()
            return db
        def done(database):
            if self.service:
                self.service.stop_cameras()
            self.db=database
            self.move_diagnostics_last()
            self.config=cfg
            self.service=AccessService(database,cfg)
            self.configure_security_capture()
            self.restore_cameras_pending=bool(cfg.get('cameras'))
            self.mode_label.clear()
            self.persist_config(cfg)
            if not cfg['integrated']:
                try:
                    store_password(cfg,password)
                except Exception:
                    self.log('Nie udało się zapisać hasła SQL w AppData.','error')
                if remember_in_vault:
                    try:
                        store_password_in_vault(cfg,password)
                    except Exception:
                        self.log('Nie udało się zapisać hasła SQL w Menedżerze poświadczeń.','error')
            self.connection_label.setText(f"Połączono: {cfg['database']}")
            self.log('SQL online.' if database.online else 'SQL offline — lokalna kopia na SD.','success' if database.online else 'info')
            self.refresh()
        self.run(work,done)

    def initialize_db(self):
        self.connect_db(True)

    def refresh(self, *, role_changed=False):
        if not self.db or self.busy:
            return
        db=self.db
        selected=self.operator
        selection=self.accounts.currentData()
        def work():
            operators=db.operators()
            saved_mode=self.config.get('device_role')
            reception=next((o['id'] for o in operators if o['role_name']=='Reception'),None)
            fallback=reception if saved_mode in ('controller','reception') and reception is not None else (operators[0]['id'] if operators else None)
            op=selected if any(o['id']==selected for o in operators) else fallback
            perms=db.permissions(op) if op else set()
            _,settings=db.settings()
            roles=db.roles() if perms & {'roles.manage','operators.manage'} else []
            role_codes={r['id']:db.role_codes(r['id']) for r in roles}
            return dict(zones=db.zones(),role_codes=role_codes,operators=operators,op=op,permissions=perms,settings=settings,
                        people=db.people(op) if 'users.view' in perms else [],
                        history=db.history(op) if 'history.view' in perms else [],
                        events=db.events(op,since=self.session_started_at,live=True) if perms&{'diagnostics.view','service.mode'} else [],
                        security_alerts=db.security_alerts(op) if 'security.alerts' in perms else [],
                        roles=roles)
        def done(data):
            self.permissions=data['permissions']
            self.settings={**DEFAULT_SETTINGS,**data['settings']}
            self.people=data['people']
            self.zones={z['id']:z['name'] for z in data['zones']}
            self.security_view.set_zones(self.zones)
            self.role_list=data['roles']
            self.role_codes=data['role_codes']
            self.operator_list=data['operators']
            self.accounts.blockSignals(True)
            self.accounts.clear()
            for op in self.operator_list:
                self.accounts.addItem(f"{op['display_name']} — {label(op['role_name'])}",op['id'])
                if op['role_name']=='Reception':
                    self.accounts.addItem(f"{op['display_name']} — Recepcja · manipulator",(op['id'],'controller'))
            if selection is None and self.config.get('device_role')=='controller':
                selection_to_restore=(data['op'],'controller')
            else:
                selection_to_restore=selection
            selected_index=next((i for i in range(self.accounts.count())
                                 if self.accounts.itemData(i)==selection_to_restore),-1)
            self.accounts.setCurrentIndex(selected_index if selected_index>=0 else self.accounts.findData(data['op']))
            self.accounts.blockSignals(False)
            for key,field in self.setting_fields.items():
                field.setValue(self.settings.get(key,DEFAULT_SETTINGS[key]))
            self.fill_table(self.operators_table,[dict(id=o['id'],login=o['login'],display_name=o['display_name'],role_name=label(o['role_name'])) for o in self.operator_list] if self.permissions & {'roles.manage','operators.manage'} else [])
            self.fill_table(self.roles_table,[dict(id=r['id'],name=label(r['name']) if r['is_builtin'] else r['name'],role_type='Wbudowana (tylko odczyt)' if r['is_builtin'] else 'Niestandardowa',permissions=', '.join(PERMISSION_LABELS[c] for c in self.role_codes[r['id']])) for r in self.role_list])
            self.fill_table(self.people_table,self.people)
            self.fill_table(self.history_table,[] if self.security_mode else data['history'])
            self.security_view.set_records(data['history'] if 'security.alerts' in self.permissions else [],data['security_alerts'])
            for event in reversed(data['events']):
                identity=(self.service_mode,event['id'],event.get('recipient_type'))
                if identity in self.seen_events:
                    continue
                self.seen_events.add(identity)
                notified=f"; powiadomiono: {label(event['recipient_type'])} ({label(event['notification_status'])})" if event.get('recipient_type') else ''
                person='' if self.service_mode else f" · osoba={event.get('subject_user_id')}"
                text=f"{label(event['event_type'])}{person} · {details_text(event['details_json'])}{notified}"
                kind='success' if event['event_type']=='access_granted' else ('success' if event['event_type']=='antispoof_checked' and 'Zaakceptowana' in details_text(event['details_json']) else ('success' if event['event_type']=='presentation_checked' and 'Problem z kadrem: nie' in details_text(event['details_json']) else ('error' if event['severity'] in ('warning','error') or event['event_type']=='access_denied' else 'technical')))
                self.log(text,kind,service_event=event['event_type'] if self.service_mode else None)
            if role_changed:
                self.reception_lan.last_subscribe=0
                self.apply_permissions()
                if self.security_mode or self.service_mode:
                    self.tabs.setCurrentIndex(self.security_index if self.security_mode else 0)
                    self.reset_controller()
            if self.restore_cameras_pending:
                self.restore_cameras_pending=False
                C.QTimer.singleShot(0,self.restore_saved_cameras)
        self.run(work,done)

    def switch_operator(self):
        selection=self.accounts.currentData()
        account=next((item for item in self.operator_list if item['id']==self.operator),None)
        mode=(selection[1] if isinstance(selection,tuple) else
              'reception' if account and account['role_name']=='Reception' else 'off')
        self.config['device_role']=mode
        self.intercom_peer_due=0.0
        if isinstance(self.db,ResilientDatabase) and not self.demo_active:
            self.config.update(intercom_mode=mode,intercom_host=self.lan_host.text().strip(),
                               intercom_port=self.lan_port.value(),intercom_token=self.lan_token.text().strip())
            try:
                self.persist_config(self.config)
            except OSError as exc:
                self.log('Nie zapisano trybu urządzenia: '+str(exc),'error')
        with C.QSignalBlocker(self.device_mode):
            self.device_mode.setCurrentIndex(self.device_mode.findData(mode))
        self.permissions=set()
        self.reception_lan.operator_changed()
        self.reception_lan.close_audio()
        self.fill_table(self.operators_table,[])
        self.fill_table(self.roles_table,[])
        self.fill_table(self.people_table,[])
        self.fill_table(self.history_table,[])
        self.security_view.set_records([],[])
        self.pin_input.clear()
        self.pin_panel.hide()
        self.reset_controller()
        self.apply_permissions()
        self.refresh(role_changed=True)

    def selected_person(self):
        row=self.people_table.currentRow()
        if row<0 or row>=len(self.people):
            W.QMessageBox.information(self,'Osoba','Najpierw zaznacz osobę.')
            return None
        return self.people[row]

    def mutated(self,message):
        self.log(message,'success')
        self.refresh()

    def add_person(self):
        self.open_enrollment()

    def open_enrollment(self,person=None):
        if not self.service or not self.service.cameras:
            W.QMessageBox.information(self,'Rejestracja twarzy','Najpierw uruchom kamerę w zakładce Konfiguracja.')
            return
        service=self.service
        def show_dialog(_=None):
            from .enrollment import EnrollmentDialog
            dialog=EnrollmentDialog(self,service,person=person)
            if dialog.exec()==W.QDialog.Accepted:
                self.mutated('Zapisano osobę, PIN i twarz.' if person is None else 'Zarejestrowano twarz.')
            else:
                self.log('Anulowano formularz rejestracji.','info')
            dialog.deleteLater()
        if service.engine is None:
            self.run(service.load_models,show_dialog)
        else:
            show_dialog()

    def edit_user_zones(self):
        person=self.selected_person()
        if not person:return
        selected={int(z) for z in (person.get('zone_ids') or '').split(',') if z}
        fields=[]
        for z in self.zones:
            field=W.QCheckBox(zone_title(z,self.zones));field.setChecked(z in selected)
            fields.append((str(z),'Dostęp do strefy',field))
        values=form_dialog(self,'Strefy użytkownika — '+person['first_name']+' '+person['last_name'],fields)
        if values is not None:
            db,op=self.db,self.operator;zones=[int(z) for z,checked in values.items() if checked]
            self.run(lambda:db.save_user_zones(op,person['id'],zones),lambda _:self.mutated('Zapisano strefy użytkownika.'))

    def create_zone(self):
        values=form_dialog(self,'Dodaj strefę niestandardową',[('name','Nazwa strefy',W.QLineEdit())])
        if values:
            db,op=self.db,self.operator
            self.run(lambda:db.create_zone(op,values['name']),lambda _:self.mutated('Utworzono strefę. Możesz przypisać do niej osoby i manipulatory.'))

    def assign_controller_zone(self):
        db,op=self.db,self.operator
        def show(records):
            if not records:
                self.log('Brak zarejestrowanych manipulatorów. Połącz manipulator z SQL.','info');return
            controller=choices([(r['name']+' · '+str(r['controller_id'])[:8],str(r['controller_id']).lower()) for r in records],self.config['controller_id'].lower())
            if controller.currentIndex()<0:controller.setCurrentIndex(0)
            zone=choices([('Nieprzypisany',None)]+[(zone_title(z,self.zones),z) for z in self.zones])
            def selected(_=None):
                current=next(r for r in records if str(r['controller_id']).lower()==controller.currentData())
                zone.setCurrentIndex(zone.findData(current['zone_id']))
            controller.currentIndexChanged.connect(selected);selected()
            values=form_dialog(self,'Strefa manipulatora',[('controller','Manipulator',controller),('zone','Strefa',zone)])
            if values:
                self.run(lambda:db.save_controller_zone(op,values['controller'],values['zone']),lambda _:self.mutated('Zapisano strefę manipulatora.'))
        self.run(lambda:db.controllers(op),show)

    def edit_person(self):
        person=self.selected_person()
        if person:
            self.person_dialog(person)

    def person_dialog(self,person):
        fields=[('first','Imię',W.QLineEdit(person['first_name'] if person else '')),
                ('last','Nazwisko',W.QLineEdit(person['last_name'] if person else '')),
                ('status','Status',choices([('Aktywna','active'),('Zablokowana','blocked')],person['status'] if person else 'active'))]
        values=form_dialog(self,'Edytuj osobę' if person else 'Dodaj osobę',fields)
        if values:
            db,op=self.db,self.operator
            self.run(lambda:db.save_person(op,values['first'],values['last'],values['status'],person['id'] if person else None,values.get('pin')),lambda _:self.mutated('Zapisano osobę.'))

    def delete_person(self):
        person=self.selected_person()
        if person and W.QMessageBox.question(self,'Usuń osobę','Usunąć PIN i wzorzec twarzy oraz zanonimizować osobę, zachowując historię wejść?')==W.QMessageBox.Yes:
            db,op=self.db,self.operator
            self.run(lambda:db.delete_person(op,person['id']),lambda _:self.mutated('Usunięto osobę; historia została zachowana.'))

    def pin_dialog(self,test=False):
        person=self.selected_person()
        if not person:
            return
        values=form_dialog(self,'Sprawdź PIN' if test else 'Zmień PIN',[('pin','PIN',secret())])
        if values:
            db,op=self.db,self.operator
            work=lambda:db.test_pin(op,person['id'],values['pin']) if test else db.change_pin(op,person['id'],values['pin'])
            def done(result):
                if test:
                    (W.QMessageBox.information if result else warning)(self,'Sprawdzenie PIN-u',
                        'PIN jest poprawny.' if result else 'PIN jest niepoprawny.')
                self.mutated('Sprawdzono PIN.' if test else 'Zmieniono PIN.')
            self.run(work,done)

    def change_pin(self):
        self.pin_dialog()

    def test_pin(self):
        self.pin_dialog(True)

    def enroll(self):
        person=self.selected_person()
        if person:
            self.open_enrollment(person)

    def add_role(self):
        self.role_dialog()

    def edit_role(self):
        row=self.roles_table.currentRow()
        if row<0 or row>=len(self.role_list):
            W.QMessageBox.information(self,'Rola','Zaznacz rolę na liście.')
            return
        role=self.role_list[row]
        if role['is_builtin']:
            W.QMessageBox.information(self,'Rola','Rola wbudowana jest tylko do odczytu. Dodaj rolę niestandardową, aby wybrać własne uprawnienia.')
            return
        self.role_dialog(role,self.role_codes[role['id']])

    def delete_role(self):
        row=self.roles_table.currentRow()
        if row<0 or row>=len(self.role_list):
            W.QMessageBox.information(self,'Rola','Zaznacz rolę na liście.')
            return
        role=self.role_list[row]
        if role['is_builtin']:
            W.QMessageBox.information(self,'Rola','Nie można usunąć roli wbudowanej.')
            return
        answer=W.QMessageBox.question(self,'Usuń rolę',f'Usunąć rolę „{role["name"]}”?')
        if answer==W.QMessageBox.Yes:
            db,op=self.db,self.operator
            self.run(lambda:db.delete_role(op,role['id']),lambda _:self.mutated('Usunięto rolę.'))

    def role_dialog(self,role=None,codes=()):
        fields=[('name','Nazwa roli',W.QLineEdit(role['name'] if role else ''))]
        for code,label in PERMISSIONS.items():
            checkbox=W.QCheckBox(PERMISSION_LABELS[code])
            checkbox.setChecked(code in codes)
            fields.append((code,'',checkbox))
        checks={key:field for key,_,field in fields if key!='name'}
        checks['users.zones'].toggled.connect(lambda checked:checks['users.view'].setChecked(True) if checked else None)
        values=form_dialog(self,'Rola niestandardowa',fields)
        if values:
            db,op=self.db,self.operator
            selected=[code for code in PERMISSIONS if values[code]]
            self.run(lambda:db.save_role(op,values['name'],selected,role['id'] if role else None),lambda _:self.mutated('Rola zapisana; można przypisać ją operatorowi.'))

    def add_operator(self):
        self.operator_dialog()

    def edit_operator(self):
        row=self.operators_table.currentRow()
        if row<0 or row>=len(self.operator_list):
            W.QMessageBox.information(self,'Operator','Zaznacz operatora na liście.')
            return
        self.operator_dialog(self.operator_list[row])

    def operator_dialog(self,operator=None):
        current=next((r['id'] for r in self.role_list if r['name']==(operator['role_name'] if operator else 'Viewer')),None)
        role=choices([(label(r['name']) if r.get('is_builtin') else r['name'],r['id']) for r in self.role_list],current)
        rights=W.QLabel()
        rights.setWordWrap(True)
        def preview():
            codes=getattr(self,'role_codes',{}).get(role.currentData(),[])
            rights.setText('\n'.join('• '+PERMISSION_LABELS[c] for c in codes) or 'Brak uprawnień')
        role.currentIndexChanged.connect(preview)
        preview()
        values=form_dialog(self,'Edytuj operatora' if operator else 'Dodaj operatora',[
            ('login','Login',W.QLineEdit(operator['login'] if operator else '')),
            ('display','Imię i nazwisko / nazwa',W.QLineEdit(operator['display_name'] if operator else '')),
            ('role','Rola (Administrator = pełny dostęp)',role),
            ('preview','Uprawnienia wybranej roli',rights)])
        if values:
            values.pop('preview')
            db,op=self.db,self.operator
            self.run(lambda:db.save_operator(op,**values,target=operator['id'] if operator else None),lambda _:self.mutated('Zapisano operatora.'))

    def restore_saved_cameras(self):
        if not self.service or self.busy or self.service.cameras:
            return
        if 'settings.manage' not in self.permissions:
            self.log('Automatyczny start kamer: wybrany operator nie ma uprawnień do konfiguracji.','info')
            return
        saved=self.config.get('cameras',[])
        expected=1 if self.config.get('single_camera_test',False) else 2
        if len(saved)!=expected:
            self.log('Automatyczny start kamer: wybierz i uruchom kamery w Konfiguracji, aby zapamiętać komplet urządzeń.','info')
            return
        def done(devices):
            available={d['identifier']:d for d in devices}
            missing=[d['name'] for d in saved if d['identifier'] not in available]
            if missing:
                self.log('Automatyczny start kamer: brakuje zapamiętanego urządzenia: '+', '.join(missing),'error')
                self.camera_state.setText('Nie znaleziono zapamiętanej kamery — sprawdź podłączenie.')
                return
            self.devices=devices
            for combo in (self.camera_a,self.camera_b):
                combo.clear()
                for device in devices:
                    combo.addItem(device['name'],device['identifier'])
            for combo,device in zip((self.camera_a,self.camera_b),saved):
                combo.setCurrentIndex(combo.findData(device['identifier']))
            self.single_camera.setChecked(expected==1)
            self.log('Automatyczne uruchamianie zapamiętanych kamer…','info')
            self.start_cameras()
        self.run(detect_devices,done)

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
            self.log(f'Wykryte kamery: {len(devices)}.','info')
        self.run(detect_devices,done)

    def camera_profile(self, identifier):
        return camera_profile(self.config, identifier)

    def update_camera_profile_labels(self, *_):
        for combo,field in self.camera_profile_labels:
            field.setText('Wybrany tryb: '+mode_text(self.camera_profile(combo.currentData()).get('mode'))
                          if combo.currentData() else '')

    def camera_options(self, combo):
        device=next((d for d in self.devices if d['identifier']==combo.currentData()),None)
        if device is None:
            W.QMessageBox.information(self,'Kamery','Najpierw wykryj i wybierz kamerę.')
            return
        profile=self.camera_profile(device['identifier'])
        def show(capabilities):
            dialog=W.QDialog(self)
            dialog.setWindowTitle('Możliwości kamery — '+device['name'])
            dialog.setMinimumWidth(550)
            form=W.QFormLayout(dialog)
            info=W.QLabel('Lista obejmuje granice zakresów sterownika i pośrednie FPS do sprawdzenia (np. 50). Po uruchomieniu sprawdź odczyt sterownika i zmierzone FPS; wybór nie gwarantuje uzyskania tej liczby klatek. Autofokus pomaga ustawić ostrość; nie potwierdza żywej twarzy.')
            info.setWordWrap(True);form.addRow(info)
            modes=ComboBox()
            modes.addItem('Domyślny: żądaj 640 × 480 / 30 FPS',None)
            for mode in capabilities['modes']:
                modes.addItem(mode_text(mode),mode)
            chosen=profile.get('mode')
            if chosen and modes.findData(chosen)<0:
                modes.addItem(mode_text(chosen)+' (zapamiętany; obecnie niepotwierdzony)',chosen)
            modes.setCurrentIndex(max(0,modes.findData(chosen)))
            form.addRow('Rozdzielczość / FPS / format',modes)
            focus=capabilities['autofocus']
            support=focus['supported']
            state='obsługiwany' if support is True else ('nieobsługiwany' if support is False else 'brak danych sterownika')
            current=focus.get('current')
            if current is not None:state+='; obecnie '+('włączony' if current else 'wyłączony')
            form.addRow('Autofokus',W.QLabel(state))
            autofocus=ComboBox()
            autofocus.addItem('Pozostaw ustawienie sterownika',None)
            if support is True:
                autofocus.addItem('Włącz',True)
                if focus.get('manual'):autofocus.addItem('Wyłącz (ostrość stała)',False)
            autofocus.setCurrentIndex(max(0,autofocus.findData(profile.get('autofocus'))))
            autofocus.setEnabled(support is True)
            form.addRow('Sterowanie autofokusem',autofocus)
            if capabilities['error'] or not capabilities['modes']:
                message=W.QLabel(capabilities['error'] or 'Sterownik nie zgłosił trybów. Możesz zachować dotychczasowe ustawienie.')
                message.setWordWrap(True);form.addRow(message)
            note=W.QLabel('Zapisz wybór, a następnie kliknij „Uruchom wybrane kamery”. Zmiana nie przerywa pracy drugiej kamery.')
            note.setWordWrap(True);form.addRow(note)
            buttons=W.QDialogButtonBox(W.QDialogButtonBox.Save|W.QDialogButtonBox.Cancel)
            buttons.button(W.QDialogButtonBox.Save).setText('Zapisz wybór')
            buttons.button(W.QDialogButtonBox.Cancel).setText('Anuluj')
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
            form.addRow(buttons)
            if dialog.exec()==W.QDialog.Accepted:
                selected=dict(mode=modes.currentData(),autofocus=autofocus.currentData() if support is True else profile.get('autofocus'))
                self.config.setdefault('camera_profiles',{})[device['identifier']]=selected
                # Boot uses registered devices; keep their preferences in sync.
                for saved in self.config.get('cameras',[]):
                    if saved['identifier']==device['identifier']:saved['capture']=dict(selected)
                self.persist_config(self.config)
                self.update_camera_profile_labels()
                self.log('Zapisano wybór trybu kamery '+device['name']+': '+mode_text(selected['mode'])+'. Zastosuj przyciskiem uruchamiania kamer.','info')
            dialog.deleteLater()
        self.run(lambda:probe_capabilities(device),show)

    def start_cameras(self):
        single=self.single_camera.isChecked()
        ids=[self.camera_a.currentData()] if single else [self.camera_a.currentData(),self.camera_b.currentData()]
        if None in ids or len(set(ids))!=len(ids):
            warning(self,'Kamery','Wybierz kamerę A.' if single else 'Wybierz dwie różne kamery.')
            return
        devices=[dict(next(d for d in self.devices if d['identifier']==identifier),
                      capture=dict(self.camera_profile(identifier))) for identifier in ids]
        db,op=self.db,self.operator
        def done(registered):
            self.config.update(self.config_values())
            self.config['cameras']=registered
            self.config['single_camera_test']=single
            self.persist_config(self.config)
            self.service.config=self.config
            self.service.start_cameras(registered)
            self.mode_label.setText('DEMO — DANE WYŁĄCZNIE W RAM' if self.demo_active else 'TRYB TESTOWY — JEDNA KAMERA' if single else '')
            self.log('Tryb testowy: uruchomiono jedną kamerę.' if single else 'Uruchomiono obie kamery.','info')
        self.run(lambda:db.register_cameras(op,devices),done)

    def load_models(self):
        if not self.service:
            W.QMessageBox.information(self,'Modele','Najpierw połącz się z zainicjalizowaną bazą.')
            return
        self.config.update(self.config_values())
        self.persist_config(self.config)
        self.service.config=self.config
        self.run(self.service.load_models,lambda identifier:self.log('Wczytano modele: '+identifier,'success'))

    def import_calibration(self):
        path,_=W.QFileDialog.getOpenFileName(self,'Wczytaj raport kalibracji','','Raport JSON (*.json)')
        if not path:
            return
        try:
            engine=self.service.engine if self.service else None
            if engine is None:
                model_file=model_directory()/'face_recognition_sface_2021dec.onnx'
                if not model_file.is_file():
                    raise ValueError('Brak pliku modelu SFace. Wczytaj modele przed importem raportu.')
                identifier=sface_model_identifier(model_file)
            else:
                identifier=engine.identifier
            raw,proposal=load_threshold_proposal(path,identifier)
            keys=('face_grant_threshold','face_pin_threshold','face_camera_check_threshold')
            labels=[f'{SETTING_LABELS[key]} ({self.setting_fields[key].value():.2f} pkt)' for key in keys]
            target,accepted=W.QInputDialog.getItem(
                self,'Próg z kalibracji',
                f'Propozycja z próby jednej osoby: {raw:.2f} SFace → {proposal:.2f} pkt decyzji.\n'
                'Wybierz próg do uzupełnienia w formularzu.',
                labels,0,False)
            if not accepted:
                return
            key=keys[labels.index(target)]
            values={name:field.value() for name,field in self.setting_fields.items()}
            values[key]=proposal
            validate_settings(values)
        except (OSError,ValueError) as exc:
            warning(self,'Import kalibracji',error_text(exc))
            return
        self.setting_fields[key].setValue(proposal)
        W.QMessageBox.information(self,'Import kalibracji',
            'Wartość wpisano do formularza. Aby ją zastosować, wybierz „Zapisz ustawienia”.')

    def save_settings(self):
        settings={key:field.value() for key,field in self.setting_fields.items()}
        db,op=self.db,self.operator
        self.run(lambda:db.save_settings(op,settings),lambda _:self.mutated('Zapisano nową wersję ustawień.'))

    def restore_default_settings(self):
        dialog=W.QMessageBox(self)
        dialog.setIcon(W.QMessageBox.Warning)
        style_warning(dialog)
        dialog.setWindowTitle('Przywrócenie ustawień domyślnych')
        dialog.setText('Czy przywrócić domyślne ustawienia działania?')
        dialog.setInformativeText(
            'Zostaną przywrócone domyślne progi rozpoznawania i ochrony przed zdjęciem lub ekranem, '
            'limity prób PIN, czasy oraz okres przechowywania historii.\n\n'
            'Użytkownicy, wzorce twarzy, PIN-y, operatorzy, role, strefy i zapisane logi nie zostaną usunięte. '
            'Konfiguracja połączenia z bazą oraz kamer pozostanie bez zmian.')
        restore=dialog.addButton('Przywróć domyślne',W.QMessageBox.AcceptRole)
        cancel=dialog.addButton('Anuluj',W.QMessageBox.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        if dialog.clickedButton() is not restore:
            return
        db,op=self.db,self.operator
        self.run(lambda:db.save_settings(op,dict(DEFAULT_SETTINGS)),
                 lambda _:self.mutated('Przywrócono i zapisano domyślne progi, czasy oraz pozostałe ustawienia działania.'))

    def apply_retention(self):
        years=self.settings['access_history_retention_years']
        if W.QMessageBox.question(self,'Retencja historii',f'Trwale usunąć zakończone próby i zdarzenia starsze niż {years} lat?')==W.QMessageBox.Yes:
            db,op=self.db,self.operator
            self.run(lambda:db.apply_retention(op),lambda count:self.mutated(f'Zastosowano retencję; usunięte zakończone próby: {count}.'))

    def display(self,message,color='#f8fafc'):
        self.screen.set_status(message,color)

    def reset_controller(self):
        if getattr(self,'service_pin_prompt',False) or getattr(self,'service_console_active',False):return
        if not self.busy and not (self.service and self.service.pending):
            if self.service_mode:
                self.display('Skan testowy','#facc15')
            else:
                self.display('Naciśnij, aby rozpocząć\nlub użyj spacji','#94a3b8')

    def scan(self):
        if self.service_console_active or self.service_pin_prompt:return
        if self.booting or not self.service or not self.db or W.QApplication.activeModalWidget():
            return
        if self.service_mode:
            if not self.busy:
                self.reset_timer.stop()
                self.display('Skan testowy…','#facc15')
                operator,settings=self.operator,dict(self.settings)
                self.run(lambda:self.service.service_scan(operator,settings),self.show_service_result)
            return
        if self.start_guard.press():
            db=self.db
            self.log('Wykryto wielokrotne uruchamianie logowania.','error')
            self.run(db.record_start_spam,
                     lambda _: self.log('Wykryto wielokrotne uruchamianie logowania — '+('wysłano rozszerzony alert ochrony (symulacja).' if self.config.get('extended_security_alerts') else 'powiadomiono ochronę (symulacja).'),'error'),
                     exclusive=False)
        if self.busy or self.service.pending:
            return
        self.reset_timer.stop()
        self.display('Skanowanie…','#60a5fa')
        self.run(lambda:self.db.scan_if_available(lambda:self.service.scan(self.bus.scan_event.emit)),self.show_result)
        self.cancel_button.setEnabled(True)

    def show_service_result(self, failures):
        if not failures:
            self.display('Test zakończony\npoprawnie','#4ade80')
            self.log(label('service_scan_passed'),'success',service_event='service_scan_passed')
        else:
            for failure in failures:
                camera=f"{failure['camera']} — " if failure.get('camera') else ''
                message=camera+label(failure['reason'])
                self.log(message,'error',service_event='service_scan_failed')
            first=failures[0]
            camera=f"{first['camera']}\n" if first.get('camera') else ''
            self.display(camera+label(first['reason']),'#facc15')
        self.reset_timer.start(int(self.settings['message_display_seconds']*1000))

    @C.Slot(object)
    def show_scan_event(self,event):
        kind,details,recipients=event
        if kind=='smile_challenge':
            self.display('Uśmiechnij się :)','#facc15')
            self.log('Dodatkowe sprawdzenie antyspoofingu: Uśmiechnij się :)','info')
            return
        message=label(kind)+': '+details['camera']
        if recipients:
            message+='; powiadomienia (symulacja): '+', '.join(label(r) for r in recipients)
        self.log(message,'error' if recipients else 'info',service_event=kind)

    def show_result(self,result):
        outcome,reason=result['outcome'],result['reason']
        self.pin_input.clear()
        self.pin_panel.setVisible(outcome=='pending')
        if outcome=='pending':
            self.display('Sprawdź kamerę\ni wprowadź PIN' if reason=='camera_check_pin' else 'Podaj PIN' if reason=='ambiguous_face_pin' else 'Wprowadź PIN','#60a5fa')
            # Focus is restored after permissions/refresh re-enable the PIN panel.
        elif outcome=='retry' and reason in ('face_too_close','face_blurred'):
            self.display('Odsuń się od kamery' if reason=='face_too_close' else 'Obraz nieostry\nSpróbuj ponownie','#facc15')
        elif reason=='controller_unavailable':
            self.display('Manipulator niedostępny\nwedług harmonogramu','#facc15')
        elif outcome=='granted':
            self.display('Przyznano dostęp','#4ade80')
        else:
            # Keep detailed refusal reasons in diagnostics, not on the wall controller.
            self.display('Anulowano próbę wejścia' if reason=='cancelled' else 'Odmowa dostępu','#f87171')
        self.log(f'Próba wejścia: {label(outcome)}; powód: {label(reason)}','success' if outcome=='granted' else ('error' if outcome in ('denied','error') else 'info'))
        if outcome!='pending':
            self.reset_timer.start(int(self.settings['message_display_seconds']*1000))
        self.refresh()

    def submit_pin(self):
        if self.service_pin_prompt:
            self.submit_service_pin();return
        if self.busy or not self.service or not self.service.pending:
            return
        pin=self.pin_input.text()
        self.pin_input.clear()
        self.run(lambda:self.service.submit_pin(pin),self.show_result)

    def cancel_attempt(self):
        if self.service_pin_prompt or self.service_console_active:
            self.exit_service_console();return
        if not self.service:
            return
        if self.busy:
            self.service.cancel.set()
        elif self.service.pending:
            self.run(self.service.cancel_pending,lambda _:self.show_result(dict(outcome='retry',reason='cancelled')))

    def poll_power(self):
        on_ac,percent=read_power_status()
        battery='—' if percent is None else f'{percent}%'
        source='sieć' if on_ac is True else 'bateria' if on_ac is False else 'nieznane'
        self.battery_label.setText(f'Bateria: {battery} · {source}')
        for kind,level,simulated in self.power_monitor.poll(
                on_ac,percent,self.settings['battery_monitor_threshold'],
                self.settings['battery_critical_threshold'],self.simulate_battery.isChecked()):
            self.power_events.append((kind,datetime.now(timezone.utc).isoformat(),level,simulated))
            detail=f' · {level}%' if level is not None else ''
            self.log(label(kind)+detail+(' (symulacja poziomu)' if simulated else ''),
                     'success' if kind=='primary_power_restored' else 'error' if kind=='battery_critical' else 'info')
        if not self.db or not self.power_events or self.power_log_busy or time.monotonic()<self.power_retry_at:
            return
        db=self.db
        event=self.power_events[0]
        self.power_log_busy=True
        def record():
            try:
                db.record_power_event(*event)
                return None
            except Exception as exc:
                return exc
        def recorded(error):
            self.power_log_busy=False
            if error is not None:
                self.power_retry_at=time.monotonic()+30
                self.log('Nie zapisano zdarzenia zasilania; ponowienie za 30 s.','error')
                return
            self.power_events.pop(0)
            self.power_retry_at=0.0
            self.log(label(event[0])+' — powiadomiono klienta i serwis (symulacja).',
                     'success' if event[0]=='primary_power_restored' else 'error' if event[0]=='battery_critical' else 'info',service_event=event[0])
        self.run(record,recorded,exclusive=False)

    def tick(self):
        self.finish_boot_if_ready()
        self.poll_backend()
        self.poll_reception_peer()
        self.poll_power()
        if not self.service:
            return
        snapshots=self.service.snapshots(self.settings)
        camera_lines=[]
        for snapshot in snapshots:
            line=f"{snapshot['device']['name']}: {label(snapshot['state'])}"
            if snapshot.get('actual_mode'):
                line+=' · odczyt sterownika: '+mode_text(snapshot['actual_mode'])
                line+=f" · zmierzone: {snapshot.get('measured_fps',0):.1f} FPS"
                focus=snapshot.get('actual_autofocus')
                if focus is not None:line+=' · AF: '+('włączony' if focus else 'wyłączony')
            if snapshot.get('mode_warning'):line+=' · '+snapshot['mode_warning']
            camera_lines.append(line)
        self.camera_state.setText('\n'.join(camera_lines) or 'Kamery nie są uruchomione')
        if not self.camera_log_busy and not self.busy:
            changes=self.service.camera_changes(self.settings)
            if changes:
                db=self.db
                self.camera_log_busy=True
                for _,kind,details,recipients in changes:
                    self.log(f"{label(kind)}: {details_text(details)}; powiadomienia (symulacja): {', '.join(label(r) for r in recipients) or 'brak'}",'error' if recipients else 'technical',service_event=kind)
                def record():
                    try:
                        for args in changes:
                            db.camera_event(*args,already_logged=True)
                    finally:
                        self.camera_log_busy=False
                self.run(record,exclusive=False)
        if self.service.pending and not self.busy and time.monotonic()>self.service.pending['expires']:
            self.run(lambda:self.service.cancel_pending('pin_timeout'),lambda _:self.show_result(dict(outcome='denied',reason='pin_timeout')))

    def closeEvent(self,event):
        if self.busy:
            if self.service:
                self.service.cancel.set()
            W.QMessageBox.information(self,'Proszę czekać','Trwa kończenie operacji. Zamknij okno ponownie po jej zakończeniu.')
            event.ignore()
            return
        if self.service and self.service.pending:
            self.run(lambda:self.service.cancel_pending('application_closed'),lambda _:self.close())
            event.ignore()
            return
        if self.service_console_active or self.service_pin_prompt:self.exit_service_console()
        W.QApplication.instance().removeEventFilter(self)
        self.sync_reception_peers((),'')
        self.reception_lan.stop()
        if self.service:
            self.service.stop_cameras()
        event.accept()


def main():
    app=W.QApplication(sys.argv)
    app.setApplicationName('Face Access Control')
    app.setStyle('Fusion')
    apply_checkbox_style(app)
    translator=C.QTranslator(app)
    translator.load('qtbase_pl',C.QLibraryInfo.path(C.QLibraryInfo.TranslationsPath))
    app.installTranslator(translator)
    C.QLocale.setDefault(C.QLocale('pl_PL'))
    APP_DIR.mkdir(parents=True,exist_ok=True)
    instance_lock=C.QLockFile(str(APP_DIR/'application.lock'))
    if not instance_lock.tryLock(100):
        W.QMessageBox.information(None,'Face Access Control','Aplikacja jest już uruchomiona.')
        return 1
    window=MainWindow(startup='--smoke-test' not in sys.argv)
    window.show()
    if '--smoke-test' in sys.argv:
        C.QTimer.singleShot(750,app.quit)
    return app.exec()
