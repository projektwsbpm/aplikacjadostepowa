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


def test_import_legacy_calibration_report_converts_raw_to_decision_points(tmp_path):
    import json
    from accesscontrol.calibration_report import load_threshold_proposal

    path = tmp_path / 'calibration.json'
    path.write_text(json.dumps({
        'format': 'face-access-calibration-v1', 'model_identifier': 'test-model',
        'summary': {'accepted': 20, 'proposed_threshold': 51},
        'settings': {'face_pin_threshold': 10},
    }), encoding='utf-8')
    assert load_threshold_proposal(path, 'test-model') == (51, 80)


def test_import_calibration_rejects_mismatched_model_and_invalid_proposal(tmp_path):
    import json
    import pytest
    from accesscontrol.calibration_report import load_threshold_proposal

    path = tmp_path / 'calibration.json'
    report = {
        'format': 'face-access-calibration-v1', 'model_identifier': 'test-model',
        'summary': {'accepted': 20, 'proposed_threshold': 51},
    }
    path.write_text(json.dumps(report), encoding='utf-8')
    with pytest.raises(ValueError, match='innego modelu'):
        load_threshold_proposal(path, 'other-model')
    for count, value in [(19, 51), (20, None), (20, True), (20, '51'), (20, float('nan')), (20, 101)]:
        report['summary'] = {'accepted': count, 'proposed_threshold': value}
        path.write_text(json.dumps(report), encoding='utf-8')
        with pytest.raises(ValueError):
            load_threshold_proposal(path, 'test-model')
