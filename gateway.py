"""Central gateway launcher; run on the SQL host under the configured Windows account."""
import json
import sys
import threading
import zipfile
from pathlib import Path
from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel, QPushButton, QCheckBox, QTextEdit, QFileDialog
from accesscontrol.config import APP_DIR, load_config, load_password, model_directory
from accesscontrol.terminal_gateway import Gateway, sql_factory


class Bus(QObject):
    message=Signal(str)
    ready=Signal(object)
    failed=Signal(str)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Face Access — Centrala manipulatorów')
        self.resize(760,520)
        self.gateway=None
        self.starting=False
        self.bus=Bus()
        self.bus.message.connect(self.log)
        self.bus.ready.connect(self.ready)
        self.bus.failed.connect(self.failed)
        layout=QVBoxLayout(self)
        info=QLabel('Uruchom na komputerze z SQL. Konfiguracja bazy i hasło pochodzą z pełnej aplikacji, z tego samego konta Windows.\nUczestnicy nie otrzymują konta SQL. Nowym manipulatorom przypisz strefę w pełnej aplikacji.')
        info.setWordWrap(True)
        layout.addWidget(info)
        self.start=QPushButton('Uruchom centralę')
        self.start.clicked.connect(self.begin)
        layout.addWidget(self.start)
        self.joins=QCheckBox('Prezentacja: pozwól nowym manipulatorom dołączać')
        self.joins.setEnabled(False)
        self.joins.toggled.connect(self.joining)
        layout.addWidget(self.joins)
        self.export=QPushButton('Eksportuj ZIP dla uczestników')
        self.export.setEnabled(False)
        self.export.clicked.connect(self.export_bundle)
        layout.addWidget(self.export)
        self.output=QTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output)

    def log(self,text):
        self.output.append(text)

    def begin(self):
        self.start.setEnabled(False)
        self.starting=True
        self.log('Sprawdzanie SQL i ładowanie modeli…')
        def work():
            try:
                config=load_config()
                factory=sql_factory(config,load_password(config),APP_DIR/'gateway')
                gateway=Gateway(APP_DIR/'gateway',factory,self.bus.message.emit)
                gateway.start()
                self.bus.ready.emit(gateway)
            except Exception as exc:self.bus.failed.emit(str(exc))
        threading.Thread(target=work,daemon=True).start()

    def ready(self,gateway):
        self.starting=False
        self.gateway=gateway
        self.start.setText('Centrala uruchomiona')
        self.joins.setEnabled(True)
        self.export.setEnabled(True)
        self.log('Centrala działa. Port TCP i UDP 47863. Włącz dołączanie na czas prezentacji.')

    def failed(self,text):
        self.starting=False
        self.start.setEnabled(True)
        self.log('Błąd: '+text)

    def joining(self,enabled):
        if self.gateway:self.gateway.joining=enabled
        self.log('Dołączanie nowych manipulatorów: '+('włączone' if enabled else 'wyłączone'))

    def export_bundle(self):
        base=model_directory().parent
        exe=base/'FaceAccessManipulator.exe'
        if not exe.exists():
            self.log('Brak FaceAccessManipulator.exe obok centrali. Najpierw pobierz pełny build Windows z GitHub Actions.')
            return
        path,_=QFileDialog.getSaveFileName(self,'Zapisz paczkę uczestników','FaceAccessManipulator.zip','ZIP (*.zip)')
        if not path:return
        try:
            with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
                archive.write(exe,exe.name)
                archive.writestr('terminal-profile.json',json.dumps(self.gateway.profile,indent=2))
                archive.writestr('START.txt','Rozpakuj całość. Uruchom FaceAccessManipulator.exe na Windows 11 w tej samej sieci co centrala. Zezwól na kamerę. Nie potrzebujesz SQL ani konfiguracji. Prowadzący przypisuje strefę.\n')
                # Only a validated sound file is copied; never export the application config.
                from accesscontrol.sounds import validate_sound
                configured=load_config().get('doorbell_sound_path','')
                if configured:
                    try:archive.write(validate_sound(configured),'sounds/doorbell.wav')
                    except (OSError,ValueError):pass
            self.log('Zapisano paczkę: '+path)
        except Exception as exc:self.log('Eksport nie powiódł się: '+str(exc))

    def closeEvent(self,event):
        if self.starting:
            self.log('Poczekaj na zakończenie uruchamiania centrali.')
            event.ignore()
            return
        if self.gateway:self.gateway.close()
        event.accept()


def main():
    app=QApplication(sys.argv)
    window=Window()
    window.show()
    if '--smoke-test' in sys.argv:QTimer.singleShot(100,app.quit)
    return app.exec()


if __name__=='__main__':
    sys.exit(main())
