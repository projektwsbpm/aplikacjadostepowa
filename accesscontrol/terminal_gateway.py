"""Presentation gateway. All identity, policy and PAD decisions run on the server."""
import base64
import hashlib
import hmac
import json
import secrets
import ssl
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .terminal_transport import PORT, MAX_BODY
from .intercom_discovery import serve_discovery


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def certificate(root):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    root.mkdir(parents=True, exist_ok=True)
    certfile, keyfile = root/'server.pem', root/'server-key.pem'
    if not certfile.exists() or not keyfile.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'FaceAccess Gateway')])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
                .not_valid_after(now+timedelta(days=3650)).sign(key, hashes.SHA256()))
        keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        keyfile.chmod(0o600)
        certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    cert = x509.load_pem_x509_certificate(certfile.read_bytes())
    return certfile, keyfile, cert.fingerprint(hashes.SHA256()).hex()


class RemoteCamera:
    def __init__(self, device):
        self.device = device
        self.lock = threading.Lock()
        self.frame, self.timestamp = None, 0

    def update(self, frame):
        with self.lock:
            self.frame, self.timestamp = frame, time.monotonic()

    def snapshot(self, timeout=3, *, copy_frame=True):
        with self.lock:
            fresh = time.monotonic() - self.timestamp < .75
            frame = self.frame if fresh else None
            return dict(device=self.device, frame=frame.copy() if frame is not None and copy_frame else frame,
                        timestamp=self.timestamp, state='online' if frame is not None else 'unavailable',
                        error='', image_issue=None)


class Session:
    def __init__(self, service, controller_id):
        self.service, self.controller_id = service, controller_id
        self.lock = threading.RLock()
        self.seen = time.monotonic()
        self.heartbeat = 0
        self.health_busy = False
        self.completed_at = 0
        self.last_bell = 0
        self.last_start = 0
        self.result = dict(outcome='ready', reason='Gotowy')
        self.busy = False
        self.sequence = 0
        from .input_guard import StartRequestGuard
        self.guard = StartRequestGuard()

    def status(self):
        with self.lock:
            if self.completed_at and time.monotonic()-self.completed_at > 8:
                self.result = dict(outcome='ready', reason='Gotowy')
                self.completed_at = 0
            pending = self.service.pending
            if pending and time.monotonic() > pending['expires']:
                self.service.cancel_pending('pin_timeout')
                self.result = dict(outcome='denied', reason='pin_timeout')
                self.completed_at = time.monotonic()
            remaining = max(0, pending['expires']-time.monotonic()) if self.service.pending else 0
            return dict(self.result, busy=self.busy, pin_seconds=int(remaining), sequence=self.sequence)


class Gateway:
    def __init__(self, root, factory, notify=lambda message: None):
        self.root, self.factory, self.notify = Path(root), factory, notify
        self.root.mkdir(parents=True, exist_ok=True)
        self.statefile = self.root/'gateway.json'
        self.state = json.loads(self.statefile.read_text('utf-8')) if self.statefile.exists() else dict(invitation=secrets.token_urlsafe(32), devices={})
        atomic_json(self.statefile, self.state)
        cert, key, fingerprint = certificate(self.root)
        self.profile = dict(port=PORT, invitation=self.state['invitation'], certificate_sha256=fingerprint)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_cert_chain(cert, key)
        self.sessions = {}
        self.lock = threading.RLock()
        self.scanning = threading.Lock()  # Shared OpenCV models are never used concurrently.
        self.joining = False
        self.stop = threading.Event()
        self.server = None

    def join(self, data):
        with self.lock:
            if not self.joining or not hmac.compare_digest(str(data.get('invitation', '')), self.state['invitation']):
                raise PermissionError('Dołączanie do prezentacji jest wyłączone lub paczka jest nieaktualna.')
            if len(self.state['devices']) >= 100:
                raise ValueError('Osiągnięto limit 100 manipulatorów prezentacji.')
            cid, token = str(uuid.uuid4()), secrets.token_urlsafe(32)
            self.state['devices'][cid] = dict(digest=hashlib.sha256(token.encode()).hexdigest(), name=str(data.get('name', 'Manipulator'))[:60])
            atomic_json(self.statefile, self.state)
            self.notify('Dołączył manipulator '+self.state['devices'][cid]['name']+' · '+cid)
            return dict(controller_id=cid, token=token)

    def authorize(self, data, token):
        cid = data.get('controller_id')
        if not isinstance(cid, str) or not isinstance(token, str):
            raise PermissionError('Brak tożsamości manipulatora.')
        with self.lock:
            record = self.state['devices'].get(cid)
            if not record or not hmac.compare_digest(record['digest'], hashlib.sha256(token.encode()).hexdigest()):
                raise PermissionError('Nieprawidłowa tożsamość manipulatora.')
            return cid, record

    def dispatch(self, action, data, token):
        if not isinstance(data, dict):
            raise ValueError('Nieprawidłowe żądanie.')
        if action == 'join':
            return self.join(data)
        # Never route a client action to a DB method or let it choose a zone/operator.
        if action not in ('connect', 'status', 'frames', 'start', 'pin', 'cancel', 'bell'):
            raise PermissionError('Operacja niedostępna dla manipulatora.')
        cid, record = self.authorize(data, token)
        with self.lock:
            session = self.sessions.get(cid)
            if session is None:
                if action != 'connect':
                    raise ValueError('Połącz manipulator ponownie.')
                if len(self.sessions) >= 16:
                    raise ValueError('Maksymalnie 16 aktywnych manipulatorów.')
                count = data.get('camera_count')
                if type(count) is not int or count not in (1, 2):
                    raise ValueError('Manipulator wymaga jednej lub dwóch kamer.')
                session = Session(self.factory(cid, record['name'], count), cid)
                self.sessions[cid] = session
            session.seen = time.monotonic()
        svc = session.service
        if action == 'connect':
            return dict(controller_id=cid, camera_count=len(svc.cameras))
        if action == 'frames':
            import cv2
            import numpy as np
            frames = data.get('frames')
            if not isinstance(frames, list) or len(frames) != len(svc.cameras):
                raise ValueError('Nieprawidłowa liczba kamer.')
            decoded = []
            for raw in frames:
                if raw is None:
                    decoded.append(None)
                    continue
                if not isinstance(raw, str) or len(raw)>600_000:
                    raise ValueError('Za duży obraz.')
                encoded = base64.b64decode(raw, validate=True)
                # Check JPEG dimensions before handing untrusted bytes to OpenCV.
                width, height = jpeg_size(encoded)
                if not (32 <= width <= 1280 and 32 <= height <= 1280):
                    raise ValueError('Niedozwolony rozmiar obrazu.')
                frame = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is None:
                    raise ValueError('Nieprawidłowy obraz.')
                decoded.append(frame)
            for camera, frame in zip(svc.cameras, decoded):
                camera.update(frame)
            return {'ok': True}
        with session.lock:
            if action == 'status':
                if time.monotonic()-session.heartbeat > 30 and not session.health_busy:
                    session.heartbeat = time.monotonic()
                    session.health_busy = True
                    threading.Thread(target=self._health, args=(session,), daemon=True).start()
                return session.status()
            if action == 'start':
                if session.guard.press():
                    svc.db.record_event('login_start_spam', {'controller_id':cid}, recipients=('security',))
                if session.busy or svc.pending or time.monotonic()-session.last_start < 2:
                    raise ValueError('Próba już trwa lub została uruchomiona przed chwilą.')
                if not any(c.snapshot()['frame'] is not None for c in svc.cameras):
                    raise ValueError('Brak aktualnego obrazu z kamery. Sprawdź kamerę i połączenie.')
                if not self.scanning.acquire(blocking=False):
                    raise ValueError('Centrala rozpoznaje inną osobę. Spróbuj ponownie za chwilę.')
                session.completed_at = 0
                svc.cancel.clear()
                session.busy = True
                session.sequence += 1
                session.last_start = time.monotonic()
                session.result = dict(outcome='scanning', reason='Skanowanie…')
                threading.Thread(target=self._scan, args=(session,), daemon=True).start()
            elif action == 'pin':
                pin = data.get('pin')
                if session.busy or not isinstance(pin, str) or not pin.isascii() or not pin.isdigit() or not 1<=len(pin)<=32:
                    raise ValueError('Nieprawidłowy PIN lub trwa skanowanie.')
                session.result = svc.submit_pin(pin)
                session.completed_at = time.monotonic()
            elif action == 'cancel':
                svc.cancel.set()
                svc.cancel_pending('cancelled')
                session.result = dict(outcome='retry', reason='cancelled')
                session.completed_at = time.monotonic()
            elif action == 'bell':
                if time.monotonic()-session.last_bell < 3:
                    raise ValueError('Dzwonek został już naciśnięty.')
                session.last_bell = time.monotonic()
                svc.db.record_event('terminal_bell', {'controller_id':cid})
                self.notify('Dzwonek: '+record['name'])
                return {'ok':True}
            return session.status()

    def _health(self, session):
        try:
            session.service.db.health()
        except Exception:
            self.notify("Nie udało się odświeżyć stanu bazy: "+session.controller_id)
        finally:
            session.health_busy = False

    def _scan(self, session):
        try:
            result = session.service.scan(reset_cancel=False)
        except Exception:
            result = dict(outcome='error', reason='Błąd centrali. Sprawdź konfigurację, modele i bazę danych.')
            self.notify('Błąd skanowania: '+session.controller_id)
        finally:
            self.scanning.release()
        with session.lock:
            # A result from a disconnected terminal must not be presented after reconnect.
            if time.monotonic()-session.seen > 5 or self.stop.is_set():
                session.service.cancel_pending('cancelled')
                result = dict(outcome='retry', reason='Utracono połączenie. Rozpocznij nową próbę.')
            session.result, session.busy = result, False
            session.completed_at = time.monotonic() if not session.service.pending else 0

    def start(self, host='0.0.0.0', port=PORT):
        gateway = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass  # Never log PINs, device credentials or frames.
            def do_POST(self):
                try:
                    self.connection.settimeout(10)
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 < length <= MAX_BODY or self.headers.get('Transfer-Encoding'):
                        raise ValueError('Nieprawidłowa długość żądania.')
                    data = json.loads(self.rfile.read(length))
                    if not self.path.startswith('/v1/'):
                        raise PermissionError('Nieznana operacja.')
                    result = gateway.dispatch(self.path[4:], data, self.headers.get('Authorization','').removeprefix('Bearer '))
                    status = 200
                except PermissionError as exc:
                    status, result = 403, {'error':str(exc)}
                except (ValueError, KeyError, TypeError) as exc:
                    status, result = 400, {'error':str(exc)}
                except Exception:
                    status, result = 503, {'error':'Centrala jest niedostępna. Spróbuj ponownie.'}
                raw = json.dumps(result, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header('Content-Type','application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        class Server(ThreadingHTTPServer):
            daemon_threads = True
            # Bound slow requests AND TLS handshakes; accept loop itself never blocks on TLS.
            slots = threading.BoundedSemaphore(32)
            def handle_error(self, request, address):
                pass  # A peer may close immediately after checking its certificate pin.
            def process_request(self, request, address):
                if not self.slots.acquire(False):
                    request.close()
                    return
                super().process_request(request, address)
            def process_request_thread(self, request, address):
                try:
                    request.settimeout(10)
                    request = gateway.context.wrap_socket(request, server_side=True)
                    super().process_request_thread(request, address)
                except (OSError, ssl.SSLError):
                    request.close()
                finally:
                    self.slots.release()
        self.server = Server((host,port), Handler)
        self.profile['port'] = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=serve_discovery, args=(self.profile['port'], self.state['invitation'], self.stop, lambda kind,msg:self.notify(msg)), daemon=True).start()
        threading.Thread(target=self._maintenance, daemon=True).start()

    def _maintenance(self):
        while not self.stop.wait(1):
            with self.lock:
                for cid, session in list(self.sessions.items()):
                    if time.monotonic()-session.seen > 5:
                        session.service.cancel.set()
                        with session.lock:
                            try: session.service.cancel_pending('cancelled')
                            except Exception: pass
                            if not session.busy:
                                self.sessions.pop(cid, None)
                    else:
                        with session.lock:
                            try: session.status()
                            except Exception: pass

    def close(self):
        self.stop.set()
        with self.lock:
            for session in self.sessions.values():
                session.service.cancel.set()
                try: session.service.cancel_pending('cancelled')
                except Exception: pass
        if self.server:
            self.server.shutdown()
            self.server.server_close()


def jpeg_size(data):
    """Read baseline/progressive JPEG SOF without allocating the decoded bitmap."""
    if data[:2] != b'\xff\xd8':
        raise ValueError('Wymagany JPEG.')
    pos = 2
    while pos+4 <= len(data):
        if data[pos] != 255:
            break
        marker = data[pos+1]
        pos += 2
        if marker == 255:
            pos -= 1
            continue
        size = int.from_bytes(data[pos:pos+2], 'big')
        if size < 2 or pos+size > len(data):
            break
        if marker in (0xC0,0xC1,0xC2):
            if size < 8:
                break
            return int.from_bytes(data[pos+5:pos+7],'big'), int.from_bytes(data[pos+3:pos+5],'big')
        pos += size
    raise ValueError('Nieprawidłowy nagłówek JPEG.')


def sql_factory(config, password, root):
    from .database import Database
    from .resilient import ResilientDatabase
    from .sd_card import VirtualSD
    from .service import AccessService
    sql = Database(config, password)
    sql.test()
    sql.ensure_edge_schema()
    models = AccessService(None, {})
    models.load_models()
    def factory(cid, name, count):
        sql.heartbeat(cid, name)
        devices = []
        with sql.transaction() as cur:
            sql.lock(cur, 'FaceAccessControl.Cameras')
            for i in range(count):
                identifier = 'terminal:'+cid+':'+str(i)
                row = cur.execute('SELECT id FROM dbo.cameras WHERE device_identifier=?', identifier).fetchone()
                camera_id = row[0] if row else cur.execute('INSERT dbo.cameras(name,device_identifier,capture_backend) OUTPUT INSERTED.id VALUES (?,?,?)', name+f' / {i+1}', identifier, 'HTTPS').fetchval()
                devices.append(dict(id=camera_id, name=name+f' / {i+1}', identifier=identifier))
        cfg = dict(config, controller_id=cid, controller_name=name, single_camera_test=count==1)
        for flag in ('simulate_db_failure','simulate_sd_failure','simulate_sd_full','simulate_controller_offline'):
            cfg[flag] = False
        identity = hashlib.sha256((config['server']+'|'+config['database']+'|'+cid).encode()).hexdigest()
        db = ResilientDatabase(sql, cfg, card=VirtualSD(Path(root)/'cards'/identity, identity))
        db.refresh_source(force=True)
        svc = AccessService(db,cfg)
        svc.engine, svc.antispoof = models.engine, models.antispoof
        svc.cameras = [RemoteCamera(device) for device in devices]
        return svc
    return factory
