"""Editable SQL Server field with on-demand SQL Browser discovery."""
import re

from PySide6 import QtCore as C, QtNetwork as N, QtWidgets as W


BROWSER_PORT = 1434


def parse_browser_reply(packet):
    """Read TCP endpoints from a SQL Server Resolution Protocol response."""
    packet = bytes(packet)
    if len(packet) < 3 or packet[0] != 5 or int.from_bytes(packet[1:3], 'little') != len(packet) - 3:
        return []
    endpoints = []
    for record in packet[3:].rstrip(b'\x00').split(b';;'):
        parts = record.decode('ascii', errors='replace').strip(';').split(';')
        fields = dict(zip((key.lower() for key in parts[::2]), parts[1::2]))
        host = fields.get('servername', '')
        instance = fields.get('instancename', '')
        port = fields.get('tcp', '')
        if (re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,254}', host)
                and re.fullmatch(r'[A-Za-z0-9_$-]{1,128}', instance)
                and re.fullmatch(r'[0-9]{1,5}', port) and 1 <= int(port) <= 65535):
            endpoints.append((host, instance, int(port)))
    return endpoints


class SqlServerPicker(W.QComboBox):
    def __init__(self, value):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
        self.setCompleter(None)
        self.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(18)
        self.setToolTip('Rozwiń listę, aby wykryć SQL Server w sieci lokalnej.')
        self.activated.connect(self.select_endpoint)

        self.socket = N.QUdpSocket(self)
        self.socket.setProxy(N.QNetworkProxy(N.QNetworkProxy.ProxyType.NoProxy))
        self.socket.readyRead.connect(self.read_replies)
        self.timer = C.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.finish_discovery)
        self.endpoints = {}
        self.set_rows([], 'Rozwiń listę, aby wyszukać serwery SQL')
        self.setEditText(value)

    def wheelEvent(self, event):
        event.ignore()

    def showPopup(self):
        if not self.timer.isActive():
            self.start_discovery()
        super().showPopup()

    def start_discovery(self):
        self.endpoints.clear()
        if self.count() == 1 and self.itemData(0) is None:
            self.set_rows([], 'Wyszukiwanie serwerów SQL…')
        if not self.socket.bind(N.QHostAddress.SpecialAddress.AnyIPv4, 0):
            self.set_rows([], 'Wykrywanie SQL jest niedostępne')
            return
        addresses = {'255.255.255.255'}
        for interface in N.QNetworkInterface.allInterfaces():
            if interface.flags() & N.QNetworkInterface.InterfaceFlag.IsUp:
                addresses.update(entry.broadcast().toString() for entry in interface.addressEntries()
                                 if entry.ip().protocol() == N.QAbstractSocket.NetworkLayerProtocol.IPv4Protocol
                                 and not entry.ip().isLoopback() and not entry.broadcast().isNull())
        self.timer.start(1200)
        for address in addresses:
            self.socket.writeDatagram(b'\x02', N.QHostAddress(address), BROWSER_PORT)
        self.socket.writeDatagram(b'\x03', N.QHostAddress.SpecialAddress.LocalHost, BROWSER_PORT)

    def read_replies(self):
        for _ in range(64):
            if not self.socket.hasPendingDatagrams():
                return
            packet, _, port = self.socket.readDatagram(65535)
            if port == BROWSER_PORT:
                for host, instance, tcp_port in parse_browser_reply(packet):
                    key = (host.casefold(), instance.casefold(), tcp_port)
                    if len(self.endpoints) < 100:
                        self.endpoints.setdefault(key, (host, instance, tcp_port))

    def finish_discovery(self):
        self.socket.close()
        self.set_rows([self.endpoints[key] for key in sorted(self.endpoints)],
                      'Nie znaleziono serwerów SQL — wpisz adres ręcznie')

    def set_rows(self, endpoints, empty_message):
        current_text = self.currentText()
        blocker = C.QSignalBlocker(self)
        # Keep at least one row while updating an open popup.
        previous_count = self.count()
        for host, instance, port in endpoints:
            identity = host if instance.upper() == 'MSSQLSERVER' else f'{host}\\{instance}'
            self.addItem(f'{identity}  ·  TCP {port}', f'{host},{port}')
        if not endpoints:
            self.addItem(empty_message)
            self.model().item(self.count() - 1).setEnabled(False)
        for _ in range(previous_count):
            self.removeItem(0)
        self.setCurrentIndex(-1)
        self.setEditText(current_text)
        blocker.unblock()

    def select_endpoint(self, index):
        endpoint = self.itemData(index)
        if endpoint:
            self.setEditText(endpoint)
