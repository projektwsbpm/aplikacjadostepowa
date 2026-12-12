"""Connect the local demo controller to a second Windows reception station."""
import time
import uuid
from pathlib import Path
from .config import APP_DIR
from .doorbell import RemoteBell,reception_selected,pack_bell
from PySide6 import QtCore as C,QtGui as G
from .intercom_link import IntercomLink,VIDEO,BELL
from .intercom_rtc import RtcCall
from .resilient import ResilientDatabase


class ReceptionLAN(C.QObject):
    incoming=C.Signal(str,str,object)
    audio_event=C.Signal(object,str,str)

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
        self.audio=None
        self.audio_id=None
        self.local_audio_ready=False
        self.peer_audio_ready=False
        self.controller_notice = ('', 0)
        self.audio_event.connect(self.on_audio_event)
        self.incoming.connect(self.receive)

    def start(self,mode,host,port,token):
        self.stop()
        self.mode=mode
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
        self.controller_notice = ('', 0)
        self.close_audio()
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

    def show_controller_notice(self, message):
        if self.mode == 'controller':
            seconds = self.window.settings['message_display_seconds']
            self.controller_notice = (message, time.monotonic() + seconds)

    def controller_status(self):
        if self.mode != 'controller':
            return ''
        state = self.state()
        call = state['call']
        if call and call.get('intercom') and self.audio_id == call['id']:
            return 'Połączono z recepcją' if self.audio_ready(call['id']) else 'Łączenie z recepcją…'
        message, expires = self.controller_notice
        if time.monotonic() < expires:
            return message
        if call and not call.get('intercom'):
            return 'Oczekiwanie na recepcję…'
        return ''

    def audio_ready(self, call_id):
        return self.audio_id == call_id and self.local_audio_ready and self.peer_audio_ready

    def close_audio(self):
        audio, self.audio = self.audio, None
        self.audio_id = None
        self.local_audio_ready = self.peer_audio_ready = False
        if audio:
            audio.stop()

    def start_audio(self, call_id):
        self.close_audio()
        audio = RtcCall(
            lambda kind, sdp: self.audio_event.emit(audio, kind, sdp),
            lambda error: self.audio_event.emit(audio, 'failed', error),
            initiator=self.mode=='controller',
            echo_enabled=bool(self.window.config.get('intercom_echo_guard',True)),
        )
        self.audio = audio
        self.audio_id = call_id
        audio.start()

    def on_audio_event(self, audio, kind, value):
        if self.audio is not audio:
            return
        if kind == 'rtc_offer':
            call = self.state().get('call')
            if not call or call['id'] != self.audio_id or not call.get('intercom') or self.peer_operator is None:
                self.close_audio()
                return
            # Publish the authorized state before sending the offer on the same TCP link.
            self.command(dict(type='state', **self.state()))
        if kind == 'rtc_audio_ready':
            self.local_audio_ready = True
        if kind != 'failed' and self.command(dict(type=kind, call_id=self.audio_id, sdp=value)):
            return
        error = value if kind=='failed' else 'Nie udało się przesłać sygnalizacji WebRTC.'
        self.audio_failed = self.audio_id
        self.command(dict(type='audio_failed', call_id=self.audio_id, error=error))
        self.stop_call_audio()
        self.show_controller_notice('Błąd połączenia głosowego')
        self.window.log('Interkom: '+error,'error')

    def reception_permission_lost(self):
        if self.audio is not None:
            self.show_controller_notice('Recepcja niedostępna')
        self.stop_call_audio()

    def stop_call_audio(self):
        db=self.window.db
        if self.mode=='controller' and isinstance(db,ResilientDatabase) and db.reception_call:
            db.reception_call['intercom']=False
        if self.mode=='reception' and self.remote.get('call'):
            self.remote=dict(self.remote,call=dict(self.remote['call'],intercom=False))
        self.close_audio()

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
            if self.audio is not None:
                self.show_controller_notice('Utracono połączenie z recepcją')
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
        elif kind=='video' and self.mode=='reception':
            if 'reception.control' not in w.permissions or not self.state().get('call'): return
            if getattr(w,'active_reception_link',None) is self:
                view=w.reception_view.preview
            elif getattr(w,'waiting_reception_link',None) is self:
                view=w.reception_view.waiting_preview
            else:
                return
            image=G.QImage.fromData(value,'JPEG')
            if not image.isNull():
                preview=view.frames[0][1]
                preview.setPixmap(G.QPixmap.fromImage(image.mirrored(True,False)).scaled(preview.size(),C.Qt.KeepAspectRatio,C.Qt.SmoothTransformation))
                view.frames[0][0].setText('Kamera przy wejściu — transmisja LAN')
        elif kind=='command':
            self.handle_command(value)

    def handle_command(self,message):
        w=self.window
        kind=message.get('type')
        if kind == 'rtc_audio_ready':
            if self.audio is not None and self.audio_id == message.get('call_id'):
                self.peer_audio_ready = True
        elif kind in ('rtc_offer','rtc_answer'):
            call = self.state().get('call')
            if not call or not call.get('intercom') or call['id'] != message.get('call_id'):
                return
            if kind=='rtc_offer' and self.mode=='reception' and 'reception.control' in w.permissions:
                if self.audio_id != call['id'] and self.audio_failed != call['id']:
                    self.start_audio(call['id'])
                if self.audio_id == call['id']:
                    self.audio.receive(message)
            elif kind=='rtc_answer' and self.mode=='controller' and self.peer_operator is not None:
                if self.audio_id == call['id']:
                    self.audio.receive(message)
        elif kind=='state' and self.mode=='reception':
            self.remote=dict(enabled=bool(message.get('enabled')),call=message.get('call'))
            self.remote_at=time.monotonic()
        elif kind=='subscribe' and self.mode=='controller':
            op=message.get('operator')
            db=w.db
            if not isinstance(op,int) or not isinstance(db,ResilientDatabase):
                self.peer_operator=None
                self.peer_bell_session=None
                self.reception_permission_lost()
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
                if not allowed:self.reception_permission_lost()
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
                    self.close_audio()
                    self.controller_notice = ('', 0)
                    w.display('Drzwi otwarte\nprzez recepcję (symulacja)','#4ade80')
                    w.reset_timer.start(int(w.settings['message_display_seconds']*1000))
                elif result.get('action')=='intercom':
                    # Publish the changed call state immediately; waiting for
                    # the regular 200 ms pump must not make audio feel delayed.
                    state=w.db.reception_state()
                    self.command(dict(type='state',**state))
                    call = state.get('call')
                    if call and call.get('intercom') and self.audio_id != call['id']:
                        self.start_audio(call['id'])
                elif result.get('action') in ('end','security'):
                    self.close_audio()
                    self.show_controller_notice('Rozmowa zakończona')
                    self.command(dict(type='state',enabled=True,call=None))
                self.last_push=0
            w.run(work,done)
        elif kind=='result' and self.mode=='reception':
            self.awaiting=0
            if message.get('error'):
                if self.remote.get('call'):
                    self.remote=dict(self.remote,call=dict(self.remote['call'],intercom=False))
                self.close_audio()
                w.log('Recepcja: '+message['error'],'error')
                w.reception_view.status.setText(message['error'])
            elif message.get('action') in ('end','security'):
                self.remote = dict(self.remote, call=None)
                self.close_audio()
                if message['action']=='security':
                    w.log('Wezwano ochronę i zakończono rozmowę — powiadomienie symulowane.','info')
                else:
                    w.log('Zakończono rozmowę z wejściem. Drzwi pozostały zamknięte.','info')
            elif message.get('action')=='open':
                w.log('Otwarto drzwi do Recepcji — symulacja.','success')
            elif message.get('action')=='intercom':
                call=self.remote.get('call')
                if call:
                    self.remote=dict(self.remote,call=dict(call,intercom=True))
                    self.remote_at=time.monotonic()
        elif kind=='audio_failed':
            call = self.state().get('call')
            if call and call['id'] == message.get('call_id'):
                self.audio_failed = call['id']
                self.stop_call_audio()
                self.show_controller_notice('Błąd połączenia głosowego')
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
            if self.audio is not None:
                self.show_controller_notice('Utracono połączenie z recepcją')
            self.close_audio()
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
        if not talking:
            if self.audio is not None and not state['enabled']:
                self.show_controller_notice('Recepcja niedostępna')
            self.close_audio()
            self.audio_failed=None
        elif self.mode=='controller' and self.audio_id!=call['id'] and self.audio_failed!=call['id']:
            self.start_audio(call['id'])
        elif self.audio_id is not None and self.audio_id!=call['id']:
            self.close_audio()
