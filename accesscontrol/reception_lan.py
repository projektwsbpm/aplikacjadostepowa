"""Connect the local demo controller to a second Windows reception station."""
import time
import uuid
from pathlib import Path
from .config import APP_DIR
from .doorbell import RemoteBell,reception_selected,pack_bell
from PySide6 import QtCore as C,QtGui as G
from .intercom_link import IntercomLink,AUDIO,VIDEO,BELL
from .intercom_audio import IntercomAudio
from .resilient import ResilientDatabase


class ReceptionLAN(C.QObject):
    incoming=C.Signal(str,str,object)

    def __init__(self,window):
        super().__init__(window)
        self.window=window
        self.link=None
        self.mode='off'
        self.epoch=''
        self.peer_operator=None
        self.peer_bell_session=None
        self.remote=dict(enabled=False,call=None)
        self.remote_at=0
        self.last_push=self.last_subscribe=0
        self.awaiting=0
        self.audio_failed=None
        self.bell_session=uuid.uuid4().hex
        self.remote_bell=RemoteBell()
        self.audio=IntercomAudio(self.send_audio,self)
        self.incoming.connect(self.receive)

    def start(self,mode,host,port,token):
        self.stop()
        self.mode=mode
        self.audio.echo_guard.enabled=bool(self.window.config.get('intercom_echo_guard',True))
        # Different release times break simultaneous-talk ties in favour of reception.
        self.audio.echo_guard.tail_seconds=.2 if mode=='reception' else .4
        if mode=='off': return
        self.epoch=uuid.uuid4().hex
        epoch=self.epoch
        def notify(kind,value):
            if epoch!=self.epoch:
                return
            try:
                self.incoming.emit(epoch,kind,value)
            except RuntimeError as exc:
                if 'deleted' not in str(exc).lower():
                    raise
        self.link=IntercomLink(mode,host,port,token,notify)
        self.link.start()

    def stop(self):
        self.remote_bell.stop()
        self.bell_session=uuid.uuid4().hex
        self.peer_bell_session=None
        self.epoch=''
        self.audio.stop()
        if self.link: self.link.close()
        self.link=None
        self.mode='off'
        self.peer_operator=None
        self.remote=dict(enabled=False,call=None)
        self.awaiting=0

    def state(self):
        if self.mode=='reception':
            if self.link and self.link.connected and time.monotonic()-self.remote_at<4:
                return self.remote
            return dict(enabled=False,call=None)
        db=self.window.db
        return db.reception_state() if isinstance(db,ResilientDatabase) else dict(enabled=False,call=None)

    def command(self,value):
        return self.link.command(value) if self.link else False

    def operator_changed(self):
        self.remote_bell.stop()
        self.bell_session=uuid.uuid4().hex
        self.last_subscribe=0

    def forward_bell(self,path,session):
        # Capture role/session at button press; never replay a bell after reconnect.
        if self.mode!='controller' or not self.link or not self.link.connected or not session:
            return
        if session!=self.peer_bell_session:return
        from .sounds import validate_sound
        from .doorbell import MAX_SOUND_BYTES
        source=Path(validate_sound(path))
        if source.stat().st_size>MAX_SOUND_BYTES:
            raise ValueError('Zdalny dzwonek: plik WAV przekracza limit 16 MB.')
        if not self.link.send(BELL,pack_bell(session,source.read_bytes())):
            raise ValueError('Zdalny dzwonek: połączenie jest zajęte lub niedostępne.')

    def send_audio(self,data):
        if self.link: self.link.send(AUDIO,data)

    def stop_call_audio(self):
        db=self.window.db
        if self.mode=='controller' and isinstance(db,ResilientDatabase) and db.reception_call:
            db.reception_call['intercom']=False
        self.audio.stop()

    def receive(self,epoch,kind,value):
        if epoch!=self.epoch: return
        w=self.window
        if kind=='status':
            w.lan_status.setText(value)
        elif kind=='connected':
            w.lan_status.setText('Połączono z recepcją' if self.mode=='controller' else 'Połączono z manipulatorem')
            self.peer_operator=None
            self.peer_bell_session=None
            self.bell_session=uuid.uuid4().hex
            self.last_subscribe=0
            self.audio_failed=None
        elif kind=='disconnected':
            self.remote_bell.stop()
            self.peer_bell_session=None
            self.bell_session=uuid.uuid4().hex
            self.peer_operator=None
            self.remote=dict(enabled=False,call=None)
            self.stop_call_audio()
            self.awaiting=0
        elif kind=='bell' and self.mode=='reception':
            enabled=reception_selected(w.operator_list,w.operator) and 'reception.control' in w.permissions
            try:self.remote_bell.receive(value,self.bell_session,enabled,APP_DIR/'doorbell_cache')
            except Exception as exc:w.log('Nie udało się odtworzyć zdalnego dzwonka: '+str(exc),'error')
        elif kind=='audio':
            if self.audio.active: self.audio.receive(value)
        elif kind=='video' and self.mode=='reception':
            if getattr(w,'active_reception_link',None) is not self:
                return
            if 'reception.control' not in w.permissions or not self.state().get('call'): return
            image=G.QImage.fromData(value,'JPEG')
            if not image.isNull():
                preview=w.reception_view.preview.frames[0][1]
                preview.setPixmap(G.QPixmap.fromImage(image.mirrored(True,False)).scaled(preview.size(),C.Qt.KeepAspectRatio,C.Qt.SmoothTransformation))
                w.reception_view.preview.frames[0][0].setText('Kamera przy wejściu — transmisja LAN')
        elif kind=='command':
            self.handle_command(value)

    def handle_command(self,message):
        w=self.window
        kind=message.get('type')
        if kind=='state' and self.mode=='reception':
            self.remote=dict(enabled=bool(message.get('enabled')),call=message.get('call'))
            self.remote_at=time.monotonic()
        elif kind=='subscribe' and self.mode=='controller':
            op=message.get('operator')
            db=w.db
            if not isinstance(op,int) or not isinstance(db,ResilientDatabase):
                self.peer_operator=None
                self.peer_bell_session=None
                self.stop_call_audio()
                return
            epoch=self.epoch
            def work():
                allowed='reception.control' in db.permissions(op)
                return allowed,allowed and reception_selected(db.operators(),op)
            def done(result):
                if self.epoch!=epoch:return
                allowed,is_reception=result
                self.peer_operator=op if allowed else None
                token=message.get('bell_session')
                self.peer_bell_session=token if is_reception and isinstance(token,str) else None
                if not allowed:self.stop_call_audio()
            w.run(work,done,exclusive=False)
        elif kind=='action' and self.mode=='controller':
            if message.get('operator')!=self.peer_operator or self.peer_operator is None or w.busy:
                self.command({'type':'result','error':'Recepcja niedostępna lub trwa inna operacja.'})
                return
            db=w.db
            if not isinstance(db,ResilientDatabase):return
            op=self.peer_operator
            action,call_id=message.get('action'),message.get('call_id')
            if action=='intercom':
                # Acknowledge the real-time part before the SQL audit/refresh
                # completes; the reception station can open its audio path.
                self.command({'type':'result','action':'intercom','pending':True})
            epoch=self.epoch
            def work():
                try:return dict(action=db.reception_action(op,call_id,action))
                except Exception as exc:return dict(error=str(exc))
            def done(result):
                if self.epoch!=epoch:return
                self.command(dict(type='result',**result))
                if result.get('action')=='open':
                    w.display('Drzwi otwarte\nprzez recepcję (symulacja)','#4ade80')
                    w.reset_timer.start(int(w.settings['message_display_seconds']*1000))
                elif result.get('action')=='intercom':
                    # Publish the changed call state immediately; waiting for
                    # the regular 200 ms pump must not make audio feel delayed.
                    state=w.db.reception_state()
                    self.command(dict(type='state',**state))
                elif result.get('action')=='end':
                    self.command(dict(type='state',enabled=True,call=None))
                self.last_push=0
            w.run(work,done)
        elif kind=='result' and self.mode=='reception':
            self.awaiting=0
            if message.get('error'):
                if self.remote.get('call'):
                    self.remote=dict(self.remote,call=dict(self.remote['call'],intercom=False))
                self.audio.stop()
                w.log('Recepcja: '+message['error'],'error')
                w.reception_view.status.setText(message['error'])
            elif message.get('action')=='security':
                w.log('Wezwano ochronę — powiadomienie symulowane.','info')
            elif message.get('action')=='open':
                w.log('Otwarto drzwi do Recepcji — symulacja.','success')
            elif message.get('action')=='end':
                w.log('Zakończono rozmowę z wejściem. Drzwi pozostały zamknięte.','info')
            elif message.get('action')=='intercom':
                call=self.remote.get('call')
                if call:
                    self.remote=dict(self.remote,call=dict(call,intercom=True))
                    self.remote_at=time.monotonic()
        elif kind=='audio_failed':
            self.stop_call_audio()
            w.log('Interkom: '+str(message.get('error','Błąd audio')),'error')

    def action(self,action):
        state=self.state()
        if self.mode!='reception' or not state.get('call') or self.awaiting:return False
        if action=='intercom':
            # Start the local audio path immediately. The controller still
            # authorizes and records the action in the background, so a slow
            # SQL refresh cannot add seconds to the conversation start.
            self.remote=dict(self.remote,call=dict(state['call'],intercom=True))
            self.remote_at=time.monotonic()
        sent=self.command({'type':'action','operator':self.window.operator,
                           'call_id':state['call']['id'],'action':action})
        if sent:self.awaiting=time.monotonic()+5
        elif action=='intercom':
            self.remote=dict(self.remote,call=dict(state['call'],intercom=False))
        return sent

    def pump(self):
        now=time.monotonic()
        w=self.window
        if self.awaiting and now>self.awaiting:
            self.awaiting=0
            w.log('Recepcja: brak potwierdzenia czynności z manipulatora.','error')
        if not self.link or not self.link.connected:
            self.audio.stop()
            return
        if self.mode=='reception' and now-self.last_subscribe>2:
            self.command({'type':'subscribe','operator':w.operator if 'reception.control' in w.permissions else None,
                          'bell_session':self.bell_session if reception_selected(w.operator_list,w.operator) else None})
            self.last_subscribe=now
        state=self.state()
        call=state.get('call')
        permitted=self.peer_operator is not None if self.mode=='controller' else 'reception.control' in w.permissions
        if self.mode=='controller' and now-self.last_push>.2:
            self.last_push=now
            self.command(dict(type='state',**(state if permitted else dict(enabled=False,call=None))))
            if permitted and call and w.service:
                frames=w.service.snapshots(w.settings,copy_frame=False)
                frame=next((s['frame'] for s in frames if s['frame'] is not None),None)
                if frame is not None:
                    import cv2
                    height,width=frame.shape[:2]
                    resized=cv2.resize(frame,(640,max(1,int(height*640/width))))
                    ok,jpeg=cv2.imencode('.jpg',resized,[cv2.IMWRITE_JPEG_QUALITY,65])
                    if ok:self.link.send(VIDEO,jpeg.tobytes())
        talking=permitted and call and call.get('intercom')
        if talking and not self.audio.active and self.audio_failed!=call['id']:
            try:self.audio.start()
            except Exception as exc:
                self.audio_failed=call['id']
                self.command({'type':'audio_failed','error':str(exc)})
                self.stop_call_audio()
                w.log('Interkom: '+str(exc),'error')
        elif not talking:
            self.audio.stop()
            self.audio_failed=None
