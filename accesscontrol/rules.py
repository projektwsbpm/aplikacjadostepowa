"""Pure decision rules, independent of camera and database drivers."""
from dataclasses import dataclass
from math import isfinite
import re
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError

HASHER = PasswordHasher()

@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str
    user_id: int | None = None
    needs_pin: bool = False
    alert_administrator: bool = False


def validate_pin(pin):
    if not re.fullmatch(r"[0-9]{4,8}", pin):
        raise ValueError("PIN must contain 4 to 8 digits.")
    # Reject repeated motifs, including an incomplete final repetition (12121).
    repeated = any(all(ch == pin[i % period] for i, ch in enumerate(pin))
                   for period in range(1, len(pin) // 2 + 1))
    # Modulo also catches sequences crossing zero, e.g. 7890 and 2109.
    steps = [(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:])]
    if repeated or all(x == 1 for x in steps) or all(x == 9 for x in steps):
        raise ValueError("PIN is too simple. Choose another code.")


def verify_pin(encoded, pin):
    try:
        return HASHER.verify(encoded, pin)
    except (VerificationError, InvalidHashError):
        return False


def validate_settings(settings):
    pad = settings.get("antispoof_threshold", 0.8)
    if not isfinite(pad) or not 0.5 <= pad <= 0.99:
        raise ValueError("Próg antyspoofingu musi mieścić się w zakresie 0,50–0,99.")
    low = settings["face_camera_check_threshold"]
    middle = settings["face_pin_threshold"]
    high = settings["face_grant_threshold"]
    if not 0 <= low < middle < high <= 100:
        raise ValueError("Face thresholds must satisfy 0 <= low < PIN < grant <= 100.")
    for key in ("pin_failure_limit", "pin_failure_window_seconds", "access_history_retention_years"):
        if isinstance(settings[key], bool) or int(settings[key]) != settings[key] or not 1 <= settings[key] <= 10000:
            raise ValueError(f"Invalid integer setting: {key}")
    for key in ("camera_failure_timeout_seconds", "scan_timeout_seconds", "message_display_seconds", "pin_timeout_seconds"):
        if not isfinite(settings[key]) or not 0.1 <= settings[key] <= 300:
            raise ValueError(f"Invalid timeout: {key}")


# User-approved single-person calibration, not a probability estimate.
SCORE_SCALE = 'sface-piecewise-51-to-80-v1'


def raw_score(cosine):
    """Clipped cosine x 100, retained for the separate calibration tool."""
    if not isfinite(cosine):
        raise ValueError("Invalid recognition score")
    return max(0.0, min(100.0, cosine * 100.0))


def score_percent(cosine):
    """Decision points: 0 -> 0, raw 51 -> 80, raw 100 -> 100.

    This is a monotonic user-defined scale, not recognition probability.
    Do not round before applying access thresholds.
    """
    if not isfinite(cosine):
        raise ValueError("Invalid recognition score")
    cosine = max(0.0, min(1.0, cosine))
    if cosine <= 0.51:
        return cosine / 0.51 * 80.0
    return 80.0 + (cosine - 0.51) / 0.49 * 20.0


def decide_face(observations, settings):
    if any(o["result"] == "multiple_faces" for o in observations):
        return Decision("retry", "multiple_faces")
    faces = [o for o in observations if o["result"] == "face"]
    if not faces:
        return Decision("retry", "no_usable_face")
    low = settings["face_camera_check_threshold"]
    candidates = {o["user_id"] for o in faces if o.get("user_id") is not None and o["score"] >= low}
    if len(candidates) > 1:
        return Decision("retry", "different_people")
    # Conflicting evidence must not silently grant access from the other camera.
    if candidates and any(o.get("user_id") is None or o["score"] < low for o in faces):
        return Decision("retry", "inconsistent_camera_results")
    best = max(faces, key=lambda o: o["score"])
    uid = best.get("user_id")
    if uid is None or best["score"] < low:
        return Decision("denied", "unknown_person")
    if best.get("ambiguous"):
        return Decision("retry", "ambiguous_match")
    if best.get("status") != "active":
        return Decision("denied", "blocked_person", uid)
    if best["score"] >= settings["face_grant_threshold"]:
        return Decision("granted", "face_match", uid)
    alert = best["score"] < settings["face_pin_threshold"]
    return Decision("pending", "camera_check_pin" if alert else "face_pin", uid, True, alert)
