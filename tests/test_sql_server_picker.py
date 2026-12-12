from PySide6.QtCore import QByteArray

from accesscontrol.sql_server_picker import parse_browser_reply


def browser_reply(payload):
    return b'\x05' + len(payload).to_bytes(2, 'little') + payload


def test_sql_browser_reply_lists_instances_with_tcp_ports():
    packet = browser_reply(
        b'ServerName;SQL01;InstanceName;SQLEXPRESS;IsClustered;No;Version;16.0;tcp;51433;;'
        b'ServerName;SQL01;InstanceName;MSSQLSERVER;IsClustered;No;Version;16.0;tcp;1433;;'
        b'ServerName;SQL01;InstanceName;PIPEONLY;IsClustered;No;Version;16.0;np;pipe;;'
    )
    assert parse_browser_reply(QByteArray(packet)) == [('SQL01', 'SQLEXPRESS', 51433), ('SQL01', 'MSSQLSERVER', 1433)]
    assert parse_browser_reply(packet[:-1]) == []


def test_sql_browser_reply_rejects_invalid_endpoints():
    packet = browser_reply(
        b'ServerName;BAD,SERVER;InstanceName;SQLEXPRESS;tcp;1433;;'
        b'ServerName;SQL01;InstanceName;SQLEXPRESS;tcp;65536;;'
    )
    assert parse_browser_reply(packet) == []
