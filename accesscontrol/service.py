"""Application workflow with durable entry attempts and explicit failure modes."""
import threading
import time
from .cameras import Camera, FaceEngine, quality_suspicion
from .rules import Decision, decide_face


class AccessService:
    def __init__(self, db, config):
        self.db=db
        self.config=config
        self.cameras=[]
        self.engine=None
        self.cancel=threading.Event()
        self.active_attempt=None
        self.pending=None
        self.last_states={}
        self.last_quality={}

    def start_cameras(self, devices):
        self.stop_cameras()
        self.cameras=[Camera(device) for device in devices]
        self.last_states={}

    def stop_cameras(self):
        for camera in self.cameras:
            camera.stop()
        self.cameras=[]

    def load_models(self):
        self.engine=FaceEngine(self.config['detector_path'],self.config['recognizer_path'])
        return self.engine.identifier

    def snapshots(self,settings):
        return [c.snapshot(settings['camera_failure_timeout_seconds']) for c in self.cameras]

    def pin_only(self,settings):
        states=self.snapshots(settings)
        return len(states)==2 and all(s['state']=='unavailable' for s in states)

    def scan(self):
        self.cancel.clear()
        revision,settings=self.db.settings()
        expected=1 if self.config.get('single_camera_test',False) else 2
        if len(self.cameras)!=expected:
            raise ValueError('Uruchom wybrane kamery w zakładce Konfiguracja.')
        method='pin' if self.pin_only(settings) else 'face'
        aid=self.db.start_attempt(method,revision)
        self.active_attempt=aid
        try:
            if method=='pin':
                self.pending=dict(aid=aid,settings=settings,method=method,expires=time.monotonic()+settings['pin_timeout_seconds'])
                return dict(outcome='pending',reason='both_cameras_unavailable')
            if self.engine is None:
                self.load_models()
            templates=self.db.templates(self.engine.identifier)
            if not templates:
                raise ValueError('Enroll at least one face for the current recognition model.')
            deadline=time.monotonic()+settings['scan_timeout_seconds']
            observations=[]
            seen={}
            while time.monotonic()<deadline and not self.cancel.is_set():
                snapshots=self.snapshots(settings)
                observations=[]
                for snapshot in snapshots:
                    frame=snapshot['frame']
                    if frame is not None:
                        obs=self.engine.observe(frame,snapshot['device']['id'],templates)
                        observations.append(obs)
                        seen[snapshot['device']['id']]=obs
                if any(o['result'] in ('face','multiple_faces') for o in observations):
                    break
                self.cancel.wait(0.15)
            if self.cancel.is_set():
                decision=Decision('retry','cancelled')
            else:
                decision=decide_face(observations,settings)
            outcome,reason=self.db.finish_attempt(aid,decision,observations or list(seen.values()))
            if outcome=='pending':
                self.pending=dict(aid=aid,settings=settings,method='face_pin',expires=time.monotonic()+settings['pin_timeout_seconds'])
            return dict(outcome=outcome,reason=reason)
        except Exception:
            try:
                self.db.finish_attempt(aid,Decision('error','scan_failed'))
            except Exception:
                pass
            raise
        finally:
            self.active_attempt=None

    def submit_pin(self,pin):
        pending=self.pending
        if not pending:
            raise ValueError('Start a new entry attempt.')
        if time.monotonic()>pending['expires']:
            self.cancel_pending('pin_timeout')
            return dict(outcome='denied',reason='pin_timeout')
        if pending['method']=='pin' and not self.pin_only(pending['settings']):
            self.cancel_pending('cameras_recovered')
            return dict(outcome='retry',reason='cameras_recovered')
        outcome,reason=self.db.submit_pin(pending['aid'],pin,pending['settings'])
        self.pending=None
        return dict(outcome=outcome,reason=reason)

    def cancel_pending(self,reason='cancelled'):
        if self.pending:
            self.db.finish_attempt(self.pending['aid'],Decision('retry',reason))
            self.pending=None

    def enroll(self,operator,user,camera_id):
        if self.engine is None:
            self.load_models()
        _,settings=self.db.settings()
        snapshot=next((s for s in self.snapshots(settings) if s['device']['id']==camera_id),None)
        if not snapshot or snapshot['frame'] is None:
            raise ValueError('Selected camera has no fresh image.')
        count,embedding=self.engine.extract(snapshot['frame'])
        if count!=1:
            raise ValueError('Enrollment requires exactly one visible face.')
        self.db.enroll(operator,user,self.engine.identifier,embedding)

    def camera_changes(self,settings):
        changes=[]
        for snapshot in self.snapshots(settings):
            cid=snapshot['device']['id']
            state=snapshot['state']
            if self.last_states.get(cid)!=state:
                self.last_states[cid]=state
                recipients=('service',) if state=='unavailable' else ()
                changes.append((cid,'camera_'+state,{'camera':snapshot['device']['name'],'detail':snapshot['error']},recipients))
            frame=snapshot['frame']
            if frame is not None and quality_suspicion(frame) and time.monotonic()-self.last_quality.get(cid,0)>60:
                self.last_quality[cid]=time.monotonic()
                changes.append((cid,'camera_quality_suspected',{'reason':'Low image detail; check lighting, focus and lens. This is a heuristic.'},('service','client')))
        return changes
