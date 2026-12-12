"""Independent SQL-side controller monitor; keep running on the database host."""
import json
import sys
import threading
from datetime import datetime
from logging import getLogger, INFO, Formatter
from logging.handlers import RotatingFileHandler
from PySide6 import QtCore as C, QtWidgets as W
from accesscontrol.checkbox_style import apply_checkbox_style
from accesscontrol import __version__
from accesscontrol.config import APP_DIR, load_config, load_password, store_password
from accesscontrol.database import Database
from accesscontrol.polish import display_timestamp, TIMESTAMP_FORMAT


class MonitorBus(C.QObject):
    done=C.Signal(object,object)


class MonitorWindow(W.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Monitor manipulatorów — '+__version__)
        self.resize(900,620)
        APP_DIR.mkdir(parents=True,exist_ok=True)
        self.path=APP_DIR/'monitor_config.json'
        cfg=json.loads(self.path.read_text()) if self.path.exists() else load_config()
        layout=W.QVBoxLayout(self)
        layout.addWidget(W.QLabel('Uruchom przy bazie SQL i pozostaw włączony. Brak kontaktu >24 h → klient i serwis (symulacja).'))
        form=W.QFormLayout()
        self.server=W.QLineEdit(cfg.get('server',''))
        self.database=W.QLineEdit(cfg.get('database','FaceAccessControl'))
        self.username=W.QLineEdit(cfg.get('username',''))
        self.password=W.QLineEdit();self.password.setEchoMode(W.QLineEdit.Password)
        try: self.password.setText(load_password(cfg))
        except Exception: pass
        self.integrated=W.QCheckBox('Uwierzytelnianie Windows');self.integrated.setChecked(cfg.get('integrated',True))
        self.trust=W.QCheckBox('Ufaj certyfikatowi serwera — środowisko szkolne');self.trust.setChecked(cfg.get('trust_certificate',False))
        for name,field in [('Serwer',self.server),('Baza',self.database),('Login',self.username),('Hasło',self.password),('',self.integrated),('',self.trust)]:
            form.addRow(name,field)
        layout.addLayout(form)
        button=W.QPushButton('Zapisz i sprawdź teraz');button.clicked.connect(self.configure);layout.addWidget(button)
        self.table=W.QTableWidget();self.table.setEditTriggers(W.QTableWidget.NoEditTriggers);layout.addWidget(self.table)
        self.log=W.QTextEdit();self.log.setReadOnly(True);self.log.document().setMaximumBlockCount(2000);layout.addWidget(self.log)
        self.logger=getLogger('controller-monitor');self.logger.setLevel(INFO)
        if not self.logger.handlers:
            handler=RotatingFileHandler(APP_DIR/'controller-monitor.log',maxBytes=2000000,backupCount=3,encoding='utf-8')
            handler.setFormatter(Formatter('%(asctime)s %(message)s', datefmt=TIMESTAMP_FORMAT));self.logger.addHandler(handler)
        self.db=None;self.busy=False;self.last_error=None
        self.bus=MonitorBus();self.bus.done.connect(self.completed)
        self.timer=C.QTimer(self);self.timer.timeout.connect(self.check);self.timer.start(60000)
        if '--smoke-test' not in sys.argv and cfg.get('server') and cfg.get('database'):
            C.QTimer.singleShot(0,self.configure)

    def write(self, text):
        self.log.append(datetime.now().strftime('%H:%M:%S')+'  '+text)
        self.logger.info(text)

    def configure(self):
        if self.busy: return
        cfg=dict(server=self.server.text().strip(),database=self.database.text().strip(),username=self.username.text().strip(),
                 integrated=self.integrated.isChecked(),trust_certificate=self.trust.isChecked())
        self.path.write_text(json.dumps(cfg,indent=2),encoding='utf-8')
        if not cfg['integrated']:
            try: store_password(cfg,self.password.text())
            except Exception: self.write('Nie udało się zapamiętać hasła SQL w magazynie poświadczeń.')
        self.db=Database(cfg,self.password.text())
        self.check()

    def check(self):
        if self.db is None or self.busy: return
        self.busy=True
        db=self.db
        def work():
            try:
                db.ensure_edge_schema()
                self.bus.done.emit(db.check_controller_heartbeats(),None)
            except Exception as exc:
                self.bus.done.emit(None,type(exc).__name__)
        threading.Thread(target=work,daemon=True).start()

    def completed(self, rows, error):
        self.busy=False
        if error:
            if self.last_error!=error:
                self.write('Monitor nie może połączyć się z SQL: '+error+'. Kontrola będzie ponowiona za minutę.')
            self.last_error=error;return
        if self.last_error: self.write('Przywrócono połączenie monitora z SQL.')
        self.last_error=None
        self.table.setColumnCount(5);self.table.setHorizontalHeaderLabels(['Manipulator','IP','Ostatni sygnał (UTC)','Stan','Symulacja >24 h'])
        self.table.setRowCount(len(rows))
        for index,row in enumerate(rows):
            values=[row['name'],str(row.get('ip_address') or 'brak'),display_timestamp(row['last_seen_at']),'OFFLINE >24 h' if row['offline'] else 'Online / kontakt w ostatnich 24 h','Tak' if row['simulated_offline'] else 'Nie']
            for col,value in enumerate(values): self.table.setItem(index,col,W.QTableWidgetItem(value))
            if row.get('transition'):
                self.write(row['name']+(': brak kontaktu ponad 24 h' if row['offline'] else ': przywrócono kontakt')+' — powiadomiono klienta i serwis (symulacja).')
        self.table.resizeColumnsToContents()
        if not rows: self.write('Brak zarejestrowanych manipulatorów. Uruchom aplikację kontrolera z tą bazą SQL.')


def main():
    app=W.QApplication(sys.argv)
    apply_checkbox_style(app)
    window=MonitorWindow();window.show()
    if '--smoke-test' in sys.argv: C.QTimer.singleShot(750,app.quit)
    return app.exec()


if __name__=='__main__':
    raise SystemExit(main())
