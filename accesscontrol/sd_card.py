"""Encrypted virtual SD. The key stays in the OS vault, never on the card."""
import json
import os
import shutil
import threading
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken


class CardError(OSError):
    pass


class CardFull(CardError):
    pass


class VirtualSD:
    def __init__(self, root, identity, capacity=64*1024*1024, key=None):
        self.root=Path(root)
        self.identity=identity
        self.capacity=int(capacity)
        self.failed=False
        self.full=False
        self.lock=threading.RLock()
        self.cipher=Fernet(key) if key else None
        self.last_cleaned=0

    def _ready(self):
        if self.failed:
            raise CardError('Karta SD niedostępna (symulacja).')
        try:
            if self.cipher is None:
                import keyring
                key=keyring.get_password('FaceAccessControl.SD',self.identity)
                if not key:
                    if self.root.exists() and any(self.root.rglob('*.enc')):
                        raise CardError('Brak klucza do istniejącej karty SD. Nie nadpisano danych.')
                    key=Fernet.generate_key().decode('ascii')
                    keyring.set_password('FaceAccessControl.SD',self.identity,key)
                self.cipher=Fernet(key.encode('ascii'))
            for name in ('users','access_log'):
                (self.root/name).mkdir(parents=True,exist_ok=True)
        except CardError:
            raise
        except Exception as exc:
            raise CardError('Nie można otworzyć karty SD lub klucza szyfrowania.') from exc

    def used(self):
        return sum(p.stat().st_size for p in self.root.rglob('*') if p.is_file()) if self.root.exists() else 0

    def status(self):
        with self.lock:
            self._ready()
            used=self.capacity if self.full else self.used()
            free=shutil.disk_usage(self.root).free
            return {'used':used,'capacity':self.capacity,'percent':min(100,100*used/self.capacity),
                    'free':min(max(0,self.capacity-used),free)}

    def _decode(self, path):
        try:
            payload=json.loads(self.cipher.decrypt(path.read_bytes()))
            if payload['identity']!=self.identity:
                raise CardError('Karta SD należy do innej bazy danych.')
            return payload['data']
        except (InvalidToken,KeyError,ValueError) as exc:
            raise CardError('Uszkodzony lub nieprawidłowo zaszyfrowany plik karty SD.') from exc

    def cleanup(self, needed=0):
        """Never remove credentials or records that SQL has not acknowledged."""
        with self.lock:
            self._ready()
            self.last_cleaned=0
            if self.full or self.used()+needed<self.capacity*0.9:
                return 0
            for path in sorted((self.root/'access_log').glob('*.enc'),key=lambda p:p.stat().st_mtime):
                record=self._decode(path)
                if record.get('synced'):
                    path.unlink()
                    self.last_cleaned+=1
                if self.used()+needed<self.capacity*0.9:
                    break
            return self.last_cleaned

    def _write(self, path, data):
        self._ready()
        token=self.cipher.encrypt(json.dumps({'identity':self.identity,'data':data},ensure_ascii=False,
            default=lambda x:x.isoformat(),separators=(',',':')).encode('utf-8'))
        # Atomic replacement needs room for the temporary ciphertext too.
        self.cleanup(len(token))
        if self.full or self.used()+len(token)>self.capacity or shutil.disk_usage(self.root).free<len(token)+4096:
            raise CardFull('Karta SD pełna — brak miejsca na bezpieczny zapis.')
        temporary=path.with_suffix('.tmp')
        try:
            with temporary.open('wb') as stream:
                stream.write(token);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,path)
        finally:
            temporary.unlink(missing_ok=True)

    def save_users(self, snapshot):
        with self.lock:
            self._write(self.root/'users'/'users.enc',snapshot)

    def load_users(self):
        with self.lock:
            self._ready()
            path=self.root/'users'/'users.enc'
            if not path.exists():
                raise CardError('Brak zsynchronizowanej kopii użytkowników na karcie SD.')
            return self._decode(path)

    def write_record(self, record, synced=False):
        import uuid
        filename=str(uuid.UUID(record['id']))+'.enc'
        with self.lock:
            self._write(self.root/'access_log'/filename,dict(record,synced=synced))

    def records(self, pending_only=False):
        with self.lock:
            self._ready()
            data=[self._decode(p) for p in sorted((self.root/'access_log').glob('*.enc'))]
            return [r for r in data if not pending_only or not r.get('synced')]

    def acknowledge(self, record):
        with self.lock:
            self._ready()
            path=self.root/'access_log'/(record['id']+'.enc')
            if path.exists():
                # Retain acknowledged logs until the 90% cleanup threshold.
                try:
                    self.write_record(record,synced=True)
                except CardError:
                    # No rewrite space: SQL has already committed this UUID.
                    path.unlink(missing_ok=True)

    def check_write(self):
        with self.lock:
            self._ready()
            if self.full:
                raise CardFull('Karta SD pełna (symulacja).')
            path=self.root/'access_log'/'probe.tmp'
            try:
                with path.open('wb') as stream:
                    stream.write(b'probe');stream.flush();os.fsync(stream.fileno())
            finally:
                path.unlink(missing_ok=True)
            self.cleanup()
            return self.status()
