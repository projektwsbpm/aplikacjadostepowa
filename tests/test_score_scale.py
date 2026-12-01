import math
import pytest
from accesscontrol.rules import score_percent, raw_score, decide_face
from accesscontrol.config import DEFAULT_SETTINGS


def test_score_scale_anchors_range_and_monotonicity():
    for raw, expected in [(0,0),(31.875,50),(38.25,60),(51,80),(100,100)]:
        assert score_percent(raw/100)==pytest.approx(expected)
    scores=[score_percent(i/10000) for i in range(-100,10101)]
    assert scores==sorted(scores)
    assert min(scores)==0 and max(scores)==100
    for invalid in [math.nan,math.inf,-math.inf]:
        with pytest.raises(ValueError): score_percent(invalid)


def test_decisions_use_calibrated_scale_without_rounding():
    for raw, expected in [(31.874,'denied'),(31.875,'pending'),(38.25,'pending'),(50.999,'pending'),(51,'granted'),(52.254,'granted')]:
        observation=dict(result='face',score=score_percent(raw/100),user_id=1,status='active')
        decision=decide_face([observation],DEFAULT_SETTINGS)
        assert decision.outcome==expected
        assert decision.alert_administrator==(31.875<=raw<38.25)
    # The companion continues to report original cosine x 100 values.
    assert raw_score(.51)==51
    from calibration import raw_score as companion_score
    assert companion_score(.51)==51
