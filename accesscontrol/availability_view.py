"""Permanent weekly schedule and year-based holiday exceptions."""
from datetime import datetime
from PySide6 import QtCore as C, QtWidgets as W
from .availability import DEFAULT, ALL, validate_policy, download_polish_holidays_named, key
from .gui_messages import warning
import copy

class AvailabilityView(W.QWidget):
    def __init__(self,window):
        super().__init__();self.window=window;self.policies={};self.controllers=[];self.holiday_data={}
        self.loaded_backend=None
        root=W.QVBoxLayout(self);root.addWidget(W.QLabel('Harmonogram manipulatora — stały tygodniowy + wyjątki świąteczne'))
        note=W.QLabel('Godziny tygodniowe obowiązują bezterminowo. Święta są osobnym kalendarzem wyjątków dla wybranego roku.');note.setWordWrap(True);root.addWidget(note)
        row=W.QHBoxLayout();self.targets=W.QListWidget();self.targets.setSelectionMode(W.QAbstractItemView.MultiSelection);self.targets.setMaximumHeight(120);row.addWidget(self.targets,1)
        right=W.QVBoxLayout();self.all=W.QCheckBox('Wszystkie manipulatory (także przyszłe)');self.all.setChecked(True);self.all.toggled.connect(lambda x:self.targets.setEnabled(not x));right.addWidget(self.all);self.targets.setEnabled(False)
        for text,slot in [('Wczytaj wybraną regułę',self.load_selected),('Odśwież listę i reguły',self.refresh)]:
            b=W.QPushButton(text);b.clicked.connect(slot);right.addWidget(b)
        row.addLayout(right);root.addLayout(row);root.addWidget(W.QLabel('Stałe godziny tygodnia'))
        self.weekly=[];grid=W.QGridLayout();grid.addWidget(W.QLabel('Dzień'),0,0);grid.addWidget(W.QLabel('Aktywny'),0,1);grid.addWidget(W.QLabel('Od'),0,2);grid.addWidget(W.QLabel('Do'),0,3)
        for i,name in enumerate(('Poniedziałek','Wtorek','Środa','Czwartek','Piątek','Sobota','Niedziela')):
            enabled=W.QCheckBox(name);enabled.setChecked(True);start=W.QLineEdit('00:00');end=W.QLineEdit('24:00');start.setMaximumWidth(75);end.setMaximumWidth(75);self.weekly.append((enabled,start,end));grid.addWidget(enabled,i+1,0);grid.addWidget(start,i+1,2);grid.addWidget(end,i+1,3)
        root.addLayout(grid);root.addWidget(W.QLabel('Kalendarz świąt — wyjątki dla wybranego roku'))
        controls=W.QHBoxLayout();self.year=W.QComboBox();self.year.addItems([str(y) for y in range(datetime.now().year-1,datetime.now().year+6)]);self.year.setCurrentText(str(datetime.now().year));self.year.currentTextChanged.connect(lambda _:self.load_holidays());download=W.QPushButton('Pobierz święta');download.clicked.connect(self.download);controls.addWidget(self.year);controls.addWidget(download);controls.addStretch();root.addLayout(controls)
        self.holiday_table=W.QTableWidget(0,5);self.holiday_table.setHorizontalHeaderLabels(['Data','Święto','Traktuj jako','Od','Do']);self.holiday_table.horizontalHeader().setStretchLastSection(True);self.holiday_table.setMaximumHeight(230);root.addWidget(self.holiday_table)
        self.holiday_table.cellChanged.connect(self.holiday_changed);bar=W.QHBoxLayout();save=W.QPushButton('Zapisz harmonogram');save.clicked.connect(self.save);bar.addWidget(save);delete=W.QPushButton('Usuń przypisaną regułę');delete.clicked.connect(self.remove);bar.addWidget(delete);root.addLayout(bar)
        self.summary=W.QLabel('');self.summary.setWordWrap(True);root.addWidget(self.summary);self.load_holidays()
    def selected(self):return [ALL] if self.all.isChecked() else [item.data(C.Qt.UserRole) for item in self.targets.selectedItems()]
    def policy(self):
        weekly={str(i):{'enabled':e.isChecked(),'start':s.text().strip(),'end':n.text().strip()} for i,(e,s,n) in enumerate(self.weekly)};days=[i for i,v in enumerate(self.weekly) if v[0].isChecked()];first=weekly['0']
        return validate_policy(dict(days=days,start=first['start'],end=first['end'],holidays=False,calendar={},closed=[],weekly=weekly,holiday_overrides=self.holiday_data))
    def set_policy(self,p):
        p=validate_policy(p);self.holiday_data=copy.deepcopy(p.get('holiday_overrides',{}));weekly=p.get('weekly',{})
        for i,(e,s,n) in enumerate(self.weekly):
            v=weekly.get(str(i),{});e.setChecked(v.get('enabled',True));s.setText(v.get('start','00:00'));n.setText(v.get('end','24:00'))
        self.load_holidays()
    def _writable(self):
        db=self.window.db
        return bool(db and 'settings.manage' in self.window.permissions
                    and (not hasattr(db,'online') or bool(db.online)))
    def refresh(self):
        w=self.window
        if not w.db or w.busy or not self._writable():return
        db,operator=w.db,w.operator
        def loaded(data):
            self.show_data(data)
            if self.loaded_backend is db:
                return
            controller_id=w.config.get('controller_id')
            local=key(controller_id) if controller_id else None
            if local in self.policies:
                for index in range(self.targets.count()):
                    item=self.targets.item(index)
                    if item.data(C.Qt.UserRole)==local:
                        self.all.setChecked(False)
                        self.targets.clearSelection()
                        item.setSelected(True)
                        break
            if len(self.selected())==1:
                self.load_selected()
            self.loaded_backend=db
        w.run(lambda:(db.availability_controllers(operator),db.availability_policies(operator)),loaded)
    def show_data(self,data):
        self.controllers,self.policies=data;selected=set(self.selected());self.targets.clear()
        for row in self.controllers:
            cid=key(row['controller_id']);item=W.QListWidgetItem(row['name']+(' — indywidualny' if cid in self.policies else ' — globalny / domyślny'));item.setData(C.Qt.UserRole,cid);self.targets.addItem(item);item.setSelected(cid in selected)
        self.summary.setText(f'Zapisane reguły: {len(self.policies)}.')
    def load_selected(self):
        targets=self.selected()
        if len(targets)!=1:return warning(self,'Dostępność','Wybierz jedną regułę do wczytania.')
        self.set_policy(self.policies.get(targets[0],self.policies.get(ALL,DEFAULT)))
    def download(self):
        year=int(self.year.currentText())
        def done(items):self.holiday_data[str(year)]=[dict(item,mode='workday') for item in items];self.load_holidays()
        self.window.run(lambda:download_polish_holidays_named(year),done)
    def load_holidays(self):
        year=self.year.currentText();items=self.holiday_data.get(year,[]);self.holiday_table.blockSignals(True);self.holiday_table.setRowCount(len(items))
        for r,item in enumerate(items):
            self.holiday_table.setItem(r,0,W.QTableWidgetItem(item['date']));self.holiday_table.setItem(r,1,W.QTableWidgetItem(item.get('name','Święto ustawowe')));combo=W.QComboBox();combo.addItem('Normalny dzień pracy','workday');combo.addItem('Weekend','weekend');combo.addItem('Niestandardowy','custom');combo.setCurrentIndex(combo.findData(item.get('mode','workday')));combo.currentIndexChanged.connect(lambda _,row=r:self.holiday_changed(row,2));self.holiday_table.setCellWidget(r,2,combo);self.holiday_table.setItem(r,3,W.QTableWidgetItem(item.get('start','08:00')));self.holiday_table.setItem(r,4,W.QTableWidgetItem(item.get('end','12:00')))
        self.holiday_table.blockSignals(False);self.summary.setText(f'Rok {year}: {len(items)} świąt. Wybierz normalny dzień, weekend lub własne godziny.')
    def holiday_changed(self,*args):
        for r,item in enumerate(self.holiday_data.get(self.year.currentText(),[])):
            combo=self.holiday_table.cellWidget(r,2);item['mode']=combo.currentData() if combo else item.get('mode','workday')
            if self.holiday_table.item(r,3):item['start']=self.holiday_table.item(r,3).text();item['end']=self.holiday_table.item(r,4).text()
    def save(self):
        self.window.log('Harmonogram: rozpoczęto zapis.','technical')
        try:p=self.policy();targets=self.selected()
        except Exception as exc:
            self.window.log(f'Harmonogram: zapis odrzucony — {exc}','error')
            return warning(self,'Dostępność',str(exc))
        self._commit(targets,p)
    def remove(self):
        self.window.log('Harmonogram: rozpoczęto usuwanie reguły.','technical')
        self._commit(self.selected(),None)
    def _commit(self,targets,p):
        w=self.window
        if not targets:
            w.log('Harmonogram: brak wybranego manipulatora — nic nie zapisano.','error')
            return warning(self,'Dostępność','Zaznacz co najmniej jeden manipulator.')
        if not w.db or w.busy or not self._writable():
            reason='brak aktywnego połączenia SQL' if not w.db or not getattr(w.db,'online',True) else 'aplikacja jest zajęta'
            w.log(f'Harmonogram: zapis niemożliwy — {reason}.','error')
            return warning(self,'Dostępność','Harmonogram można zapisać tylko przy aktywnym połączeniu SQL albo w trybie DEMO.')
        def work():
            w.db.save_availability(w.operator,targets,p)
            return w.db.availability_controllers(w.operator),w.db.availability_policies(w.operator)
        def done(data):
            controllers,policies=data
            expected=validate_policy(p) if p is not None else None
            keys=[key(target) for target in targets]
            actual_ok=True
            for target in keys:
                actual=policies.get(target)
                if expected is None:
                    actual_ok &= actual is None
                else:
                    try: actual_ok &= validate_policy(actual)==expected
                    except (TypeError,ValueError): actual_ok=False
            self.show_data((controllers,policies))
            if not actual_ok:
                message='SQL nie potwierdził zapisu harmonogramu — pozostawiono stan faktyczny bez komunikatu sukcesu.'
                w.log(message,'error')
                warning(self,'Dostępność',message)
                return
            backend='DEMO (tylko do zamknięcia aplikacji)' if w.demo_active else 'SQL'
            action='Usunięto regułę harmonogramu' if p is None else 'Harmonogram zapisany'
            message=f'{action}. Potwierdzono odczytem z {backend}.'
            w.log(message,'success')
            self.summary.setStyleSheet('color:#4ade80;font-weight:700;')
            self.summary.setText(message)
        w.run(work,done)
