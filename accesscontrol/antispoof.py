"""Passive RGB presentation-attack detection; scores are not calibrated probabilities."""
import hashlib
import threading
from pathlib import Path
import cv2
import numpy as np

MODEL_NAME = 'MiniFASNetV2.onnx'
MODEL_SHA256 = 'b32929adc2d9c34b9486f8c4c7bc97c1b69bc0ea9befefc380e4faae4e463907'
SECOND_MODEL_NAME = 'MiniFASNetV1SE.onnx'
SECOND_MODEL_SHA256 = 'ebab7f90c7833fbccd46d3a555410e78d969db5438e169b6524be444862b3676'
MODEL_URL = 'https://github.com/yakhyo/face-anti-spoofing/releases/download/weights/' + MODEL_NAME


def face_blob(frame, box, crop_scale=2.7):
    """V2 export expects an unnormalized BGR 80x80 crop at scale 2.7."""
    height, width = frame.shape[:2]
    x, y, w, h = box
    if w <= 0 or h <= 0 or not np.isfinite(box).all():
        raise ValueError('Niepoprawny obszar twarzy do weryfikacji antyspoofingowej.')
    scale = min((height-1)/h, (width-1)/w, crop_scale)
    cx, cy = x+w/2, y+h/2
    left, top = max(0, int(cx-w*scale/2)), max(0, int(cy-h*scale/2))
    right, bottom = min(width-1, int(cx+w*scale/2)), min(height-1, int(cy+h*scale/2))
    crop = frame[top:bottom+1, left:right+1]
    if crop.size == 0:
        raise ValueError('Twarz poza kadrem.')
    return cv2.dnn.blobFromImage(crop, 1.0, (80,80), swapRB=False, crop=False)


class AntiSpoofEngine:
    def __init__(self, path):
        path = Path(path)
        self.models=[]
        for model_path,expected,scale in [(path,MODEL_SHA256,2.7),(path.parent/SECOND_MODEL_NAME,SECOND_MODEL_SHA256,4.0)]:
            if not model_path.is_file():
                raise ValueError(f'Brak modelu: {model_path}. Rozpakuj cały folder models obok aplikacji.')
            if hashlib.sha256(model_path.read_bytes()).hexdigest()!=expected:
                raise ValueError(f'Niepoprawna suma kontrolna modelu: {model_path}. Przywróć plik z paczki aplikacji.')
            self.models.append((cv2.dnn.readNetFromONNX(str(model_path)),scale,model_path.name,expected))
        self.lock=threading.Lock()
        self.identifier='MiniFASNetV2+V1SE'

    def evaluate(self, frame, box, threshold):
        results=[]
        with self.lock:
            for net,scale,name,digest in self.models:
                net.setInput(face_blob(frame,box,scale))
                logits=net.forward().reshape(-1)
                if logits.size!=3 or not np.isfinite(logits).all():
                    raise ValueError('Niepoprawny wynik modelu antyspoofingowego: '+name)
                scores=np.exp(logits-logits.max())
                scores/=scores.sum()
                results.append(dict(model=name,sha256=digest,live_score=float(scores[1]),attack_score=float(scores[[0,2]].max())))
        live=min(r['live_score'] for r in results)
        attack=max(r['attack_score'] for r in results)
        state='live' if live>=threshold else ('spoof' if attack>=threshold else 'uncertain')
        return dict(state=state,live_score=live,attack_score=attack,threshold=threshold,model=self.identifier,model_results=results)


class FrameGate:
    """Require fresh, consecutive live samples from the same camera and candidate."""
    def __init__(self):
        self.samples = {}

    def update(self, observation, timestamp):
        cid = observation['camera_id']
        pad = observation.get('antispoof', {})
        previous = self.samples.get(cid)
        if observation['result'] != 'face' or pad.get('state') != 'live':
            self.samples.pop(cid, None)
            return False
        identity = observation.get('user_id')
        if previous and timestamp <= previous['last']:
            return False
        if not previous or previous['identity'] != identity or timestamp-previous['last'] > 0.75:
            previous = dict(identity=identity, first=timestamp, last=timestamp, count=0)
        previous['last'] = timestamp
        previous['count'] += 1
        self.samples[cid] = previous
        pad['samples'] = previous['count']
        return previous['count'] >= 5 and timestamp-previous['first'] >= 0.6
