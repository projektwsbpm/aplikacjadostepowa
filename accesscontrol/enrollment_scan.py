"""Frame quality and guided collection for a single enrollment."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .config import NEUTRAL_TEMPLATE_LIMIT


@lru_cache(maxsize=1)
def smile_classifier():
    path=Path(cv2.data.haarcascades)/'haarcascade_smile.xml'
    return cv2.CascadeClassifier(str(path)) if path.is_file() else None


def face_luminance(frame, box):
    """Measure exposure on the face, never on the dark/bright background."""
    x,y,width,height=(int(v) for v in box)
    height0,width0=frame.shape[:2]
    x=max(0,x); y=max(0,y)
    crop=frame[y:min(height0,y+height),x:min(width0,x+width)]
    if crop.size==0:
        return None
    grey=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY).astype(np.float32)
    return dict(mean=float(grey.mean()),spread=float(grey.std()),
                low=float(np.mean(grey<18)),high=float(np.mean(grey>245)))


def face_luminance_issue(stats):
    if not stats:
        return 'face_exposure_unknown'
    # Do not use the scene average: a dark room/background is acceptable when
    # the face itself has enough signal. Reject only a genuinely unreadable
    # face or a saturated one.
    if stats['mean'] < 28 or (stats['mean'] < 42 and stats['spread'] < 10):
        return 'face_too_dark'
    if stats['mean'] > 245 or stats['high'] > .72:
        return 'face_overexposed'
    return None


def analyze_enrollment_frame(frame, box):
    x,y,width,height=box
    image_height,image_width=frame.shape[:2]
    if (min(width,height)<64 or x<=1 or y<=1 or x+width>=image_width-1
            or y+height>=image_height-1):
        return 0.0,None
    crop=frame[y:y+height,x:x+width]
    grey=cv2.cvtColor(cv2.resize(crop,(128,128)),cv2.COLOR_BGR2GRAY)
    sharpness=float(cv2.Laplacian(grey,cv2.CV_64F).var())
    classifier=smile_classifier()
    if sharpness<20 or classifier is None or classifier.empty():
        return sharpness,None
    # The lower face constrains detections to the mouth area.
    mouth=grey[66:116,14:114]
    smiles=classifier.detectMultiScale(cv2.equalizeHist(mouth),scaleFactor=1.1,minNeighbors=12,minSize=(30,12))
    # Width is a within-session cue for how pronounced a detected smile is.
    return sharpness,max((int(match[2]) for match in smiles),default=0)


class EnrollmentScan:
    NEUTRAL_SECONDS=3
    SMILE_SECONDS=5
    SAME_SUBJECT=0.51
    NEAR_DUPLICATE=0.9995
    NEUTRAL_SPACING=0.35
    EARLY_SMILE_SECONDS=0.65

    def __init__(self,started_at):
        self.phase='neutral'
        self.deadline=started_at+self.NEUTRAL_SECONDS
        self.last_frame=started_at
        self.neutral=[]
        self.smiles=[]
        self.model=None
        self.first_smile_at=None

    def add(self,sample):
        stamp=sample.get('frame_timestamp',0)
        embedding=sample.get('embedding')
        if (sample['count']!=1 or embedding is None or sample.get('quality_issue')
                or sample.get('sharpness',0)<20
                or not self.last_frame<stamp<=self.deadline):
            return
        self.last_frame=stamp
        vector=embedding
        if self.model is not None and self.model!=sample['model']:
            return
        if self.neutral and (vector.shape!=self.neutral[0][2].shape
                             or np.dot(vector,self.neutral[0][2])<self.SAME_SUBJECT):
            return
        smile_width=sample.get('smile_width')
        if self.phase=='neutral' and not smile_width:
            self.model=sample['model']
            self.neutral.append((sample['sharpness'],stamp,vector.copy()))
        elif self.phase=='smile' and smile_width:
            if self.first_smile_at is None:
                self.first_smile_at=stamp
            self.smiles.append((smile_width,sample['sharpness'],stamp,vector.copy()))

    def begin_smile(self,now):
        neutral=[]
        for sharpness,stamp,vector in sorted(self.neutral,key=lambda item:-item[0]):
            if all(abs(stamp-prior_stamp)>=self.NEUTRAL_SPACING
                   and np.dot(vector,prior)<self.NEAR_DUPLICATE for _,prior_stamp,prior in neutral):
                neutral.append((sharpness,stamp,vector))
                if len(neutral)==NEUTRAL_TEMPLATE_LIMIT:
                    break
        self.neutral=neutral
        self.phase='smile'
        self.deadline=now+self.SMILE_SECONDS
        self.last_frame=now

    def result(self):
        neutral=[vector for _,_,vector in self.neutral]
        smiles=[]
        if self.first_smile_at is not None:
            boundary=self.first_smile_at+self.EARLY_SMILE_SECONDS
            early=[sample for sample in self.smiles if sample[2]<boundary]
            later=[sample for sample in self.smiles if sample[2]>=boundary]
            early.sort(key=lambda item:-item[1])
            later.sort(key=lambda item:(-item[0],-item[1]))
            for candidates in (early,later):
                for _,_,_,vector in candidates:
                    if all(np.dot(vector,prior)<self.NEAR_DUPLICATE for prior in neutral+smiles):
                        smiles.append(vector)
                        break
        return self.model,tuple(neutral+smiles)
