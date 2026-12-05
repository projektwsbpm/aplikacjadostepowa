import base64
import threading
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from accesscontrol.terminal_gateway import Gateway, RemoteCamera, jpeg_size
from accesscontrol.terminal_transport import TerminalConnection


class Service:
    def __init__(self,count):
        self.cameras=[RemoteCamera({'id':i,'name':str(i)}) for i in range(count)]
        self.cancel=threading.Event()
        self.pending=None
        self.events=[]
        self.db=SimpleNamespace(health=lambda:True,sql=SimpleNamespace(heartbeat=lambda *a:None),record_event=lambda *a,**kw:self.events.append((a,kw)))
    def cancel_pending(self,reason):self.pending=None
    def scan(self, **kwargs):return {'outcome':'denied','reason':'zone_denied'}
    def submit_pin(self,pin):
        if not self.pending:raise ValueError('No pending attempt')
        self.pending=None
        return {'outcome':'denied','reason':'bad_pin'}


@pytest.fixture
def gateway(tmp_path):
    gateway=Gateway(tmp_path,lambda cid,name,count:Service(count))
    yield gateway
    gateway.close()


def connect(gateway):
    gateway.joining=True
    device=gateway.dispatch('join',{'invitation':gateway.profile['invitation'],'name':'Test'},'')
    data={'controller_id':device['controller_id'],'camera_count':1}
    gateway.dispatch('connect',data,device['token'])
    return data,device['token']


def test_join_is_explicit_and_credentials_not_exported(gateway):
    with pytest.raises(PermissionError):gateway.join({'invitation':gateway.profile['invitation']})
    gateway.joining=True
    with pytest.raises(PermissionError):gateway.join({'invitation':'wrong'})
    data,token=connect(gateway)
    record=gateway.state['devices'][data['controller_id']]
    assert token not in str(gateway.state)
    assert set(gateway.profile)=={'port','invitation','certificate_sha256'}
    assert set(record)=={'digest','name'}


def test_no_admin_routing_or_impersonation(gateway):
    data,token=connect(gateway)
    for action in ('save_person','query','initialize','settings','users','zone','history'):
        with pytest.raises(PermissionError):gateway.dispatch(action,data,token)
    with pytest.raises(PermissionError):gateway.dispatch('status',data,'wrong')
    other,_=connect(gateway)
    with pytest.raises(PermissionError):gateway.dispatch('status',other,token)
    assert gateway.dispatch('status',dict(data,zone_id=1,operator=1),token)['outcome']=='ready'


def test_no_camera_no_start_and_no_unrequested_pin(gateway):
    data,token=connect(gateway)
    with pytest.raises(ValueError):gateway.dispatch('start',data,token)
    with pytest.raises(ValueError):gateway.dispatch('pin',dict(data,pin='1234'),token)


def test_frame_validation_and_freshness(gateway):
    data,token=connect(gateway)
    image=np.full((120,160,3),100,np.uint8)
    _,jpeg=cv2.imencode('.jpg',image)
    assert jpeg_size(jpeg.tobytes())==(160,120)
    gateway.dispatch('frames',dict(data,frames=[base64.b64encode(jpeg).decode()]),token)
    session=gateway.sessions[data['controller_id']]
    assert session.service.cameras[0].snapshot()['frame'] is not None
    session.service.cameras[0].timestamp-=1
    assert session.service.cameras[0].snapshot()['frame'] is None
    with pytest.raises(ValueError):gateway.dispatch('frames',dict(data,frames=['bm90LWpwZWc=']),token)
    with pytest.raises(ValueError):gateway.dispatch('frames',dict(data,frames=[]),token)


def test_scan_is_server_controlled_and_single_flight(gateway):
    data,token=connect(gateway)
    session=gateway.sessions[data['controller_id']]
    session.service.cameras[0].update(np.ones((120,160,3),np.uint8))
    gateway.scanning.acquire()
    try:
        with pytest.raises(ValueError):gateway.dispatch('start',dict(data,outcome='granted'),token)
    finally:gateway.scanning.release()
    gateway.dispatch('start',dict(data,outcome='granted'),token)
    deadline=time.monotonic()+2
    while session.busy and time.monotonic()<deadline:time.sleep(.01)
    assert session.result['outcome']=='denied'
    assert session.result['reason']=='zone_denied'


def test_pin_timeout_and_cancel(gateway):
    data,token=connect(gateway)
    session=gateway.sessions[data['controller_id']]
    session.service.pending={'expires':time.monotonic()-1}
    assert gateway.dispatch('status',data,token)['reason']=='pin_timeout'
    assert session.service.pending is None
    session.service.pending={'expires':time.monotonic()+30}
    gateway.dispatch('cancel',data,token)
    assert session.service.pending is None


def test_https_pinning_and_restart_identity(gateway,tmp_path):
    gateway.start('127.0.0.1',0)
    gateway.joining=True
    conn=TerminalConnection('127.0.0.1',gateway.profile)
    device=conn.request('join',{'invitation':gateway.profile['invitation'],'name':'HTTPS'})
    data=dict(controller_id=device['controller_id'],camera_count=1)
    conn.request('connect',data,device['token'])
    assert conn.request('status',data,device['token'])['outcome']=='ready'
    bad=TerminalConnection('127.0.0.1',dict(gateway.profile,certificate_sha256='0'*64))
    with pytest.raises(ConnectionError,match='Certyfikat'):bad.request('status',data,device['token'])
    other=Gateway(tmp_path,lambda cid,name,count:Service(count))
    try:
        assert other.authorize(data,device['token'])[0]==device['controller_id']
        assert other.profile['certificate_sha256']==gateway.profile['certificate_sha256']
    finally:other.close()


def test_lost_terminal_cancels_pending(gateway):
    data,token=connect(gateway)
    session=gateway.sessions[data['controller_id']]
    session.service.pending={'expires':time.monotonic()+30}
    session.seen-=10
    thread=threading.Thread(target=gateway._maintenance,daemon=True)
    thread.start()
    deadline=time.monotonic()+3
    while data['controller_id'] in gateway.sessions and time.monotonic()<deadline:time.sleep(.02)
    assert session.service.pending is None
    assert session.service.cancel.is_set()
    assert data['controller_id'] not in gateway.sessions


def test_jpeg_dimension_limit(gateway):
    data,token=connect(gateway)
    _,jpeg=cv2.imencode('.jpg',np.zeros((20,160,3),np.uint8))
    with pytest.raises(ValueError):gateway.dispatch('frames',dict(data,frames=[base64.b64encode(jpeg).decode()]),token)


def test_old_decision_expires_and_closed_join_does_not_evict(gateway):
    data,token=connect(gateway)
    gateway.joining=False
    session=gateway.sessions[data['controller_id']]
    session.result={'outcome':'granted','reason':'correct_pin'}
    session.completed_at=time.monotonic()-9
    assert gateway.dispatch('status',data,token)['outcome']=='ready'
    with pytest.raises(PermissionError):gateway.join({'invitation':gateway.profile['invitation']})


def test_disconnect_during_scan_never_returns_grant(gateway):
    data,token=connect(gateway)
    session=gateway.sessions[data['controller_id']]
    session.service.scan=lambda **kwargs: {'outcome':'granted','reason':'correct_pin'}
    session.seen-=10
    gateway.scanning.acquire()
    gateway._scan(session)
    assert session.result['outcome']=='retry'
