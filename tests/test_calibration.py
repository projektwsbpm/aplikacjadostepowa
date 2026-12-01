from calibration import summarize


def test_calibration_threshold_ignores_rejected_samples():
    samples=[dict(accepted=True,score=55+i) for i in range(20)]
    samples.append(dict(accepted=False,score=1))
    result=summarize(samples,2)
    assert result['minimum']==55
    assert result['proposed_threshold']==53
    assert result['accepted']==20


def test_calibration_insufficient_samples_and_floor():
    assert summarize([],2)['proposed_threshold'] is None
    assert summarize([dict(accepted=True,score=55)],2)['proposed_threshold'] is None
    assert summarize([dict(accepted=True,score=1)]*20,2)['proposed_threshold']==0
