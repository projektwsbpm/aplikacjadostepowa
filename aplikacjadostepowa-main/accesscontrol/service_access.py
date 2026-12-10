"""Local service PIN and alert evidence helpers. No cleartext PIN is persisted."""
import base64
import re
from .rules import HASHER, verify_pin, validate_pin
from .pin_guard import PinGuard, PinGuardStore
from .config import APP_DIR
import hashlib


def pin_verifier(pin):
    if not re.fullmatch(r'[0-9]{8}',pin): raise ValueError('PIN serwisowy musi składać się z 8 cyfr.')
    validate_pin(pin)
    return HASHER.hash(pin)


def service_guard(controller):
    identity=hashlib.sha256(str(controller).casefold().encode()).hexdigest()
    return PinGuard(PinGuardStore(APP_DIR/'service_pin_security'/identity,identity))


def verify_service_pin(encoded,pin,guard):
    if guard.blocked(): return 'already_locked'
    if encoded and re.fullmatch(r'[0-9]{8}',pin) and verify_pin(encoded,pin): return 'accepted'
    _,locked=guard.failure(3,60,60)
    return 'locked' if locked else 'invalid'


def evidence(snapshots):
    import cv2
    for item in snapshots:
        frame=item.get('frame')
        if frame is None: continue
        h,w=frame.shape[:2]
        if max(h,w)>640:
            scale=640/max(h,w)
            frame=cv2.resize(frame,(max(1,int(w*scale)),max(1,int(h*scale))))
        ok, data=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,70])
        if ok and data.nbytes<=160_000:
            return {'photo_status':'captured','photo_jpeg_b64':base64.b64encode(data.tobytes()).decode('ascii')}
    return {'photo_status':'unavailable'}


def expanded_alert(details, enabled, capture):
    details=dict(details)
    if not enabled or details.get('extended_alert'): return details
    details.update(extended_alert=True, simulation=True)
    try: details.update(capture() if capture else {'photo_status':'unavailable'})
    except Exception: details['photo_status']='unavailable'
    return details
