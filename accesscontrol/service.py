"""Application workflow with durable entry attempts and explicit failure modes."""
import threading
import time
from .config import model_directory
from .antispoof import AntiSpoofEngine, FrameGate, MODEL_NAME
from .cameras import Camera, FaceEngine, quality_suspicion
from .rules import Decision, decide_face
from .night_mode import ScanImageCheck
from .presentation import PresentationCheck, inspect_frame
from .enrollment_scan import analyze_enrollment_frame


class AccessService:
    def __init__(self, db, config):
        self.db=db
        self.config=config
        self.cameras=[]
        self.simulate_camera_failure=False
        self.engine=None
        self.antispoof=None
        self.cancel=threading.Event()
        self.active_attempt=None
        self.pending=None
        self.last_states={}
        self.last_quality={}

    def start_cameras(self, devices):
        existing={c.device['identifier']:c for c in self.cameras}
        cameras=[]
        for device in devices:
            camera=existing.pop(device['identifier'],None)
            if camera is None:
                camera=Camera(device)
            else:
                camera.configure(device.get('capture',{}))
            cameras.append(camera)
        for camera in existing.values():
            camera.stop()
        self.cameras=cameras
        if len(cameras)!=2:
            self.simulate_camera_failure=False
        self.last_states={}

    def stop_cameras(self):
        for camera in self.cameras:
            camera.stop()
        self.cameras=[]

    def load_models(self):
        directory=model_directory()
        engine=FaceEngine(directory/'face_detection_yunet_2023mar.onnx',directory/'face_recognition_sface_2021dec.onnx')
        antispoof=AntiSpoofEngine(model_directory()/MODEL_NAME)
        self.engine,self.antispoof=engine,antispoof
        return self.engine.identifier

    def snapshots(self,settings,*,copy_frame=True):
        if self.simulate_camera_failure and len(self.cameras)==2:
            return [dict(device=c.device,state='unavailable',frame=None,error='Symulacja awarii kamery')
                    for c in self.cameras]
        if copy_frame:
            return [c.snapshot(settings['camera_failure_timeout_seconds']) for c in self.cameras]
        return [c.snapshot(settings['camera_failure_timeout_seconds'],copy_frame=False) for c in self.cameras]

    def pin_only(self,settings):
        states=self.snapshots(settings)
        return len(states)==2 and all(s['state']=='unavailable' for s in states)

    def service_scan(self, operator, settings):
        if 'service.mode' not in self.db.permissions(operator):
            raise PermissionError('Brak uprawnienia do trybu serwisowego.')
        self.cancel.clear()
        if self.engine is None or self.antispoof is None:
            try:
                self.load_models()
            except Exception:
                results=[{'reason':'service_models_unavailable'}]
            else:
                results=[]
        else:
            results=[]
        if not results:
            snapshots=self.snapshots(settings)
            for index in range(2):
                if self.cancel.is_set():
                    return [{'reason':'cancelled'}]
                snapshot=snapshots[index] if index<len(snapshots) else None
                if snapshot is None:
                    results.append(dict(camera=f'Kamera {"AB"[index]}',reason='service_camera_not_configured'))
                    continue
                name=snapshot['device']['name']
                try:
                    reason=self.service_camera_error(snapshot,settings)
                except Exception:
                    reason='scan_failed'
                if reason:
                    results.append(dict(camera=name,reason=reason))
        for details in results or [{}]:
            try:
                self.db.record_event('service_scan_failed' if results else 'service_scan_passed',details,
                                     already_logged=True)
            except OSError:
                results.append({'reason':'service_log_unavailable'})
                break
        return results

    def service_camera_error(self,snapshot,settings):
        """Check camera transport/image health without running face recognition."""
        frame=snapshot['frame']
        if frame is None:
            return 'camera_scan_obscured' if snapshot.get('image_issue') else 'camera_unavailable'
        if snapshot.get('image_issue') in ('dark','dark_pending'):
            return 'camera_scan_obscured'
        if quality_suspicion(frame):
            return 'camera_quality_suspected'
        return None

    def scan(self, progress=None):
        if self.pending:
            self.cancel_pending('cancelled')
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
            if self.antispoof is None:
                self.antispoof=AntiSpoofEngine(model_directory()/MODEL_NAME)
            templates=self.db.templates(self.engine.identifier)
            if not templates:
                raise ValueError('Enroll at least one face for the current recognition model.')
            deadline=time.monotonic()+settings['scan_timeout_seconds']
            image_check=ScanImageCheck()
            extended=set()
            def check_images(snapshots):
                nonlocal deadline
                now=time.monotonic()
                for snapshot,kind in image_check.update(snapshots,now):
                    cid=snapshot['device']['id']
                    if kind=='camera_night_mode' and cid not in extended:
                        # Give this attempt its own five seconds, even if the camera
                        # was covered before entry or the configured scan is shorter.
                        deadline=max(deadline,now+5.25)
                        extended.add(cid)
                    recipients=('service',) if kind=='camera_scan_obscured' else ()
                    details={'camera':snapshot['device'].get('name',str(cid))}
                    self.db.camera_event(cid,kind,details,recipients)
                    if progress:
                        progress((kind,details,recipients))
            observations=[]
            seen={}
            timestamps={}
            gate=FrameGate()
            presentation=PresentationCheck()
            pad_stop_at=None
            border_rejected=False
            pad_rejected=False
            pad_seen=False
            pad_uncertain=False
            smile_challenge=False
            smile_seen=False
            uncertain_samples=0
            verified=False
            while time.monotonic()<deadline and not self.cancel.is_set():
                snapshots=self.snapshots(settings)
                check_images(snapshots)
                observations=[]
                for snapshot in snapshots:
                    frame=snapshot['frame']
                    cid=snapshot['device']['id']
                    stamp=snapshot.get('timestamp',0)
                    if frame is not None and stamp>timestamps.get(cid,0):
                        timestamps[cid]=stamp
                        obs=self.engine.observe(frame,cid,templates,settings)
                        inspection=presentation.update(obs,frame,stamp)
                        if inspection:
                            obs['presentation']=dict(camera_id=cid,**inspection)
                        if inspection.get('quality_issue'):
                            obs['result']=inspection['quality_issue']
                        if obs['result']=='face':
                            pad_seen=True
                            obs['antispoof']=self.antispoof.evaluate(frame,obs['box'],settings.get('antispoof_threshold',0.8))
                            pad_rejected |= obs['antispoof']['state']=='spoof'
                            pad_uncertain |= obs['antispoof']['state'] not in ('live','spoof')
                            if (obs['antispoof']['state'] not in ('live','spoof')
                                    and not inspection.get('quality_issue')
                                    and not inspection.get('border_detected')):
                                uncertain_samples += 1
                            if (obs['antispoof']['state'] not in ('live','spoof')
                                    and uncertain_samples >= 3 and progress and not smile_challenge
                                    and not inspection.get('quality_issue')
                                    and not inspection.get('border_detected')):
                                smile_challenge=True
                                deadline=max(deadline,time.monotonic()+3.0)
                                if progress: progress(('smile_challenge',{'camera':snapshot['device'].get('name','')},()))
                            if smile_challenge:
                                _,smile_width=analyze_enrollment_frame(frame,obs['box'])
                                if smile_width:
                                    smile_seen=True
                                    obs['smile_challenge']=True
                            # A confirmed physical border is a presentation
                            # attack signal even when PAD incorrectly says live.
                            border_rejected |= inspection.get('border_confirmed',False)
                            if obs['antispoof']['state']=='spoof' or (obs['antispoof']['state']!='live' and not progress):
                                if pad_stop_at is None:
                                    # Headless/service callers do not have a
                                    # UI challenge to complete.  Finish the
                                    # diagnostic quickly instead of repeatedly
                                    # evaluating the native PAD model while a
                                    # caller is waiting for one definitive
                                    # result.  The GUI path passes ``progress``
                                    # and keeps the longer smile challenge.
                                    pad_stop_at=time.monotonic()+(0.25 if not progress else 0.5)
                        gate_obs=obs
                        if smile_seen and obs.get('antispoof',{}).get('state') not in ('live','spoof'):
                            gate_obs=dict(obs,antispoof=dict(obs['antispoof'],state='live'))
                        obs['pad_verified']=gate.update(gate_obs,stamp)
                        observations.append(obs)
                        seen[cid]=obs
                    elif frame is not None and cid in seen:
                        observations.append(seen[cid])
                    elif frame is None:
                        gate.samples.pop(cid,None)
                        presentation.samples.pop(cid,None)
                faces=[o for o in observations if o['result']=='face']
                quality_block=any(o['result'] in ('face_too_close','face_blurred','camera_partially_blocked','face_partially_blocked') for o in observations)
                verified=bool(faces) and not quality_block and all(o['pad_verified'] for o in faces) and (not pad_uncertain or smile_seen)
                pad_finished=pad_stop_at is not None and time.monotonic()>=pad_stop_at
                if pad_finished or border_rejected or any(o['result']=='multiple_faces' for o in observations) or (verified and not pad_rejected and (not pad_uncertain or smile_seen)):
                    break
                if (snapshots and all(s['frame'] is None for s in snapshots)
                        and image_check.confirmed
                        and all(not s.get('image_issue') or s['device']['id'] in image_check.confirmed for s in snapshots)):
                    break
                self.cancel.wait(0.15)
            if self.cancel.is_set():
                decision=Decision('retry','cancelled')
            else:
                if time.monotonic()>=deadline:
                    verified=False
                if border_rejected:
                    decision=Decision('denied','presentation_border_suspected')
                elif pad_rejected:
                    decision=Decision('denied','spoof_suspected')
                elif any(o['result']=='multiple_faces' for o in observations):
                    decision=Decision('retry','multiple_faces')
                elif any(o['result']=='face_too_close' for o in observations):
                    decision=Decision('retry','face_too_close')
                elif any(o['result']=='face_blurred' for o in observations):
                    decision=Decision('retry','face_blurred')
                elif any(o['result']=='camera_partially_blocked' for o in observations):
                    decision=Decision('retry','camera_partially_blocked')
                elif any(o['result']=='face_partially_blocked' for o in observations):
                    decision=Decision('retry','face_partially_blocked')
                elif pad_uncertain and not smile_seen:
                    decision=Decision('retry','smile_required' if smile_challenge else 'antispoof_uncertain')
                else:
                    decision=decide_face(observations if verified else [],settings)
                if decision.reason=='no_usable_face':
                    current=self.snapshots(settings)
                    if current and all(s['frame'] is None for s in current):
                        # Confirm only after the scan-local five-second interval.
                        check_images(current)
                        reason=('camera_shutter_suspected' if image_check.confirmed else
                                'camera_image_blocked' if any(s.get('image_issue') for s in current) else 'camera_unavailable')
                        decision=Decision('retry',reason)
            outcome,reason=self.db.finish_attempt(aid,decision,observations or list(seen.values()))
            if outcome=='pending':
                self.pending=dict(aid=aid,settings=settings,method='face_pin',pad_verified=verified and (not pad_uncertain or smile_seen) and not pad_rejected,expires=time.monotonic()+settings['pin_timeout_seconds'])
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
        if pending['method']=='face_pin' and pending.get('pad_verified') is not True:
            self.cancel_pending('antispoof_uncertain')
            return dict(outcome='denied',reason='antispoof_uncertain')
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

    def enrollment_sample(self,camera_id,*,analyze=False):
        if self.engine is None:
            raise ValueError('Najpierw wczytaj modele rozpoznawania.')
        snapshot=next((c.snapshot() for c in self.cameras if c.device['id']==camera_id),None)
        if snapshot is None:
            raise ValueError('Wybrana kamera nie jest uruchomiona.')
        frame=snapshot['frame']
        sampled_at=time.monotonic()
        age=max(0,sampled_at-snapshot['timestamp']) if snapshot['timestamp'] else None
        name=snapshot['device']['name']
        count=None
        embedding=None
        boxes=[]
        quality=''
        quality_issue=None
        sharpness,smile_width=0.0,None
        if frame is None:
            issue=snapshot.get('image_issue')
            if issue in ('dark','dark_pending'):
                reason='Nie wykryto twarzy, sprawdź czy kamera jest włączona'
            else:
                reason='Brak aktualnego obrazu. Sprawdź kamerę, USB i dostęp do kamery w Windows.'
            resolution='brak'
        else:
            enrollment_extract=getattr(self.engine,'extract_enrollment_details',None)
            if enrollment_extract is not None:
                count,embedding,boxes=enrollment_extract(frame)
            else:
                # Engines supplied by integrations/tests may expose only the
                # original extract_details(frame) signature.  The enrollment
                # path must remain compatible with those engines; the real
                # engine exposes extract_enrollment_details for its tuned
                # enrollment detector.
                count,embedding,boxes=self.engine.extract_details(frame)
            resolution=f'{frame.shape[1]} × {frame.shape[0]}'
            import cv2
            grey=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
            quality=f'; jasność (0–255): {grey.mean():.0f}; szczegółowość obrazu: {cv2.Laplacian(grey,cv2.CV_64F).var():.1f}'
            if count==0:
                reason='Nie wykryto twarzy'
            elif count>1:
                reason=f'Wykryto twarze: {count}. W kadrze musi pozostać tylko jedna osoba.'
            elif embedding is None:
                reason='Wykryto twarz, ale nie udało się utworzyć wzorca.'
            else:
                reason='Wykryto jedną twarz. Kliknij „Gotowy do skanowania”.'
                if boxes:
                    from .enrollment_scan import analyze_enrollment_frame,face_luminance,face_luminance_issue
                    exposure=face_luminance(frame,boxes[0])
                    exposure_issue=face_luminance_issue(exposure)
                    quality_issue=exposure_issue
                    if exposure:
                        quality+=f'; jasność twarzy (0–255): {exposure["mean"]:.0f}; kontrast twarzy: {exposure["spread"]:.1f}'
                    if exposure_issue:
                        reason={'face_too_dark':'Twarz jest zbyt ciemna — ustaw równomierne światło na twarzy.',
                                'face_overexposed':'Twarz jest prześwietlona — ustaw równomierne światło na twarzy.'}.get(exposure_issue,reason)
                if analyze and boxes:
                    from .enrollment_scan import analyze_enrollment_frame
                    sharpness,smile_width=analyze_enrollment_frame(frame,boxes[0])
        from .polish import label
        age_text=f'{age:.2f} s' if age is not None else 'brak pierwszej klatki'
        diagnostic=f'kamera: {name}; stan: {label(snapshot["state"])}; obraz: {resolution}; wiek: {age_text}; liczba twarzy: {count if count is not None else "brak obrazu"}; {reason}'
        diagnostic+=quality
        if snapshot.get('error'):
            diagnostic+=' Szczegóły kamery: '+label(snapshot['error'])
        return dict(camera_id=camera_id,count=count,embedding=embedding,frame=frame,boxes=boxes,
                    model=self.engine.identifier,reason=reason,diagnostic=diagnostic,sampled_at=sampled_at,
                    frame_timestamp=snapshot['timestamp'],sharpness=sharpness,smile_width=smile_width,
                    quality_issue=quality_issue)

    def enroll(self,operator,user,camera_id):
        if self.engine is None:
            self.load_models()
        sample=self.enrollment_sample(camera_id)
        if sample['count']!=1 or sample['embedding'] is None:
            raise ValueError(sample['diagnostic'])
        self.db.enroll(operator,user,sample['model'],sample['embedding'])

    def camera_changes(self,settings):
        changes=[]
        for snapshot in self.snapshots(settings):
            cid=snapshot['device']['id']
            state=snapshot['state']
            # Dark-image simulation belongs to scan(), not the idle/enrollment timer.
            if snapshot.get('image_issue'):
                continue
            if self.last_states.get(cid)!=state:
                self.last_states[cid]=state
                recipients=('service',) if state in ('unavailable','obscured') else ()
                changes.append((cid,'camera_'+state,{'camera':snapshot['device']['name'],'detail':snapshot['error']},recipients))
            frame=snapshot['frame']
            if frame is not None and quality_suspicion(frame) and time.monotonic()-self.last_quality.get(cid,0)>60:
                self.last_quality[cid]=time.monotonic()
                changes.append((cid,'camera_quality_suspected',{'reason':'Low image detail; check lighting, focus and lens. This is a heuristic.'},('service','client')))
        return changes
