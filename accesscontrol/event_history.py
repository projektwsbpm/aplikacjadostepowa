"""Read-only SQL event history, kept separate from the current boot log."""
import threading
from datetime import datetime, time, timedelta, timezone
from PySide6 import QtCore as C, QtWidgets as W
from .config import resource_path
from .polish import label, details_text


def utc_date_bounds(start, end):
    """Local calendar days, including DST, converted to SQL's naive UTC."""
    return tuple(datetime.combine(day,time.min).astimezone(timezone.utc).replace(tzinfo=None)
                 for day in (start,end+timedelta(days=1)))


class HistoryBus(C.QObject):
    done=C.Signal(object,object)


class EventHistoryDialog(W.QDialog):
    PAGE_SIZE=500

    def __init__(self,db,operator,parent=None):
        super().__init__(parent)
        self.db=db;self.operator=operator;self.offset=0;self.busy=False;self.loaded=False
        self.setWindowTitle('Historia logów systemowych');self.resize(1100,650)
        layout=W.QVBoxLayout(self)
        layout.addWidget(W.QLabel('Archiwum zdarzeń SQL. Daty w czasie lokalnym. Przeglądanie nie zmienia bieżącego logu.'))
        row=W.QHBoxLayout();layout.addLayout(row)
        self.start=W.QDateEdit(C.QDate.currentDate());self.end=W.QDateEdit(C.QDate.currentDate())
        for field in (self.start,self.end): field.setCalendarPopup(True);field.setDisplayFormat('yyyy-MM-dd')
        row.addWidget(W.QLabel('Od'));row.addWidget(self.start);row.addWidget(W.QLabel('Do'));row.addWidget(self.end)
        self.types=W.QToolButton();self.types.setText('Typy zdarzeń: wszystkie')
        self.types.setPopupMode(W.QToolButton.InstantPopup);self.menu=W.QMenu(self.types);self.types.setMenu(self.menu)
        tick=resource_path('assets/check.png').as_posix()
        self.menu.setStyleSheet('''
            QMenu::item { min-height: 32px; padding: 3px 20px 3px 42px; }
            QMenu::indicator:non-exclusive {
                width: 24px; height: 24px; left: 7px; border-radius: 3px;
                background-color: #182638; border: 2px solid #d4e2f0;
            }
            QMenu::indicator:non-exclusive:checked {
                background-color: #1565a6; border-color: #cdeaff; image: url("%s");
            }
        ''' % tick)
        self.type_actions=[];row.addWidget(self.types)
        self.apply=W.QPushButton('Pokaż / odśwież');self.apply.clicked.connect(self.search);row.addWidget(self.apply)
        self.table=W.QTableWidget();self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(['Czas','Typ zdarzenia','Poziom','Osoba','Szczegóły','Powiadomienia (symulacja)'])
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.table.setWordWrap(True);self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        self.status=W.QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        bottom=W.QHBoxLayout();layout.addLayout(bottom)
        self.previous=W.QPushButton('Poprzednia strona');self.next=W.QPushButton('Następna strona')
        self.previous.clicked.connect(lambda:self.page(-1));self.next.clicked.connect(lambda:self.page(1))
        bottom.addWidget(self.previous);bottom.addWidget(self.next);bottom.addStretch()
        close=W.QPushButton('Zamknij');close.clicked.connect(self.accept);bottom.addWidget(close)
        self.bus=HistoryBus(self);self.bus.done.connect(self.completed)
        self.filters=None;C.QTimer.singleShot(0,self.search)

    def select_all(self, checked):
        for action in self.type_actions: action.setChecked(checked)
        self.update_type_label()

    def update_type_label(self):
        count=sum(a.isChecked() for a in self.type_actions)
        self.types.setText('Typy zdarzeń: '+('wszystkie' if count==len(self.type_actions) else str(count)))

    def search(self):
        if self.busy:return
        start,end=self.start.date().toPython(),self.end.date().toPython()
        if start>end:
            self.status.setText('Data „Od” nie może być późniejsza niż „Do”.');return
        since,until=utc_date_bounds(start,end)
        selected=[a.data() for a in self.type_actions if a.isChecked()]
        self.filters=dict(since=since,until=until,event_types=selected if self.loaded and len(selected)!=len(self.type_actions) else None)
        self.offset=0;self.fetch()

    def page(self, direction):
        if self.busy:return
        self.offset=max(0,self.offset+direction*self.PAGE_SIZE);self.fetch()

    def fetch(self):
        self.busy=True
        for control in (self.apply,self.start,self.end,self.types,self.previous,self.next):control.setEnabled(False)
        self.status.setText('Wczytywanie historii…')
        filters=dict(self.filters,offset=self.offset,limit=self.PAGE_SIZE+1)
        need_types=not self.loaded
        def work():
            try:
                types=self.db.event_types(self.operator) if need_types else None
                records=self.db.events(self.operator,**filters)
                self.bus.done.emit((types,records),None)
            except Exception:
                self.bus.done.emit(None,'Nie można odczytać historii. Sprawdź połączenie z SQL i uprawnienia do diagnostyki.')
        threading.Thread(target=work,daemon=True).start()

    def completed(self,result,error):
        self.busy=False
        for control in (self.apply,self.start,self.end,self.types):control.setEnabled(True)
        if error:
            self.table.setRowCount(0);self.status.setText(error);return
        types,records=result
        if types is not None:
            self.menu.clear()
            self.menu.addAction('Zaznacz wszystkie',lambda:self.select_all(True))
            self.menu.addAction('Odznacz wszystkie',lambda:self.select_all(False));self.menu.addSeparator()
            self.type_actions=[]
            for kind in sorted(types,key=label):
                action=self.menu.addAction(label(kind));action.setData(kind);action.setCheckable(True);action.setChecked(True)
                action.toggled.connect(self.update_type_label);self.type_actions.append(action)
            self.loaded=True
        more=len(records)>self.PAGE_SIZE;records=records[:self.PAGE_SIZE]
        self.table.setRowCount(len(records))
        colors={'error':'#f87171','warning':'#facc15','info':'#60a5fa'}
        from PySide6.QtGui import QColor
        for i,event in enumerate(records):
            stamp=event['created_at'].replace(tzinfo=timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M:%S')
            notified=label(event['recipient_type'])+' ('+label(event['notification_status'])+')' if event.get('recipient_type') else ''
            values=[stamp,label(event['event_type']),label(event['severity']),str(event.get('subject_user_id') or ''),details_text(event['details_json']),notified]
            for j,value in enumerate(values):
                item=W.QTableWidgetItem(value);self.table.setItem(i,j,item)
                item.setForeground(QColor('#4ade80' if event['event_type']=='access_granted' else colors.get(event['severity'],'#60a5fa')))
        self.table.resizeColumnsToContents();self.table.setColumnWidth(4,380);self.table.resizeRowsToContents()
        self.previous.setEnabled(self.offset>0);self.next.setEnabled(more)
        self.status.setText(f'Strona {self.offset//self.PAGE_SIZE+1} · wpisów: {len(records)}'+(' · dostępna następna strona' if more else ''))
