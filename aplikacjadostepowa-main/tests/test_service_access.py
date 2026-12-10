import base64
import numpy as np
import pytest
from accesscontrol.demo_storage import MemoryGuardStore
from accesscontrol.pin_guard import PinGuard
from accesscontrol.service_access import pin_verifier,verify_service_pin,evidence,expanded_alert
from accesscontrol.polish import details_text


def test_service_pin_independent_and_throttled():
    now=[100.0];guard=PinGuard(MemoryGuardStore(),clock=lambda:now[0])
    other=PinGuard(MemoryGuardStore(),clock=lambda:now[0])
    encoded=pin_verifier('59374826')
    assert encoded!='59374826'
    with pytest.raises(ValueError):pin_verifier('1234')
    assert verify_service_pin(encoded,'00000000',guard)=='invalid'
    assert verify_service_pin(encoded,'59374826',guard)=='accepted'
    assert verify_service_pin(encoded,'00000000',guard)=='invalid'
    assert verify_service_pin(encoded,'00000000',guard)=='locked'
    assert verify_service_pin(encoded,'59374826',guard)=='already_locked'
    assert verify_service_pin(encoded,'59374826',other)=='accepted'
    now[0]+=60
    assert verify_service_pin(encoded,'59374826',guard)=='accepted'


def test_photo_attachment_and_no_base64_in_text():
    frame=np.zeros((480,800,3),np.uint8)
    detail=expanded_alert({'reason':'test'},True,lambda:evidence([{'frame':frame}]))
    assert detail['photo_status']=='captured' and detail['extended_alert'] and detail['simulation']
    assert base64.b64decode(detail['photo_jpeg_b64']).startswith(b'\xff\xd8')
    assert detail['photo_jpeg_b64'] not in details_text(detail)
    assert expanded_alert({},False,lambda:pytest.fail('Unexpected capture'))=={}
    assert expanded_alert({},True,lambda:evidence([]))['photo_status']=='unavailable'
    assert expanded_alert(detail,True,lambda:pytest.fail('Duplicated capture'))==detail
