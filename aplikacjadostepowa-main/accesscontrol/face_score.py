from math import isfinite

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


