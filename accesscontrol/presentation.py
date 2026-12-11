"""Conservative RGB quality and presentation-border hints, not a liveness detector."""
import cv2
import numpy as np


def inspect_frame(frame, box):
    height, width = frame.shape[:2]
    x, y, w, h = map(float, box)
    if not np.isfinite(box).all() or w <= 0 or h <= 0:
        return {'quality_issue': 'face_blurred', 'border_box': None}
    # This is a framing heuristic, not a distance measurement.
    # Keep a visible safety margin around the face. A close crop can hide the
    # edge of a printed photo or screen, so it must never be treated as a
    # normal recognition frame.
    close = w / width >= 0.65 or h / height >= 0.8
    clipped = x <= 1 or y <= 1 or x+w >= width-1 or y+h >= height-1
    crop = frame[max(0,int(y)):min(height,int(y+h)), max(0,int(x)):min(width,int(x+w))]
    sharpness = 0.0
    face_blocked = False
    if crop.size:
        grey = cv2.cvtColor(cv2.resize(crop, (128,128)), cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(grey, cv2.CV_64F).var())
        left, right = grey[:, :64], grey[:, 64:]
        top, bottom = grey[:64, :], grey[64:, :]
        for first, second in ((left,right),(top,bottom)):
            m1,m2=float(first.mean()),float(second.mean())
            s1,s2=float(first.std()),float(second.std())
            if (((m1 < 15 or m1 > 245 or s1 < 3) and s2 > 8 and abs(m1-m2) > 35)
                    or ((m2 < 15 or m2 > 245 or s2 < 3) and s1 > 8 and abs(m1-m2) > 35)):
                face_blocked=True
    # Work on the whole image, not the recognition model's face crop.
    scale = min(1.0, 640.0 / max(width, height))
    image = cv2.resize(frame, None, fx=scale, fy=scale) if scale < 1 else frame
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    # Check both a black obstruction and a blown-out/white obstruction.  A
    # partially covered laptop camera often leaves a visible face plus a
    # bright halo, so looking only for an entirely black frame is insufficient.
    obstruction = (((grey < 8) | (grey > 250)).astype(np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(obstruction, 8)
    image_area = float(image.shape[0] * image.shape[1])
    blocked = any(
        (lambda bx,by,bw,bh,area:
            (bx <= 1 or by <= 1 or bx+bw >= image.shape[1]-1 or by+bh >= image.shape[0]-1)
            and area / image_area >= 0.18
            and (bw >= image.shape[1]*.35 or bh >= image.shape[0]*.35)
        )(*map(int, component)) for component in stats[1:]
    )
    issue = ('face_partially_blocked' if face_blocked else
             'camera_partially_blocked' if blocked else
             'face_too_close' if close or clipped else
             'face_blurred' if sharpness < 20.0 else None)
    edges = cv2.Canny(cv2.GaussianBlur(grey, (5,5), 0), 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    face = np.array([(x,y),(x+w,y),(x+w,y+h),(x,y+h)], np.float32)*scale
    candidates = []
    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0:
            continue
        polygon = cv2.approxPolyDP(contour, 0.025*perimeter, True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        area = cv2.contourArea(polygon)
        fraction = area/(image.shape[0]*image.shape[1])
        if not 0.06 <= fraction <= 0.85 or not 0.08 <= w*h*scale*scale/area <= 0.75:
            continue
        points = polygon.reshape(4,2).astype(float)
        a, b = np.roll(points,1,axis=0)-points, np.roll(points,-1,axis=0)-points
        cosines = np.abs((a*b).sum(axis=1))/(np.linalg.norm(a,axis=1)*np.linalg.norm(b,axis=1)+1e-9)
        if max(cosines) > 0.45:
            continue
        if not all(cv2.pointPolygonTest(polygon, tuple(map(float,p)), False) > 0 for p in face):
            continue
        bx,by,bw,bh = cv2.boundingRect(polygon)
        # Do not mistake the boundary of the camera image for a physical frame.
        if bx <= 2 or by <= 2 or bx+bw >= image.shape[1]-2 or by+bh >= image.shape[0]-2:
            continue
        candidates.append((area,[bx/image.shape[1],by/image.shape[0],bw/image.shape[1],bh/image.shape[0]]))
    border = min(candidates, key=lambda item:item[0])[1] if candidates else None
    return {'quality_issue': issue, 'border_box': border}


def overlap(a,b):
    intersection = max(0,min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0]))*max(0,min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1]))
    return intersection/(a[2]*a[3]+b[2]*b[3]-intersection+1e-9)


class PresentationCheck:
    def __init__(self):
        self.samples = {}

    def update(self, observation, frame, timestamp):
        cid = observation['camera_id']
        if observation['result'] != 'face':
            self.samples.pop(cid,None)
            return {}
        result = inspect_frame(frame, observation['box'])
        border = result.pop('border_box')
        previous = self.samples.get(cid)
        count, stable = 0, False
        if border is None or result['quality_issue']:
            self.samples.pop(cid,None)
        elif previous and timestamp <= previous['last']:
            # Cached/repeated frames never accumulate evidence.
            return dict(result, border_detected=True, border_confirmed=False, border_samples=previous['count'])
        else:
            if (not previous or timestamp-previous['last'] > 0.75
                    or previous['identity'] != observation.get('user_id') or overlap(border,previous['box']) < 0.6):
                previous = dict(first=timestamp,count=0,identity=observation.get('user_id'))
            count = previous['count']+1
            previous.update(last=timestamp,count=count,box=border)
            self.samples[cid] = previous
            stable = count >= 3 and timestamp-previous['first'] >= 0.3
        return dict(result, border_detected=border is not None, border_confirmed=stable, border_samples=count)
