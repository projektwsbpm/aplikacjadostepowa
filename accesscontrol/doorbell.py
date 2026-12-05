"""One-shot remote doorbell events, tied to the selected reception session."""
import hashlib
import json
import struct
import uuid
from pathlib import Path

MAX_SOUND_BYTES=16_000_000


def reception_selected(operators,operator):
    return any(row['id']==operator and row.get('role_name')=='Reception' for row in operators)


def pack_bell(session,sound):
    if len(sound)>MAX_SOUND_BYTES:
        raise ValueError('Plik dzwonka jest za duży do transmisji LAN (maks. 16 MB).')
    header=json.dumps({'session':session,'id':uuid.uuid4().hex}).encode('utf-8')
    return struct.pack('!I',len(header))+header+sound


def unpack_bell(payload):
    if len(payload)<4:raise ValueError('Nieprawidłowy dzwonek.')
    length=struct.unpack_from('!I',payload)[0]
    if length>2048 or len(payload)<4+length:raise ValueError('Nieprawidłowy dzwonek.')
    header=json.loads(payload[4:4+length])
    sound=payload[4+length:]
    if not isinstance(header,dict) or not isinstance(header.get('session'),str) or not isinstance(header.get('id'),str):
        raise ValueError('Nieprawidłowy dzwonek.')
    if len(sound)>MAX_SOUND_BYTES:raise ValueError('Dzwonek przekracza limit rozmiaru.')
    return header,sound


class RemoteBell:
    def __init__(self):
        self.seen=set()
        self.playing=False

    def receive(self,payload,session,enabled,directory):
        if not enabled:return False
        header,sound=unpack_bell(payload)
        if header['session']!=session or header['id'] in self.seen:return False
        from .sounds import validate_sound,play_sound
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        path=directory/(hashlib.sha256(sound).hexdigest()+'.wav')
        if not path.exists():path.write_bytes(sound)
        try:validate_sound(path)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        play_sound(path)
        self.playing=True
        # Remember only a bounded window; transport itself does not replay events.
        if len(self.seen)>=256:self.seen.clear()
        self.seen.add(header['id'])
        for old in directory.glob('*.wav'):
            if old!=path:
                try:old.unlink()
                except OSError:pass
        return True

    def stop(self):
        if self.playing:
            try:
                import winsound
                winsound.PlaySound(None,0)
            except (ImportError,RuntimeError):pass
        self.playing=False
