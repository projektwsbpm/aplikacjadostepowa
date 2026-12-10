"""Durable controller-local PIN throttle; no PIN or biometric data is stored."""
import json
import math
import os
import time
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken


class PinGuardStore:
    def __init__(self,root,identity,cipher=None):
        self.root=Path(root)
        self.path=self.root/'state.enc'
        self.identity=identity
        self.cipher=cipher

    def _ready(self):
        if self.cipher is not None: return
        import keyring
        service='FaceAccessControl.PIN-guard'
        key=keyring.get_password(service,self.identity)
        if not key:
            if self.path.exists(): raise OSError('Missing PIN guard encryption key')
            key=Fernet.generate_key().decode('ascii')
            keyring.set_password(service,self.identity,key)
        self.cipher=Fernet(key.encode('ascii'))

    def read(self):
        try:
            self._ready()
            if not self.path.exists():
                return {'failures':[],'blocked_until':0.0,'last_seen':0.0}
            envelope=json.loads(self.cipher.decrypt(self.path.read_bytes()))
            if envelope['identity']!=self.identity: raise ValueError('Wrong controller')
            data=envelope['state']
            if not isinstance(data['failures'],list) or not all(type(v) in (float,int) and math.isfinite(v) and v>=0 for v in [*data['failures'],data['blocked_until'],data['last_seen']]):
                raise ValueError('Invalid state')
            return data
        except Exception as exc:
            raise OSError('Cannot read encrypted PIN throttle') from exc

    def write(self,state):
        try:
            self._ready()
            self.root.mkdir(parents=True,exist_ok=True)
            token=self.cipher.encrypt(json.dumps({'identity':self.identity,'state':state},separators=(',',':')).encode())
            temporary=self.path.with_suffix('.tmp')
            try:
                with temporary.open('wb') as stream:
                    stream.write(token);stream.flush();os.fsync(stream.fileno())
                os.replace(temporary,self.path)
            finally:
                temporary.unlink(missing_ok=True)
        except Exception as exc:
            raise OSError('Cannot persist encrypted PIN throttle') from exc


class PinGuard:
    """Caller serializes check/failure with the controller's existing RLock."""
    def __init__(self,store,clock=time.time):
        self.store=store
        self.clock=clock

    def _state(self):
        state=self.store.read()
        now=max(float(self.clock()),state['last_seen'])
        return state,now

    def blocked(self):
        state,now=self._state()
        if state['blocked_until']>now:
            return True
        # Verify durable state is writable before any PIN verification can grant access.
        if state['blocked_until']:
            state['blocked_until']=0.0
            state['failures']=[]
        state['last_seen']=now
        self.store.write(state)
        return False

    def failure(self,limit,window,block_seconds):
        state,now=self._state()
        if state['blocked_until']>now:
            return 0,False
        if state['blocked_until']:
            state['blocked_until']=0.0
            state['failures']=[]
        failures=[v for v in state['failures'] if v>now-window]
        failures.append(now)
        count=len(failures)
        triggered=count>=limit
        state.update(failures=[] if triggered else failures,
                     blocked_until=now+block_seconds if triggered else 0.0,last_seen=now)
        self.store.write(state)
        return count,triggered
