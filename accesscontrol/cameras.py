"""Independent camera capture threads; the UI never waits for a driver read."""
import hashlib
import sys
import threading
import time
from pathlib import Path
import cv2
import numpy as np
from .rules import score_percent


def detect_devices():
    if sys.platform=='win32':
        import comtypes
        from pygrabber.dshow_graph import FilterGraph
        comtypes.CoInitialize()
        try:
            graph=FilterGraph()
            names=graph.get_input_devices()
            del graph
        finally:
            comtypes.CoUninitialize()
        return [dict(index=i,name=name,identifier=f'{name}::{names[:i].count(name)}') for i,name in enumerate(names)]
    devices=[]
    for i in range(6):
        capture=cv2.VideoCapture(i)
        ok,_=capture.read()
        capture.release()
        if ok:
            devices.append(dict(index=i,name=f'Camera {i}',identifier=f'v4l2:{i}'))
    return devices


class Camera:
    def __init__(self, device):
        self.device=device
        self._lock=threading.Lock()
        self._stop=threading.Event()
        self.frame=None
        self.last_frame=0.0
        self.ever_online=False
        self.dark_since=None
        self.image_issue=None
        self.error='Waiting for first frame'
        self.thread=threading.Thread(target=self._run,daemon=True,name=f"camera-{device['id']}")
        self.thread.start()

    def _run(self):
        while not self._stop.is_set():
            cap=None
            try:
                backend=cv2.CAP_DSHOW if sys.platform=='win32' else cv2.CAP_ANY
                index=self.device['index']
                if sys.platform=='win32':
                    current=next((d for d in detect_devices() if d['identifier']==self.device['identifier']),None)
                    if current is None:
                        with self._lock:
                            self.error='Configured camera is absent from DirectShow enumeration'
                        self._stop.wait(1.0)
                        continue
                    index=current['index']
                cap=cv2.VideoCapture(index,backend)
                cap.set(cv2.CAP_PROP_FRAME_WIDTH,640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
                cap.set(cv2.CAP_PROP_FPS,30)
                while cap.isOpened() and not self._stop.is_set():
                    ok,frame=cap.read()
                    if not ok:
                        break
                    dark=is_blank_camera_frame(frame)
                    with self._lock:
                        self.frame=frame
                        self.last_frame=time.monotonic()
                        if dark:
                            if self.dark_since is None:
                                self.dark_since=self.last_frame
                            self.image_issue='dark' if self.last_frame-self.dark_since>=2 else 'dark_pending'
                        else:
                            self.dark_since=None
                            self.image_issue=None
                            self.ever_online=True
                        self.error=''
                    # read() is paced by the camera; avoid adding a 35 ms delay.
                    self._stop.wait(0.001)
                with self._lock:
                    self.error='Camera did not return a frame'
            except Exception as exc:
                with self._lock:
                    self.error=type(exc).__name__
            finally:
                if cap is not None:
                    cap.release()
            self._stop.wait(1.0)

    def snapshot(self, timeout=3):
        with self._lock:
            age=time.monotonic()-self.last_frame
            state='online' if age<timeout else ('unavailable' if self.ever_online else 'unverified')
            # Frames older than 0.75 s must never be used for recognition.
            issue=self.image_issue if age<0.75 else None
            if issue:
                state='obscured' if issue=='dark' else 'checking_image'
            frame=self.frame.copy() if self.frame is not None and age<0.75 and not issue else None
            return dict(state=state,frame=frame,timestamp=self.last_frame,error=self.error,device=self.device,image_issue=issue)

    def stop(self):
        self._stop.set()


class FaceEngine:
    def __init__(self, detector_path, recognizer_path):
        for path in (detector_path,recognizer_path):
            if not Path(path).is_file():
                raise FileNotFoundError('Download the YuNet and SFace models first (python download_models.py).')
        self.detector=cv2.FaceDetectorYN.create(str(detector_path),'',(640,480),0.9,0.3,5000)
        self.recognizer=cv2.FaceRecognizerSF.create(str(recognizer_path),'')
        self.identifier='sface-sha256:'+hashlib.sha256(Path(recognizer_path).read_bytes()).hexdigest()
        self.lock=threading.Lock()

    def extract(self, frame):
        count,embedding,_=self.extract_details(frame)
        return count,embedding

    def extract_details(self, frame):
        with self.lock:
            self.detector.setInputSize((frame.shape[1],frame.shape[0]))
            _,faces=self.detector.detect(frame)
            count=0 if faces is None else len(faces)
            boxes=[] if faces is None else [tuple(int(v) for v in face[:4]) for face in faces]
            if count!=1:
                return count,None,boxes
            aligned=self.recognizer.alignCrop(frame,faces[0])
            embedding=self.recognizer.feature(aligned).flatten().astype(np.float32)
            norm=np.linalg.norm(embedding)
            if not np.isfinite(norm) or norm<=0:
                raise ValueError('Invalid face embedding')
            return 1,embedding/norm,boxes

    def observe(self, frame, camera_id, templates):
        count,embedding,boxes=self.extract_details(frame)
        obs=dict(camera_id=camera_id,face_count=count,result='multiple_faces' if count>1 else 'no_face')
        if embedding is None:
            return obs
        scores=[]
        for person in templates:
            known=np.frombuffer(person['embedding'],dtype='<f4')
            if known.size!=embedding.size or not np.all(np.isfinite(known)):
                continue
            norm=np.linalg.norm(known)
            if norm>0:
                cosine=float(np.dot(embedding,known/norm))
                scores.append((cosine,person))
        scores.sort(key=lambda x:x[0],reverse=True)
        obs.update(result='face',user_id=None,score=0.0,box=boxes[0])
        if scores:
            cosine,person=scores[0]
            obs.update(user_id=person['user_id'],status=person['status'],cosine=cosine,score=score_percent(cosine),
                       ambiguous=any(p['user_id']!=person['user_id'] and abs(cosine-s)<0.03 for s,p in scores[1:]))
        return obs


def quality_suspicion(frame):
    grey=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(grey,cv2.CV_64F).var())<20.0


def is_nearly_black(frame):
    """Conservative image-health hint, independent of biometric matching."""
    grey=cv2.cvtColor(frame[::8,::8],cv2.COLOR_BGR2GRAY)
    return float(grey.mean())<8 and float(np.mean(grey<=12))>=0.98


def is_blank_camera_frame(frame):
    """Detect black or predominantly uniform neutral grey, excluding white backgrounds."""
    if is_nearly_black(frame):
        return True
    sample=frame[::8,::8].astype(np.float32)
    grey=sample.mean(axis=2)
    median=float(np.median(grey))
    neutral=(sample.max(axis=2)-sample.min(axis=2))<=8
    uniform=np.abs(grey-median)<=6
    return median<220 and float(np.mean(neutral & uniform))>=0.95
