from cryptography.fernet import Fernet
from accesscontrol.pin_guard import PinGuard, PinGuardStore
import pytest


def make_guard(tmp_path,clock,key=None,identity='controller-a'):
    cipher=Fernet(key or Fernet.generate_key())
    return PinGuard(PinGuardStore(tmp_path,identity,cipher),lambda:clock[0])


def test_rolling_window_success_does_not_clear_and_restart(tmp_path):
    now=[1000.0];key=Fernet.generate_key()
    guard=make_guard(tmp_path,now,key)
    assert not guard.blocked()
    assert guard.failure(3,60,60)==(1,False)
    now[0]=1020
    assert not guard.blocked()  # A correct PIN does not reset anything.
    now[0]=1030
    assert guard.failure(3,60,60)==(2,False)
    guard=make_guard(tmp_path,now,key)
    now[0]=1059
    assert guard.failure(3,60,60)==(3,True)
    assert guard.blocked()
    now[0]=1060
    assert make_guard(tmp_path,now,key).blocked()
    assert guard.failure(3,60,60)==(0,False)
    now[0]=1119
    assert not guard.blocked()
    assert guard.failure(3,60,60)==(1,False)


def test_window_expires_and_limit_is_configurable(tmp_path):
    now=[1000.0];guard=make_guard(tmp_path,now)
    assert guard.failure(2,10,5)==(1,False)
    now[0]=1010
    assert guard.failure(2,10,5)==(1,False)
    now[0]=1011
    assert guard.failure(2,10,5)==(2,True)
    now[0]=1016
    assert not guard.blocked()


def test_corruption_and_wrong_key_fail_closed(tmp_path):
    now=[1000.0];key=Fernet.generate_key();guard=make_guard(tmp_path,now,key)
    assert guard.failure(3,60,60)==(1,False)
    with pytest.raises(OSError): make_guard(tmp_path,now).blocked()
    guard.store.path.write_bytes(b'broken')
    with pytest.raises(OSError): guard.blocked()


def test_controllers_are_separate_and_clock_rollback_does_not_unlock(tmp_path):
    now=[1000.0];key=Fernet.generate_key()
    a=make_guard(tmp_path/'a',now,key,'a'); b=make_guard(tmp_path/'b',now,key,'b')
    assert a.failure(1,60,60)==(1,True)
    assert not b.blocked()
    now[0]=900
    assert a.blocked()
