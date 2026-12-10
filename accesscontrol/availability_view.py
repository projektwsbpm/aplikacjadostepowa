"""Administrator-only calendar editor for global or selected controllers."""
from datetime import datetime
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from .availability import DEFAULT, ALL, validate_policy, available, download_polish_holidays, key
from .gui_messages import warning
import copy


class NoWheelCalendar(W.QCalendarWidget):
    """Keep the availability calendar from changing month on mouse-wheel use."""

    def wheelEvent(self,event):
        event.ignore()


class AvailabilityView(W.QWidget):
    def __init__(self,window):
        super().__init__();self.window=window;self.policies={};self.calendar_data={};self.closed=[];self.controllers=[]
        root=W.QVBoxLayout(self);root.addWidget(W.QLabel('Dostępność manipulatorów — godziny lokalne, Polska'))
        note=W.QLabel('Poza harmonogramem wejście jest odmawiane także offline. Zapis dla wszystkich zastępuje indywidualne reguły. Indywidualna reguła ma pierwszeństwo przed globalną.');note.setWordWrap(True);root.addWidget(note)
        row=W.QHBoxLayout();self.targets=W.QListWidget();self.targets.setSelectionMode(W.QAbstractItemView.MultiSelection);self.targets.setMaximumHeight(150);row.addWidget(self.targets,1)
        right=W.QVBoxLayout();self.all=W.QCheckBox('Wszystkie manipulatory (także przyszłe)');self.all.setChecked(True);self.all.toggled.connect(lambda x:self.targets.setEnabled(not x));right.addWidget(self.all);self.targets.setEnabled(False)
        self.load_button=W.QPushButton('Wczytaj wybraną regułę');self.load_button.clicked.connect(self.load_selected);right.addWidget(self.load_button)
        refresh=W.QPushButton('Odśwież listę i reguły');refresh.clicked.connect(self.refresh);right.addWidget(refresh);row.addLayout(right);root.addLayout(row)
        days=W.QHBoxLayout();self.days=[]
        for name in ('Pon','Wt','Śr','Czw','Pt','Sob','Ndz'):
            item=W.QCheckBox(name);item.setChecked(True);item.toggled.connect(self.paint_calendar);self.days.append(item);days.addWidget(item)
        weekdays=W.QPushButton('Tylko pon.–pt.');weekdays.clicked.connect(self.weekdays);days.addWidget(weekdays);days.addStretch();root.addLayout(days)
        times=W.QHBoxLayout();self.start=W.QLineEdit('00:00');self.end=W.QLineEdit('24:00');self.start.setMaximumWidth(110);self.end.setMaximumWidth(110)
        times.addWidget(W.QLabel('Od (HH:MM)'));times.addWidget(self.start);times.addWidget(W.QLabel('Do (HH:MM)'));times.addWidget(self.end)
        self.holidays=W.QCheckBox('Niedostępny w święta ustawowe');self.holidays.toggled.connect(self.paint_calendar);times.addWidget(self.holidays);times.addStretch();root.addLayout(times)
        root.addWidget(W.QLabel('Godziny przechodzące przez północ przypisane są do dnia rozpoczęcia. Święta i wyjątki dat blokują cały dzień.'))
        row=W.QHBoxLayout();self.country=W.QComboBox();self.country.addItem('Polska','PL');self.year=W.QSpinBox();self.year.setRange(2000,2100);self.year.setValue(datetime.now().year)
        download=W.QPushButton('Pobierz święta dla roku');download.clicked.connect(self.download);row.addWidget(self.country);row.addWidget(self.year);row.addWidget(download);row.addStretch();root.addLayout(row)
        self.calendar=NoWheelCalendar();self.calendar.setGridVisible(True);self.calendar.currentPageChanged.connect(self.paint_calendar);root.addWidget(self.calendar,1)
        self.marked=set();self.summary=W.QLabel('');self.summary.setWordWrap(True);root.addWidget(self.summary)
        bar=W.QHBoxLayout();add=W.QPushButton('Wyłącz / przywróć wybraną datę');add.clicked.connect(self.toggle_date);bar.addWidget(add)
        save=W.QPushButton('Zapisz harmonogram');save.clicked.connect(self.save);bar.addWidget(save)
        delete=W.QPushButton('Usuń przypisaną regułę');delete.clicked.connect(self.remove);bar.addWidget(delete);root.addLayout(bar)
        self.paint_calendar()
    def weekdays(self):
        for i,c in enumerate(self.days):c.setChecked(i<5)
    def selected(self):return [ALL] if self.all.isChecked() else [item.data(C.Qt.UserRole) for item in self.targets.selectedItems()]
    def policy(self):return validate_policy(dict(days=[i for i,c in enumerate(self.days) if c.isChecked()],start=self.start.text().strip(),end=self.end.text().strip(),holidays=self.holidays.isChecked(),calendar=self.calendar_data,closed=self.closed))
    def set_policy(self,p):
        p=validate_policy(p);self.calendar_data=copy.deepcopy(p['calendar']);self.closed=list(p['closed'])
        for i,c in enumerate(self.days):c.setChecked(i in p['days'])
        self.start.setText(p['start']);self.end.setText(p['end']);self.holidays.setChecked(p['holidays']);self.paint_calendar()
    def refresh(self):
        w=self.window
        if not w.db or w.busy or 'settings.manage' not in w.permissions or not getattr(w.db,'online',False):return
        db,op=w.db,w.operator
        w.run(lambda:(db.availability_controllers(op),db.availability_policies(op)),self.show_data)
    def show_data(self,data):
        self.controllers,self.policies=data;selected=set(self.selected());self.targets.clear()
        for row in self.controllers:
            cid=key(row['controller_id']);item=W.QListWidgetItem(row['name']+(' — indywidualny' if cid in self.policies else ' — globalny / domyślny'));item.setData(C.Qt.UserRole,cid);self.targets.addItem(item);item.setSelected(cid in selected)
        self.summary.setText(f'Zapisane reguły: {len(self.policies)}. Wczytaj regułę, aby ją edytować.');self.paint_calendar()
    def load_selected(self):
        targets=self.selected()
        if len(targets)!=1:
            warning(self,'Dostępność','Wybierz jedną regułę do wczytania. Zapis może dotyczyć wielu manipulatorów.');return
        self.set_policy(self.policies.get(targets[0],self.policies.get(ALL,DEFAULT)))
    def download(self):
        year=self.year.value()
        def done(dates):
            self.calendar_data[str(year)]=dates;self.calendar.setCurrentPage(year,1);self.paint_calendar()
        self.window.run(lambda:download_polish_holidays(year),done)
    def toggle_date(self):
        value=self.calendar.selectedDate().toString('yyyy-MM-dd')
        if value in self.closed:self.closed.remove(value)
        else:self.closed.append(value)
        self.paint_calendar()
    def paint_calendar(self,*_):
        if not hasattr(self,'calendar') or not hasattr(self,'marked'):return
        for stamp in self.marked:self.calendar.setDateTextFormat(C.QDate.fromString(stamp,'yyyy-MM-dd'),G.QTextCharFormat())
        self.marked.clear();year=self.calendar.yearShown();month=self.calendar.monthShown();first=C.QDate(year,month,1)
        for i in range(first.daysInMonth()):
            d=first.addDays(i);stamp=d.toString('yyyy-MM-dd');holiday=stamp in self.calendar_data.get(str(year),[])
            closed=stamp in self.closed or not self.days[d.dayOfWeek()-1].isChecked() or (holiday and self.holidays.isChecked())
            if closed or holiday:
                fmt=G.QTextCharFormat();fmt.setBackground(G.QColor('#7f1d1d' if closed else '#854d0e'));fmt.setForeground(G.QColor('#ffffff'));self.calendar.setDateTextFormat(d,fmt);self.marked.add(stamp)
        years=', '.join(sorted(self.calendar_data)) or 'brak'
        self.summary.setText(f'Kalendarze świąt: {years} · Wyjątki: {len(self.closed)}. Czerwone dni = niedostępne; żółte = święta. Brak pobranego roku przy włączonych świętach blokuje dostęp do czasu uzupełnienia.')
    def save(self):
        try:p=self.policy();targets=self.selected()
        except Exception as exc:warning(self,'Dostępność',str(exc));return
        self._commit(targets,p)
    def remove(self):self._commit(self.selected(),None)
    def _commit(self,targets,p):
        w=self.window
        if not targets:warning(self,'Dostępność','Zaznacz co najmniej jeden manipulator.');return
        if ALL in targets and W.QMessageBox.question(self,'Dostępność','Zastąpić wszystkie indywidualne reguły regułą globalną (lub usunąć wszystkie)?')!=W.QMessageBox.Yes:return
        if not w.db or w.busy or not getattr(w.db,'online',False) or 'settings.manage' not in w.permissions:return
        db,op=w.db,w.operator
        def work():
            db.save_availability(op,targets,p);db.refresh_source(force=True)
            return db.availability_controllers(op),db.availability_policies(op)
        def done(data):self.show_data(data);w.log('Zapisano regułę dostępności manipulatorów.','success')
        w.run(work,done)
