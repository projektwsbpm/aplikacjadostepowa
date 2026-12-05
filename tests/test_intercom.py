import json
import queue
import socket
import time
import numpy as np
import pytest
from accesscontrol.intercom_link import IntercomLink,encode,extract,CONTROL,VIDEO,AUDIO,BELL,HEADER,MAX_PAYLOAD


def wait_for(events,kind,timeout=4):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        try: event=events.get(timeout=.1)
        except queue.Empty:continue
        if event[0]==kind:return event[1]
    raise AssertionError('Missing event: '+kind)


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        return sock.getsockname()[1]


def test_framing_fragmentation_and_limits():
    packet=encode(VIDEO,b'jpeg')+encode(AUDIO,b'pcm')
    buf=bytearray(packet[:3]);assert extract(buf)==[]
    buf.extend(packet[3:]);assert extract(buf)==[(VIDEO,b'jpeg'),(AUDIO,b'pcm')]
    assert not buf
    with pytest.raises(ValueError):extract(bytearray(HEADER.pack(1,MAX_PAYLOAD+1)))
    with pytest.raises(ValueError):encode(99,b'')


def test_paired_transport_audio_video_commands_and_disconnect():
    server_events=queue.Queue();client_events=queue.Queue();number=port()
    server=IntercomLink('controller','',number,'test-shared-key',lambda *e:server_events.put(e))
    client=IntercomLink('reception','',number,'test-shared-key',lambda *e:client_events.put(e))
    try:
        server.start();wait_for(server_events,'status');client.start()
        wait_for(server_events,'connected');wait_for(client_events,'connected')
        client.command({'type':'action','action':'security'})
        assert wait_for(server_events,'command')['action']=='security'
        server.send(BELL,b'wave-event');assert wait_for(client_events,'bell')==b'wave-event'
        server.send(VIDEO,b'image');assert wait_for(client_events,'video')==b'image'
        server.send(AUDIO,b'\0\1');assert wait_for(client_events,'audio')==b'\0\1'
        client.send(AUDIO,b'\2\3');assert wait_for(server_events,'audio')==b'\2\3'
        server.close();wait_for(client_events,'disconnected')
        assert not client.connected
    finally:
        server.close();client.close()
        server.thread.join(3);client.thread.join(3)


def test_wrong_pairing_code_never_connects():
    events=queue.Queue();number=port()
    server=IntercomLink('controller','',number,'correct-key',lambda *e:events.put(e))
    client=IntercomLink('reception','127.0.0.1',number,'wrong-key',lambda *e:None)
    try:
        server.start();wait_for(events,'status');client.start()
        wait_for(events,'disconnected')
        assert not server.connected and not client.connected
    finally:
        server.close();client.close()
        server.thread.join(3);client.thread.join(3)


def test_audio_conversion_stereo_float_to_wire_and_back():
    from PySide6.QtMultimedia import QAudioFormat
    from accesscontrol.intercom_audio import to_wire,from_wire
    fmt=QAudioFormat();fmt.setSampleRate(44100);fmt.setChannelCount(2);fmt.setSampleFormat(QAudioFormat.Float)
    samples=np.full((882,2),.25,dtype='<f4')
    wire=to_wire(samples.tobytes(),fmt)
    assert len(wire)==1920
    assert np.all(np.frombuffer(wire,dtype='<i2')==8192)
    restored=from_wire(wire,fmt)
    assert len(restored)==samples.nbytes
    assert np.allclose(np.frombuffer(restored,dtype='<f4'),.25)
