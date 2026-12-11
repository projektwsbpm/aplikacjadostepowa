"""SQL Server persistence and authorization. Every write uses a transaction."""
import json
import base64
import ctypes
from datetime import datetime
import re
import sys
import threading
from contextlib import contextmanager
import numpy as np
import pyodbc
from .config import APP_DIR, DEFAULT_SETTINGS, PERMISSIONS, resource_path, NEUTRAL_TEMPLATE_LIMIT, SMILE_TEMPLATE_LIMIT, effective_settings
from .power import power_event_details, POWER_EVENTS
from .demo_roles import SERVICE_EVENTS, SECURITY_ALERTS
from .face_conflicts import check_face_conflicts, name_key
from .availability import available, key as availability_key, validate_policy
from .service_access import expanded_alert
from .rules import HASHER, validate_pin, verify_pin, validate_settings


def rows(cursor):
    columns = [c[0] for c in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def escape_odbc(value):
    return '{' + str(value).replace('}', '}}') + '}'


def write_sql_diagnostic(config, stage, error=None, status='failure'):
    """Persist safe connection metadata; never write passwords or full DSNs."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    path=APP_DIR/'sql-connection.log'
    cfg=dict(config or {})
    try: drivers=', '.join(pyodbc.drivers()) or '(brak wykrytych sterowników)'
    except Exception: drivers='(nie można odczytać listy sterowników)'
    lines=[
        datetime.now().astimezone().isoformat(timespec='seconds')+' SQL connection '+status,
        'stage='+str(stage),
        'server='+str(cfg.get('server','')),
        'database='+str(cfg.get('database','')),
        'driver='+str(cfg.get('driver','ODBC Driver 18 for SQL Server')),
        'integrated='+str(bool(cfg.get('integrated',True))),
        'trust_certificate='+str(bool(cfg.get('trust_certificate',False))),
        'username='+str(cfg.get('username','')),
        'installed_drivers='+drivers,
        'exception_type='+ (type(error).__name__ if error is not None else ''),
        'exception='+ (str(error) if error is not None else ''),
        '',
    ]
    with path.open('a',encoding='utf-8',buffering=1) as trace: trace.write('\n'.join(lines))
    return path


def sql_failure_reason(error):
    text=str(error).lower()
    if '18456' in text or 'login failed' in text:
        return 'SQL Server odrzucił logowanie. Dokładny powód odmowy (State i Reason) jest w logu SQL Server'
    if any(code in text for code in ('08001','08004','08s01','hyt00','hyt01','10060','10061','11001')):
        return 'serwer SQL jest niedostępny albo firewall blokuje port; sprawdź nazwę serwera, port i reguły zapory'
    if 'driver' in text and ('not found' in text or 'does not exist' in text): return 'brak zainstalowanego sterownika ODBC'
    if 'login failed' in text or 'password' in text or 'authentication' in text: return 'odrzucone logowanie lub niepoprawne dane uwierzytelniające'
    if 'certificate' in text or 'ssl' in text or 'tls' in text: return 'problem z certyfikatem/TLS'
    if 'timeout' in text or 'timed out' in text: return 'przekroczony czas połączenia — serwer, zapora lub port'
    if 'server' in text and ('not found' in text or 'does not exist' in text or 'unreachable' in text): return 'serwer SQL jest niedostępny albo nazwa jest niepoprawna'
    return 'sterownik SQL zwrócił błąd — szczegóły poniżej'


class Database:
    def __init__(self, config, password=''):
        self.config = dict(config)
        self.password = password
        self._login_lock=threading.Lock()
        self._login_error=None
        self._connected_once=False

    @contextmanager
    def _com_scope(self):
        """Keep COM initialized for the complete ODBC operation on Windows.

        Initializing COM only around ``pyodbc.connect`` and uninitializing it
        before the returned connection is used can crash the Windows ODBC
        stack (especially after a failed connection is retried).  The scope
        therefore covers cursor work, commit/rollback and close.
        """
        initialized=False
        if sys.platform=='win32':
            ole32=ctypes.windll.ole32
            initialized=ole32.CoInitializeEx(None,0)>=0
        try:
            yield
        finally:
            if initialized:
                ole32.CoUninitialize()

    def connect(self, master=False, autocommit=False):
        with self._login_lock:
            if not self.config.get('integrated',True) and not self.password:
                raise RuntimeError('Nie można połączyć z SQL. Brak hasła — pominięto połączenie.')
            if self._login_error:
                raise RuntimeError(self._login_error)
            return self._connect(master,autocommit)

    def _connect(self, master, autocommit):
        cfg = self.config
        parts = {'DRIVER': cfg.get('driver', 'ODBC Driver 18 for SQL Server'),
                 'SERVER': cfg['server'], 'DATABASE': 'master' if master else cfg['database'],
                 'Encrypt': 'yes', 'TrustServerCertificate': 'yes' if cfg.get('trust_certificate') else 'no'}
        if cfg.get('integrated', True):
            parts['Trusted_Connection'] = 'yes'
        else:
            parts.update(UID=cfg['username'], PWD=self.password)
        stage='master' if master else 'database'
        write_sql_diagnostic(cfg,stage,status='started')
        try:
            connection = pyodbc.connect(';'.join(k + '=' + escape_odbc(v) for k, v in parts.items()),
                                        timeout=5, autocommit=autocommit)
        except Exception as exc:
            path=write_sql_diagnostic(cfg,stage,exc)
            sqlstate=str(exc.args[0]) if exc.args else ''
            if sqlstate=='28000' or '18456' in str(exc) or 'login failed' in str(exc).lower():
                username=cfg.get('username') if not cfg.get('integrated',True) else None
                account=f' użytkownika „{username}”' if username else ''
                self._login_error=f'Nie można połączyć z SQL. Serwer odrzucił logowanie{account}. Ponów ręcznie przez „Połącz / sprawdź”.'
                raise RuntimeError(self._login_error) from exc
            reason=sql_failure_reason(exc)
            message=f'Nie można połączyć z SQL. Przyczyna: {reason}. Szczegóły sterownika: {exc} [log: {path}]'
            if not cfg.get('integrated',True) and not self._connected_once:
                message+=' Ponów ręcznie przez „Połącz / sprawdź”.'
                self._login_error=message
            raise RuntimeError(message) from exc
        self._connected_once=True
        connection.timeout = 10
        write_sql_diagnostic(cfg,stage,status='connected')
        return connection

    @contextmanager
    def transaction(self):
        with self._com_scope():
            connection = self.connect()
            try:
                cursor = connection.cursor()
                cursor.execute('SET XACT_ABORT ON; IF @@TRANCOUNT=0 BEGIN TRANSACTION')
                yield cursor
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def read(self, sql, *parameters):
        with self.transaction() as cur:
            return rows(cur.execute(sql, *parameters))

    @staticmethod
    def lock(cur, name):
        result = cur.execute("DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=?, "
                             "@LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=10000; SELECT @r", name).fetchval()
        if result < 0:
            raise RuntimeError('Database operation is busy. Retry shortly.')

    @staticmethod
    def authorize(cur, operator, permission):
        found = cur.execute('''SELECT 1 FROM dbo.operators o
            JOIN dbo.role_permissions rp ON rp.role_id=o.role_id
            JOIN dbo.permissions p ON p.id=rp.permission_id
            WHERE o.id=? AND o.is_active=1 AND p.code=?''', operator, permission).fetchone()
        if not found:
            raise PermissionError('The selected operator does not have permission: ' + permission)

    @staticmethod
    def event(cur, kind, details, operator=None, user=None, attempt=None, camera=None, severity='info', recipients=()):
        eid = cur.execute('''INSERT dbo.system_events(event_type,severity,operator_id,subject_user_id,
            access_attempt_id,camera_id,details_json) OUTPUT INSERTED.id VALUES (?,?,?,?,?,?,?)''',
            kind, severity, operator, user, attempt, camera, json.dumps(details, ensure_ascii=False)).fetchval()
        for recipient in recipients:
            cur.execute("INSERT dbo.notifications(event_id,recipient_type,channel,status) VALUES (?,?,'diagnostics','simulated')", eid, recipient)
        return eid

    def test(self):
        return self.read('SELECT DB_NAME() AS database_name, @@VERSION AS server_version')[0]

    def initialize(self, operator=None, create_database=False, progress=None):
        report=progress or (lambda message:None)
        report('SQL: sprawdzanie parametrów inicjalizacji.')
        name = self.config['database']
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,127}', name):
            raise ValueError('Database name must use letters, digits and underscores, starting with a letter.')
        if create_database:
            report('SQL: sprawdzanie istnienia bazy w master.')
            with self._com_scope():
                with self.connect(master=True, autocommit=True) as connection:
                    if not connection.execute('SELECT 1 FROM sys.databases WHERE name=?', name).fetchone():
                        connection.execute('CREATE DATABASE [' + name + ']')
        report('SQL: łączenie z bazą i rozpoczęcie transakcji.')
        with self.transaction() as cur:
            report('SQL: uzyskiwanie blokady schematu.')
            self.lock(cur, 'FaceAccessControl.Schema')
            report('SQL: sprawdzanie uprawnień operatora w istniejącej bazie.')
            if cur.execute("SELECT OBJECT_ID('dbo.operators','U')").fetchval() is not None:
                if cur.execute('SELECT COUNT(*) FROM dbo.operators').fetchval():
                    self.authorize(cur, operator, 'settings.manage')
            report('SQL: aktualizacja schematu — 001_schema.')
            cur.execute(resource_path('sql/001_schema.sql').read_text(encoding='utf-8'))
            report('SQL: aktualizacja schematu — 002_edge.')
            cur.execute(resource_path('sql/002_edge.sql').read_text(encoding='utf-8'))
            report('SQL: aktualizacja schematu — 003_zones.')
            cur.execute(resource_path('sql/003_zones.sql').read_text(encoding='utf-8'))
            report('SQL: uzupełnianie brakujących ról i ustawień; zachowanie istniejących danych.')
            self.seed_zone_permissions(cur)
            for code, description in PERMISSIONS.items():
                cur.execute('IF NOT EXISTS(SELECT 1 FROM dbo.permissions WHERE code=?) INSERT dbo.permissions(code,description) VALUES (?,?)', code, code, description)
            builtin = {'Administrator': list(PERMISSIONS), 'Reception': ['reception.control'],
                       'Service': ['service.mode'], 'Viewer': ['history.view']}
            for name, codes in builtin.items():
                role = cur.execute('SELECT id FROM dbo.roles WHERE name=?', name).fetchval()
                if role is None:
                    role = cur.execute('INSERT dbo.roles(name,description,is_builtin) OUTPUT INSERTED.id VALUES (?,?,1)', name, 'Built-in demonstration role').fetchval()
                    for code in codes:
                        cur.execute('INSERT dbo.role_permissions(role_id,permission_id) SELECT ?,id FROM dbo.permissions WHERE code=?', role, code)
            if not cur.execute('SELECT COUNT(*) FROM dbo.operators').fetchval():
                for login, role_name in [('admin','Administrator'),('reception','Reception'),('service','Service'),('viewer','Viewer')]:
                    cur.execute('INSERT dbo.operators(login,display_name,role_id) SELECT ?,?,id FROM dbo.roles WHERE name=?',login,role_name,role_name)
            self.seed_demo_roles(cur)
            if not cur.execute('SELECT COUNT(*) FROM dbo.settings_revisions').fetchval():
                self.write_settings(cur, DEFAULT_SETTINGS, None)
            self.event(cur, 'schema_initialized', {'version': 1}, operator=operator)
            report('SQL: zatwierdzanie transakcji inicjalizacji.')

    @staticmethod
    def write_settings(cur, settings, operator):
        revision = cur.execute('INSERT dbo.settings_revisions(operator_id,settings_json) OUTPUT INSERTED.id VALUES (?,?)', operator, json.dumps(settings)).fetchval()
        for key, value in settings.items():
            encoded = json.dumps({'value': value})
            kind = 'integer' if isinstance(value, int) else 'decimal'
            cur.execute('''UPDATE dbo.system_settings SET value_json=?,value_type=?,revision_id=?,
                updated_at=SYSUTCDATETIME(),updated_by=? WHERE setting_key=?;
                IF @@ROWCOUNT=0 INSERT dbo.system_settings(setting_key,value_json,value_type,revision_id,updated_by) VALUES (?,?,?,?,?)''',
                encoded, kind, revision, operator, key, key, encoded, kind, revision, operator)
        return revision

    def settings(self):
        data = self.read('SELECT TOP(1) id,settings_json FROM dbo.settings_revisions ORDER BY id DESC')
        if not data:
            raise RuntimeError('Initialize the database first.')
        return data[0]['id'], effective_settings(json.loads(data[0]['settings_json']))

    def save_settings(self, operator, settings):
        validate_settings(settings)
        with self.transaction() as cur:
            self.authorize(cur, operator, 'settings.manage')
            self.lock(cur, 'FaceAccessControl.Settings')
            old = cur.execute('SELECT TOP(1) settings_json FROM dbo.settings_revisions ORDER BY id DESC').fetchval()
            revision = self.write_settings(cur, settings, operator)
            self.event(cur, 'settings_changed', {'before': json.loads(old), 'after': settings, 'revision': revision}, operator)

    def operators(self):
        return self.read('''SELECT o.id,o.login,o.display_name,r.name AS role_name FROM dbo.operators o
            JOIN dbo.roles r ON r.id=o.role_id WHERE o.is_active=1 ORDER BY o.id''')

    def permissions(self, operator):
        return {r['code'] for r in self.read('''SELECT p.code FROM dbo.operators o
            JOIN dbo.role_permissions rp ON rp.role_id=o.role_id JOIN dbo.permissions p ON p.id=rp.permission_id
            WHERE o.id=? AND o.is_active=1''', operator)}

    @staticmethod
    def seed_zone_permissions(cur):
        cur.execute(resource_path('sql/008_custom_zones.sql').read_text(encoding='utf-8'))
        cur.execute(resource_path('sql/009_availability.sql').read_text(encoding='utf-8'))
        for code in ('users.zones','controllers.zones','zones.manage'):
            cur.execute('IF NOT EXISTS(SELECT 1 FROM dbo.permissions WHERE code=?) INSERT dbo.permissions(code,description) VALUES (?,?)',code,code,PERMISSIONS[code])
            cur.execute("INSERT dbo.role_permissions(role_id,permission_id) SELECT r.id,p.id FROM dbo.roles r CROSS JOIN dbo.permissions p WHERE r.is_builtin=1 AND r.name='Administrator' AND p.code=? AND NOT EXISTS(SELECT 1 FROM dbo.role_permissions rp WHERE rp.role_id=r.id AND rp.permission_id=p.id)",code)

    @staticmethod
    def seed_demo_roles(cur):
        cur.execute(resource_path('sql/004_demo_roles.sql').read_text(encoding='utf-8'))
        cur.execute(resource_path('sql/007_remove_non_grata.sql').read_text(encoding='utf-8'))
        for code in ('history.view','service.mode','security.alerts','reception.control'):
            cur.execute('IF NOT EXISTS(SELECT 1 FROM dbo.permissions WHERE code=?) INSERT dbo.permissions(code,description) VALUES (?,?)',
                        code,code,PERMISSIONS[code])
        cur.execute("""INSERT dbo.role_permissions(role_id,permission_id)
            SELECT r.id,p.id FROM dbo.roles r CROSS JOIN dbo.permissions p
            WHERE r.is_builtin=1 AND r.name='Administrator' AND p.code IN ('service.mode','security.alerts','reception.control')
            AND NOT EXISTS(SELECT 1 FROM dbo.role_permissions WHERE role_id=r.id AND permission_id=p.id)""")
        cur.execute("""INSERT dbo.role_permissions(role_id,permission_id)
            SELECT r.id,p.id FROM dbo.roles r CROSS JOIN dbo.permissions p
            WHERE r.is_builtin=1 AND r.name='Reception' AND p.code='reception.control'
            AND NOT EXISTS(SELECT 1 FROM dbo.role_permissions WHERE role_id=r.id AND permission_id=p.id)""")
        cur.execute("""DELETE rp FROM dbo.role_permissions rp
            JOIN dbo.roles r ON r.id=rp.role_id JOIN dbo.permissions p ON p.id=rp.permission_id
            WHERE r.is_builtin=1 AND r.name='Reception' AND p.code IN ('users.view','history.view')""")
        for name,login,title,codes in (
                ('Service','service','Serwis',('service.mode',)),
                ('Security','security','Ochrona',('history.view','security.alerts'))):
            role=cur.execute('SELECT id,is_builtin FROM dbo.roles WHERE name=?',name).fetchone()
            if role is None:
                role_id=cur.execute('INSERT dbo.roles(name,is_builtin) OUTPUT INSERTED.id VALUES (?,1)',name).fetchval()
            elif role[1]:
                role_id=role[0]
            else:
                suffix=1
                while role and not role[1]:
                    role=cur.execute('SELECT id,is_builtin FROM dbo.roles WHERE name=?',f'{name} (Demo {suffix})').fetchone()
                    suffix+=1
                role_id=role[0] if role else cur.execute(
                    'INSERT dbo.roles(name,is_builtin) OUTPUT INSERTED.id VALUES (?,1)',f'{name} (Demo {suffix-1})').fetchval()
            marks=','.join('?' for _ in codes)
            cur.execute(f'DELETE dbo.role_permissions WHERE role_id=? AND permission_id NOT IN (SELECT id FROM dbo.permissions WHERE code IN ({marks}))',
                        role_id,*codes)
            for code in codes:
                cur.execute("""INSERT dbo.role_permissions(role_id,permission_id) SELECT ?,p.id FROM dbo.permissions p
                    WHERE p.code=? AND NOT EXISTS(SELECT 1 FROM dbo.role_permissions WHERE role_id=? AND permission_id=p.id)""",
                    role_id,code,role_id)
            if not cur.execute('SELECT 1 FROM dbo.operators WHERE role_id=? AND is_active=1',role_id).fetchone():
                candidate=login
                suffix=1
                while cur.execute('SELECT 1 FROM dbo.operators WHERE login=?',candidate).fetchone():
                    suffix+=1
                    candidate=f'{login}-{suffix}'
                cur.execute('INSERT dbo.operators(login,display_name,role_id) VALUES (?,?,?)',candidate,title,role_id)

    @staticmethod
    def read_availability(cur):
        return {r[0]:json.loads(r[1]) for r in cur.execute('SELECT controller_key,policy_json FROM dbo.controller_availability')}

    def availability_policies(self, operator):
        with self.transaction() as cur:
            self.authorize(cur,operator,'settings.manage')
            return self.read_availability(cur)

    def availability_controllers(self, operator):
        with self.transaction() as cur:
            self.authorize(cur,operator,'settings.manage')
            return rows(cur.execute('SELECT CONVERT(varchar(36),controller_id) AS controller_id,name FROM dbo.controller_heartbeats ORDER BY name'))

    def save_availability(self, operator, controllers, policy):
        targets={availability_key(c) for c in controllers}
        if not targets or ('*' in targets and len(targets)>1):
            raise ValueError('Wybierz wszystkie lub konkretne manipulatory.')
        clean=validate_policy(policy) if policy is not None else None
        with self.transaction() as cur:
            self.authorize(cur,operator,'settings.manage')
            self.lock(cur,'FaceAccessControl.Credentials')
            for target in targets:
                if target!='*' and not cur.execute('SELECT 1 FROM dbo.controller_heartbeats WHERE controller_id=?',target).fetchone():
                    raise ValueError('Nieznany manipulator.')
            # Applying a global policy replaces prior individual policies, as explicitly requested.
            if '*' in targets: cur.execute('DELETE dbo.controller_availability')
            for target in targets:
                cur.execute('DELETE dbo.controller_availability WHERE controller_key=?',target)
                if clean is not None:
                    cur.execute('INSERT dbo.controller_availability(controller_key,policy_json) VALUES (?,?)',target,json.dumps(clean))
            self.event(cur,'availability_changed',{'controllers':sorted(targets),'policy':clean},operator)

    def zones(self):
        return self.read('SELECT id,name FROM dbo.access_zones ORDER BY id')

    def create_zone(self,operator,name):
        from .zones import validate_zone_name
        name=validate_zone_name(name)
        with self.transaction() as cur:
            self.authorize(cur,operator,'zones.manage')
            self.lock(cur,'FaceAccessControl.Credentials')
            existing=rows(cur.execute('SELECT id,name FROM dbo.access_zones'))
            if any(row['name'].strip().casefold()==name.casefold() for row in existing):
                raise ValueError('Strefa o takiej nazwie już istnieje.')
            zone_id=max((row['id'] for row in existing),default=3)+1
            cur.execute('INSERT dbo.access_zones(id,name) VALUES (?,?)',zone_id,name)
            self.event(cur,'zone_created',{'zone_id':zone_id,'name':name},operator)
            return zone_id

    def controllers(self, operator):
        with self.transaction() as cur:
            self.authorize(cur,operator,'controllers.zones')
            return rows(cur.execute('SELECT c.controller_id,c.name,z.zone_id AS zone_id FROM dbo.controller_heartbeats c LEFT JOIN dbo.controller_zones z ON z.controller_id=c.controller_id ORDER BY c.name'))

    def save_controller_zone(self, operator, controller_id, zone_id):
        with self.transaction() as cur:
            self.authorize(cur,operator,'controllers.zones')
            self.lock(cur,'FaceAccessControl.Credentials')
            controller=cur.execute('SELECT c.name,z.zone_id FROM dbo.controller_heartbeats c LEFT JOIN dbo.controller_zones z ON z.controller_id=c.controller_id WHERE c.controller_id=?',controller_id).fetchone()
            if not controller or (zone_id is not None and not cur.execute('SELECT 1 FROM dbo.access_zones WHERE id=?',zone_id).fetchone()):
                raise ValueError('Wybierz zarejestrowany manipulator i strefę.')
            if zone_id is None:
                cur.execute('DELETE dbo.controller_zones WHERE controller_id=?',controller_id)
            else:
                cur.execute('UPDATE dbo.controller_zones SET zone_id=? WHERE controller_id=?; IF @@ROWCOUNT=0 INSERT dbo.controller_zones VALUES (?,?)',zone_id,controller_id,controller_id,zone_id)
            actor=cur.execute('SELECT display_name,login FROM dbo.operators WHERE id=?',operator).fetchone()
            self.event(cur,'controller_zone_changed',{'controller_id':str(controller_id),
                'controller_name':controller[0],'previous_zone_id':controller[1],'zone_id':zone_id,
                'zone_name':cur.execute('SELECT name FROM dbo.access_zones WHERE id=?',zone_id).fetchval() if zone_id else None,
                'previous_zone_name':cur.execute('SELECT name FROM dbo.access_zones WHERE id=?',controller[1]).fetchval() if controller[1] else None,
                'operator_name':actor[0],'operator_login':actor[1]},operator)

    def save_user_zones(self, operator, user, zones):
        with self.transaction() as cur:
            self.authorize(cur,operator,'users.zones')
            self.lock(cur,'FaceAccessControl.Credentials')
            if not cur.execute("SELECT 1 FROM dbo.users WHERE id=? AND status<>'deleted'",user).fetchone():
                raise ValueError('Person no longer exists.')
            self.write_user_zones(cur,operator,user,zones)

    def write_user_zones(self,cur,operator,user,zones):
        zones=sorted(set(zones))
        known={row[0] for row in cur.execute('SELECT id FROM dbo.access_zones')}
        if any(z not in known for z in zones):raise ValueError('Nieprawidłowa strefa.')
        cur.execute('DELETE dbo.user_zones WHERE user_id=?',user)
        for z in zones:cur.execute('INSERT dbo.user_zones VALUES (?,?)',user,z)
        self.event(cur,'user_zones_changed',{'zone_ids':zones},operator,user)

    def people(self, operator):
        with self.transaction() as cur:
            self.authorize(cur, operator, 'users.view')
            return rows(cur.execute("SELECT id,first_name,last_name,status,(SELECT STRING_AGG(CONVERT(varchar(10),zone_id),',') FROM dbo.user_zones WHERE user_id=dbo.users.id) AS zone_ids FROM dbo.users WHERE status<>'deleted' ORDER BY id"))

    @staticmethod
    def check_enrollment(cur, model, embedding, user, approved, person_name, *, rename=False):
        settings = cur.execute('SELECT TOP(1) settings_json FROM dbo.settings_revisions ORDER BY id DESC').fetchval()
        threshold = json.loads(settings).get('face_grant_threshold', DEFAULT_SETTINGS['face_grant_threshold'])
        templates = cur.execute("""SELECT u.id,u.first_name,u.last_name,f.embedding
            FROM dbo.face_templates f JOIN dbo.users u ON u.id=f.user_id
            WHERE f.model_identifier=? AND u.status<>'deleted' AND u.id<>?""", model, user or 0)
        return check_face_conflicts(embedding, templates, threshold, approved, person_name=person_name, rename=rename)

    def save_person(self, operator, first, last, status='active', user=None, pin=None, model=None, embedding=None, zones=None, *, approved=()):
        if not first.strip() or not last.strip() or status not in ('active','blocked'):
            raise ValueError('Provide first name, last name and a valid status.')
        editing = user is not None
        if not editing:
            if pin is None:
                raise ValueError('Nowa osoba musi mieć PIN.')
            embedding=self.validate_embeddings(model,embedding)
        if pin is not None:
            validate_pin(pin)
        with self.transaction() as cur:
            self.authorize(cur, operator, 'users.edit' if user else 'users.create')
            self.lock(cur, 'FaceAccessControl.Credentials')
            if user:
                previous = cur.execute("SELECT first_name,last_name FROM dbo.users WHERE id=? AND status<>'deleted'",user).fetchone()
                if previous and name_key(*previous) != name_key(first,last):
                    stored = cur.execute('SELECT model_identifier,embedding FROM dbo.face_templates WHERE user_id=?',user).fetchall()
                    for stored_model, blob in stored:
                        self.check_enrollment(cur, stored_model, np.frombuffer(blob,dtype='<f4'), user, (),
                                              (first,last), rename=True)
                cur.execute("UPDATE dbo.users SET first_name=?,last_name=?,status=?,updated_at=SYSUTCDATETIME() WHERE id=? AND status<>'deleted'", first.strip(), last.strip(), status, user)
                if cur.rowcount != 1:
                    raise ValueError('Person no longer exists.')
            else:
                matches = self.check_enrollment(cur, model, embedding, None, approved, (first,last))
                user = cur.execute('INSERT dbo.users(first_name,last_name,status) OUTPUT INSERTED.id VALUES (?,?,?)', first.strip(), last.strip(), status).fetchval()
            if zones is not None:
                self.authorize(cur,operator,'users.zones')
                self.write_user_zones(cur,operator,user,zones)
            elif not editing:
                try:
                    self.authorize(cur,operator,'users.zones')
                    initial_zones=[1]
                except PermissionError:
                    initial_zones=[]
                self.write_user_zones(cur,operator,user,initial_zones)
            if pin is not None:
                if editing:
                    self.authorize(cur, operator, 'pins.change')
                self.set_pin_in_transaction(cur, user, pin)
            if not editing:
                self.write_templates(cur,operator,user,model,embedding,matches)
            self.event(cur, 'person_saved', {'status': status}, operator, user)
        return user

    @staticmethod
    def require_available_pin(cur, user, pin):
        validate_pin(pin)
        for row in cur.execute('SELECT user_id,pin_verifier FROM dbo.user_credentials').fetchall():
            if row[0] != user and verify_pin(row[1], pin):
                raise ValueError('This PIN is already assigned. Choose another code.')

    def check_registration_pin(self, operator, pin):
        with self.transaction() as cur:
            self.authorize(cur, operator, 'users.create')
            self.require_available_pin(cur, None, pin)

    @staticmethod
    def set_pin_in_transaction(cur, user, pin):
        Database.require_available_pin(cur, user, pin)
        encoded = HASHER.hash(pin)
        cur.execute('''UPDATE dbo.user_credentials SET pin_verifier=?,changed_at=SYSUTCDATETIME() WHERE user_id=?;
            IF @@ROWCOUNT=0 INSERT dbo.user_credentials(user_id,pin_verifier) VALUES (?,?)''', encoded,user,user,encoded)

    def change_pin(self, operator, user, pin):
        validate_pin(pin)
        with self.transaction() as cur:
            self.authorize(cur, operator, 'pins.change')
            self.lock(cur, 'FaceAccessControl.Credentials')
            if not cur.execute("SELECT 1 FROM dbo.users WHERE id=? AND status<>'deleted'",user).fetchone():
                raise ValueError('Person no longer exists.')
            self.set_pin_in_transaction(cur,user,pin)
            self.event(cur,'pin_changed',{},operator,user)

    def test_pin(self, operator, user, pin):
        with self.transaction() as cur:
            self.authorize(cur,operator,'pins.test')
            row=cur.execute('SELECT pin_verifier FROM dbo.user_credentials WHERE user_id=?',user).fetchone()
            result=bool(row and verify_pin(row[0],pin))
            self.event(cur,'pin_tested',{'matches':result},operator,user)
            return result

    def delete_person(self, operator, user):
        with self.transaction() as cur:
            self.authorize(cur,operator,'users.delete')
            self.lock(cur,'FaceAccessControl.Credentials')
            cur.execute('DELETE dbo.user_credentials WHERE user_id=?',user)
            cur.execute('DELETE dbo.face_templates WHERE user_id=?',user)
            cur.execute("UPDATE dbo.users SET status='deleted',first_name='Deleted',last_name='Person',deleted_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME() WHERE id=?",user)
            self.event(cur,'person_deleted',{},operator,user)

    @staticmethod
    def validate_embeddings(model,embedding):
        if not isinstance(model,str) or not model.strip() or embedding is None:
            raise ValueError('Najpierw dodaj twarz. Osoba nie została zapisana.')
        try:
            batch=np.asarray(embedding,dtype=np.float32)
            if batch.ndim==1:
                batch=batch[None,:]
            norms=np.linalg.norm(batch,axis=-1)
            if (batch.ndim==2 and 1<=batch.shape[0]<=NEUTRAL_TEMPLATE_LIMIT+SMILE_TEMPLATE_LIMIT and 1<=batch.shape[1]<=4096
                    and np.all(np.isfinite(norms)) and np.all(norms>0)):
                return batch
        except (ValueError,TypeError):
            pass
        raise ValueError('Niepoprawny wzorzec twarzy. Dodaj twarz ponownie.')

    def write_templates(self,cur,operator,user,model,embeddings,matches):
        for embedding in embeddings:
            cur.execute("""INSERT dbo.face_templates(user_id,model_identifier,embedding,embedding_format,embedding_dimension)
                VALUES (?,?,?,'float32-le',?)""",user,model,embedding.astype('<f4').tobytes(),int(embedding.size))
        self.event(cur,'face_enrolled',{'model':model,'template_count':len(embeddings),
                                        'accepted_face_matches':matches},operator,user)

    def enroll(self, operator, user, model, embedding, *, approved=()):
        embedding=self.validate_embeddings(model,embedding)
        with self.transaction() as cur:
            self.authorize(cur,operator,'users.edit')
            self.lock(cur,'FaceAccessControl.Credentials')
            person_name = cur.execute("SELECT first_name,last_name FROM dbo.users WHERE id=? AND status<>'deleted'",user).fetchone()
            if not person_name:
                raise ValueError('Person no longer exists.')
            matches = self.check_enrollment(cur, model, embedding, user, approved, person_name)
            cur.execute('DELETE dbo.face_templates WHERE user_id=? AND model_identifier=?',user,model)
            self.write_templates(cur,operator,user,model,embedding,matches)

    def templates(self, model):
        return self.read('''SELECT f.user_id,f.embedding,f.embedding_dimension,u.status FROM dbo.face_templates f
            JOIN dbo.users u ON u.id=f.user_id WHERE f.model_identifier=? AND u.status<>'deleted' ''',model)

    def roles(self):
        return self.read('SELECT id,name,is_builtin FROM dbo.roles ORDER BY id')

    def role_codes(self, role):
        return {x['code'] for x in self.read('SELECT p.code FROM dbo.role_permissions rp JOIN dbo.permissions p ON p.id=rp.permission_id WHERE rp.role_id=?',role)}

    def save_role(self, operator, name, codes, role=None):
        if not name.strip() or not set(codes)<=set(PERMISSIONS):
            raise ValueError('Invalid role name or permissions.')
        if 'users.zones' in codes and 'users.view' not in codes:
            raise ValueError('Przypisywanie stref wymaga też uprawnienia Podgląd osób.')
        with self.transaction() as cur:
            self.authorize(cur,operator,'roles.manage')
            self.lock(cur,'FaceAccessControl.Roles')
            ids={r['code']:r['id'] for r in rows(cur.execute('SELECT id,code FROM dbo.permissions'))}
            chosen={ids[x] for x in codes}
            if role:
                if cur.execute('SELECT is_builtin FROM dbo.roles WHERE id=?',role).fetchval():
                    raise ValueError('Built-in roles are read-only. Create a custom role.')
                cur.execute('UPDATE dbo.roles SET name=? WHERE id=?',name.strip(),role)
                cur.execute('DELETE dbo.role_permissions WHERE role_id=?',role)
            else:
                role=cur.execute('INSERT dbo.roles(name) OUTPUT INSERTED.id VALUES (?)',name.strip()).fetchval()
            for pid in chosen:
                cur.execute('INSERT dbo.role_permissions VALUES (?,?)',role,pid)
            self.event(cur,'role_saved',{'role_id':role,'permissions':sorted(codes)},operator)

    def delete_role(self, operator, role):
        with self.transaction() as cur:
            self.authorize(cur,operator,'roles.manage')
            self.lock(cur,'FaceAccessControl.Roles')
            row=cur.execute('SELECT name,is_builtin FROM dbo.roles WHERE id=?',role).fetchone()
            if row is None:
                raise ValueError('Wybrana rola już nie istnieje.')
            name,is_builtin=row
            if is_builtin:
                raise ValueError('Nie można usunąć roli wbudowanej.')
            if cur.execute('SELECT TOP (1) 1 FROM dbo.operators WHERE role_id=?',role).fetchone():
                raise ValueError('Nie można usunąć roli przypisanej do operatora.')
            cur.execute('DELETE dbo.role_permissions WHERE role_id=?',role)
            cur.execute('DELETE dbo.roles WHERE id=?',role)
            self.event(cur,'role_deleted',{'role_id':role,'name':name},operator)

    def save_operator(self, operator, login, display, role, target=None):
        if not login.strip() or not display.strip():
            raise ValueError('Provide login and display name.')
        with self.transaction() as cur:
            self.authorize(cur,operator,'operators.manage')
            self.lock(cur,'FaceAccessControl.Roles')
            if target:
                admin_role=cur.execute("SELECT id FROM dbo.roles WHERE name='Administrator' AND is_builtin=1").fetchval()
                old=cur.execute('SELECT role_id FROM dbo.operators WHERE id=?',target).fetchval()
                count=cur.execute('SELECT COUNT(*) FROM dbo.operators WHERE role_id=? AND is_active=1',admin_role).fetchval()
                if old==admin_role and role!=admin_role and count<=1:
                    raise ValueError('Keep at least one built-in Administrator operator.')
                cur.execute('UPDATE dbo.operators SET login=?,display_name=?,role_id=?,updated_at=SYSUTCDATETIME() WHERE id=?',login,display,role,target)
            else:
                target=cur.execute('INSERT dbo.operators(login,display_name,role_id) OUTPUT INSERTED.id VALUES (?,?,?)',login,display,role).fetchval()
            self.event(cur,'operator_saved',{'target_id':target,'role_id':role},operator)

    def register_cameras(self, operator, devices):
        with self.transaction() as cur:
            self.authorize(cur,operator,'settings.manage')
            self.lock(cur,'FaceAccessControl.Cameras')
            cur.execute('UPDATE dbo.cameras SET is_enabled=0')
            output=[]
            for device in devices:
                row=cur.execute('SELECT id FROM dbo.cameras WHERE device_identifier=?',device['identifier']).fetchone()
                if row:
                    cid=row[0]
                    cur.execute('UPDATE dbo.cameras SET name=?,is_enabled=1 WHERE id=?',device['name'],cid)
                else:
                    cid=cur.execute('INSERT dbo.cameras(name,device_identifier,capture_backend) OUTPUT INSERTED.id VALUES (?,?,?)',device['name'],device['identifier'],'DSHOW').fetchval()
                output.append(dict(device,id=cid))
            self.event(cur,'cameras_configured',{'devices':[d['identifier'] for d in devices]},operator)
            return output

    def history(self, operator):
        with self.transaction() as cur:
            self.authorize(cur,operator,'history.view')
            return rows(cur.execute('''SELECT TOP(500) a.id,a.started_at,u.first_name,u.last_name,a.method,a.decision,a.reason_code,a.zone_id
                FROM dbo.access_attempts a LEFT JOIN dbo.users u ON u.id=a.user_id ORDER BY a.id DESC'''))

    def diagnostic_scope(self, cur, operator):
        try:
            self.authorize(cur,operator,'diagnostics.view')
        except PermissionError:
            self.authorize(cur,operator,'service.mode')
            return SERVICE_EVENTS
        return None

    def event_types(self, operator):
        with self.transaction() as cur:
            scope=self.diagnostic_scope(cur,operator)
            query='SELECT DISTINCT event_type FROM dbo.system_events'
            if scope is not None:
                query+=' WHERE event_type IN ('+','.join('?' for _ in scope)+')'
            return [r[0] for r in cur.execute(query+' ORDER BY event_type',*(scope or ())).fetchall()]

    def events(self, operator, since=None, until=None, event_types=None, offset=0, limit=500):
        with self.transaction() as cur:
            scope=self.diagnostic_scope(cur,operator)
            if scope is not None:
                event_types=scope if event_types is None else [kind for kind in event_types if kind in scope]
            clauses=[];params=[]
            if since is not None:
                clauses.append('e.created_at>=?');params.append(since)
            if until is not None:
                clauses.append('e.created_at<?');params.append(until)
            if event_types is not None:
                if not event_types: return []
                clauses.append('e.event_type IN ('+','.join('?' for _ in event_types)+')');params.extend(event_types)
            where=' WHERE '+' AND '.join(clauses) if clauses else ''
            subject='NULL AS subject_user_id' if scope is not None else 'e.subject_user_id'
            result=rows(cur.execute(f'''SELECT e.id,e.created_at,e.event_type,e.severity,{subject},e.details_json,
                n.recipient_type,n.status AS notification_status FROM dbo.system_events e
                LEFT JOIN dbo.notifications n ON n.event_id=e.id'''+where+
                ' ORDER BY e.created_at DESC,e.id DESC,n.id OFFSET ? ROWS FETCH NEXT ? ROWS ONLY',
                *params,max(0,int(offset)),min(1000,max(1,int(limit)))))

            if scope is not None:
                for record in result:
                    details=json.loads(record['details_json'] or '{}')
                    record['details_json']=json.dumps({key:details[key] for key in
                        ('camera','detail','reason','simulation','observed_at','battery_percent') if isinstance(details,dict)
                        and key in details and type(details[key]) in (str,bool,int)},ensure_ascii=False)
            return result

    def security_alerts(self, operator):
        with self.transaction() as cur:
            self.authorize(cur,operator,'security.alerts')
            marks=','.join('?' for _ in SECURITY_ALERTS)
            return rows(cur.execute(f"""SELECT TOP (500) e.id,e.created_at,e.event_type,
                COALESCE(a.zone_id,TRY_CONVERT(int,JSON_VALUE(e.details_json,'$.zone_id'))) AS zone_id,
                COALESCE(c.name,JSON_VALUE(e.details_json,'$.controller_name')) AS controller_name,e.details_json,
                ack.acknowledged_at,o.display_name AS acknowledged_by
                FROM dbo.system_events e
                LEFT JOIN dbo.access_attempts a ON a.id=e.access_attempt_id
                LEFT JOIN dbo.controller_heartbeats c ON c.controller_id=a.controller_id
                LEFT JOIN dbo.security_alert_acknowledgements ack ON ack.event_id=e.id
                LEFT JOIN dbo.operators o ON o.id=ack.operator_id
                WHERE e.event_type IN ({marks}) AND EXISTS (SELECT 1 FROM dbo.notifications n
                    WHERE n.event_id=e.id AND n.recipient_type='security')
                ORDER BY e.created_at DESC,e.id DESC""",*SECURITY_ALERTS))

    def security_details(self, details):
        return expanded_alert(details, bool(self.config.get('extended_security_alerts')),getattr(self,'capture_security_photo',None))

    def acknowledge_security_alert(self, operator, event_id):
        with self.transaction() as cur:
            self.authorize(cur,operator,'security.alerts')
            self.lock(cur,'FaceAccessControl.SecurityAlerts')
            marks=','.join('?' for _ in SECURITY_ALERTS)
            if not cur.execute(f"""SELECT 1 FROM dbo.system_events e WHERE e.id=? AND e.event_type IN ({marks})
                AND EXISTS (SELECT 1 FROM dbo.notifications n WHERE n.event_id=e.id AND n.recipient_type='security')""",
                               event_id,*SECURITY_ALERTS).fetchone():
                raise ValueError('Nie znaleziono alertu ochrony.')
            cur.execute("""IF NOT EXISTS(SELECT 1 FROM dbo.security_alert_acknowledgements WHERE event_id=?)
                INSERT dbo.security_alert_acknowledgements(event_id,operator_id) VALUES (?,?)""",event_id,event_id,operator)

    def start_attempt(self, method, revision):
        with self.transaction() as cur:
            aid=cur.execute("INSERT dbo.access_attempts(method,decision,settings_revision_id,controller_id) OUTPUT INSERTED.id VALUES (?,'pending',?,?)",method,revision,self.config.get('controller_id')).fetchval()
            self.event(cur,'access_started',{'method':method},attempt=aid)
            return aid

    def finish_attempt(self, aid, decision, observations=()):
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.Credentials')
            current=cur.execute('SELECT decision FROM dbo.access_attempts WITH (UPDLOCK) WHERE id=?',aid).fetchval()
            if current!='pending':
                raise ValueError('Attempt is no longer pending.')
            outcome,reason=decision.outcome,decision.reason
            if decision.user_id is not None:
                status=cur.execute('SELECT status FROM dbo.users WHERE id=?',decision.user_id).fetchval()
                if status!='active':
                    outcome,reason='denied','person_no_longer_active'
            for obs in observations:
                cur.execute('''INSERT dbo.camera_observations(access_attempt_id,camera_id,candidate_user_id,match_score,face_count,result_code)
                    VALUES (?,?,?,?,?,?)''',aid,obs['camera_id'],obs.get('user_id'),obs.get('cosine'),obs.get('face_count',0),obs['result'])
            for obs in observations:
                if 'presentation' in obs:
                    presentation=obs['presentation']
                    problem=bool(presentation.get('quality_issue') or presentation.get('border_detected'))
                    self.event(cur,'presentation_checked',presentation,attempt=aid,camera=obs['camera_id'],
                               severity='warning' if problem else 'info')
                if 'antispoof' in obs:
                    self.event(cur,'antispoof_checked',obs['antispoof'],attempt=aid,camera=obs['camera_id'],
                               severity='warning' if obs['antispoof']['state']!='live' else 'info')
            cur.execute('''UPDATE dbo.access_attempts SET decision=?,reason_code=?,user_id=?,
                finished_at=CASE WHEN ?='pending' THEN NULL ELSE SYSUTCDATETIME() END,
                method=CASE WHEN ?='pending' THEN 'face_pin' ELSE method END WHERE id=?''',outcome,reason,decision.user_id,outcome,outcome,aid)
            details = {'reason':reason}
            if decision.candidate_ids:
                details['candidate_ids'] = list(decision.candidate_ids)
            self.event(cur,'access_'+outcome,details,user=decision.user_id,attempt=aid,
                       severity='warning' if outcome in ('denied','error') else 'info')
            if reason=='camera_check_pin':
                self.event(cur,'camera_quality_check_requested',{'reason':'low_match_score'},attempt=aid,recipients=('service','client'),severity='warning')
            return outcome,reason

    def submit_pin(self, aid, pin, settings):
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.Credentials')
            settings=effective_settings(settings)
            row=cur.execute('SELECT method,decision,user_id,reason_code,controller_id FROM dbo.access_attempts WITH (UPDLOCK) WHERE id=?',aid).fetchone()
            if not row or row[1]!='pending':
                raise ValueError('Start a new entry attempt.')
            method,_,expected,prior,controller=row
            if method not in ('pin','face_pin'):
                raise ValueError('PIN is not enabled for this attempt.')
            # Legacy direct-SQL callers use the durable SQL journal. The desktop
            # uses ResilientDatabase and its independent encrypted controller guard.
            scope='(a.controller_id=CAST(? AS uniqueidentifier) OR (a.controller_id IS NULL AND CAST(? AS uniqueidentifier) IS NULL))'
            last_block=cur.execute('''SELECT TOP(1) e.created_at,
                CASE WHEN DATEADD(second,TRY_CONVERT(int,JSON_VALUE(e.details_json,'$.block_seconds')),e.created_at)>SYSUTCDATETIME() THEN 1 ELSE 0 END
                FROM dbo.system_events e JOIN dbo.access_attempts a ON a.id=e.access_attempt_id
                WHERE e.event_type='pin_failure_limit' AND TRY_CONVERT(int,JSON_VALUE(e.details_json,'$.block_seconds'))>0 AND '''+scope+
                ' ORDER BY e.created_at DESC,e.id DESC',controller,controller).fetchone()
            locked=bool(last_block and last_block[1])
            closed=controller is not None and not available(self.read_availability(cur),controller)
            match=None
            if not locked and not closed and re.fullmatch(r'[0-9]{4,8}',pin):
                credentials=cur.execute('''SELECT c.user_id,c.pin_verifier,u.status FROM dbo.user_credentials c
                    JOIN dbo.users u ON u.id=c.user_id WHERE u.status<>'deleted' ''').fetchall()
                for uid,encoded,status in credentials:
                    if verify_pin(encoded,pin):
                        match=(uid,status)
                        break
            candidates = ()
            if method=='face_pin' and prior=='ambiguous_face_pin':
                details = cur.execute('''SELECT TOP(1) details_json FROM dbo.system_events WHERE access_attempt_id=? AND event_type='access_pending' ORDER BY id DESC''',aid).fetchval()
                candidates = json.loads(details).get('candidate_ids', ()) if details else ()
            granted=bool(match and match[1]=='active' and (method=='pin' or match[0]==expected or match[0] in candidates))
            uid=expected if method=='face_pin' else (match[0] if match else None)
            if match and match[0] in candidates:
                uid = match[0]
            reason='controller_unavailable' if closed else 'pin_locked' if locked else ('pin_match' if granted else ('blocked_person' if match and match[1]!='active' else 'invalid_pin'))
            outcome='granted' if granted else 'denied'
            cur.execute('UPDATE dbo.access_attempts SET decision=?,reason_code=?,user_id=?,finished_at=SYSUTCDATETIME() WHERE id=?',outcome,reason,uid,aid)
            recipients=('administrator',) if granted and prior=='camera_check_pin' else ()
            self.event(cur,'access_'+outcome,{'reason':reason,'method':method},user=uid,attempt=aid,
                       severity='info' if granted else 'warning',recipients=recipients)
            if reason=='invalid_pin':
                failures=cur.execute('''SELECT COUNT(*) FROM dbo.access_attempts a WHERE a.method IN ('pin','face_pin')
                    AND a.decision='denied' AND a.reason_code='invalid_pin'
                    AND a.finished_at>DATEADD(second,?,SYSUTCDATETIME()) AND (a.finished_at>CAST(? AS datetime2) OR CAST(? AS datetime2) IS NULL) AND '''+scope,
                    -int(settings['pin_failure_window_seconds']),last_block[0] if last_block else None,
                    last_block[0] if last_block else None,controller,controller).fetchval()
                if failures>=int(settings['pin_failure_limit']):
                    self.event(cur,'pin_failure_limit',self.security_details({'failures':failures,'block_seconds':settings['pin_block_seconds']}),attempt=aid,severity='error',recipients=('security',))
            return outcome,reason

    def record_power_event(self, kind, observed_at, percent=None, simulated=False):
        details=power_event_details(kind,observed_at,percent,simulated)
        with self.transaction() as cur:
            self.event(cur,kind,details,severity=POWER_EVENTS[kind],recipients=('client','service'))

    def record_start_spam(self):
        with self.transaction() as cur:
            self.event(cur,'login_start_spam',self.security_details({'presses':5,'window_seconds':10,'quiet_seconds':30}),
                       severity='warning',recipients=('security',))

    def camera_event(self, camera, kind, details, recipients=()):
        with self.transaction() as cur:
            self.event(cur,kind,self.security_details(details) if 'security' in recipients else details,camera=camera,severity='warning' if recipients else 'info',recipients=recipients)

    def expire_stale_attempts(self):
        with self.transaction() as cur:
            # All configured scan/PIN timeouts are capped at 300 seconds.
            expired=cur.execute("SELECT id FROM dbo.access_attempts WITH (UPDLOCK) WHERE decision='pending' AND started_at<DATEADD(second,-660,SYSUTCDATETIME())").fetchall()
            for row in expired:
                cur.execute("UPDATE dbo.access_attempts SET decision='error',reason_code='interrupted',finished_at=SYSUTCDATETIME() WHERE id=?",row[0])
                self.event(cur,'access_interrupted',{},attempt=row[0],severity='warning')

    def apply_retention(self,operator):
        with self.transaction() as cur:
            self.authorize(cur,operator,'settings.manage')
            settings=json.loads(cur.execute('SELECT TOP(1) settings_json FROM dbo.settings_revisions ORDER BY id DESC').fetchval())
            years=int(settings['access_history_retention_years'])
            self.lock(cur,'FaceAccessControl.Retention')
            # Parameterized ODBC batches have their own scope. Keep selected IDs and
            # deletes in one batch instead of referencing escaped temporary tables.
            count=cur.execute("""SET NOCOUNT ON;
                DECLARE @cutoff datetime2=DATEADD(year,?,SYSUTCDATETIME());
                DECLARE @old_attempts TABLE(id bigint PRIMARY KEY);
                DECLARE @old_events TABLE(id bigint PRIMARY KEY);
                INSERT @old_attempts SELECT id FROM dbo.access_attempts WHERE finished_at<@cutoff;
                INSERT @old_events SELECT e.id FROM dbo.system_events e
                    WHERE e.access_attempt_id IN (SELECT id FROM @old_attempts)
                    OR (e.access_attempt_id IS NULL AND e.created_at<@cutoff);
                DECLARE @count int=(SELECT COUNT(*) FROM @old_attempts);
                DELETE dbo.notifications WHERE event_id IN (SELECT id FROM @old_events);
                DELETE dbo.system_events WHERE id IN (SELECT id FROM @old_events);
                DELETE dbo.camera_observations WHERE access_attempt_id IN (SELECT id FROM @old_attempts);
                DELETE dbo.access_attempts WHERE id IN (SELECT id FROM @old_attempts);
                SET NOCOUNT OFF; SELECT @count;""",-years).fetchval()
            self.event(cur,'history_retention_applied',{'years':years,'attempts_removed':count},operator)
            return count

    def ensure_edge_schema(self):
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.Schema')
            cur.execute(resource_path('sql/002_edge.sql').read_text(encoding='utf-8'))
            cur.execute(resource_path('sql/003_zones.sql').read_text(encoding='utf-8'))
            self.seed_zone_permissions(cur)
            self.seed_demo_roles(cur)

    def offline_snapshot(self):
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.Credentials')
            settings=cur.execute('SELECT TOP(1) id,settings_json FROM dbo.settings_revisions ORDER BY id DESC').fetchone()
            if not settings:
                raise RuntimeError('Initialize the database first.')
            templates=rows(cur.execute("SELECT f.user_id,f.model_identifier,f.embedding,f.embedding_dimension,u.status FROM dbo.face_templates f JOIN dbo.users u ON u.id=f.user_id WHERE u.status<>'deleted'"))
            for template in templates:
                template['embedding']=base64.b64encode(bytes(template['embedding'])).decode('ascii')
            current_settings=effective_settings(json.loads(settings[1]))
            return dict(revision=settings[0],settings=current_settings,availability=self.read_availability(cur),
                users=rows(cur.execute("SELECT u.id,u.first_name,u.last_name,u.status,c.pin_verifier FROM dbo.users u LEFT JOIN dbo.user_credentials c ON c.user_id=u.id WHERE u.status<>'deleted'")),
                zones=rows(cur.execute('SELECT id,name FROM dbo.access_zones ORDER BY id')),
                user_zones=rows(cur.execute('SELECT user_id,zone_id FROM dbo.user_zones')),
                controller_zones=rows(cur.execute('SELECT CONVERT(varchar(36),controller_id) AS controller_id,zone_id FROM dbo.controller_zones')),
                templates=templates,
                operators=rows(cur.execute('SELECT o.id,o.login,o.display_name,o.role_id,r.name AS role_name FROM dbo.operators o JOIN dbo.roles r ON r.id=o.role_id WHERE o.is_active=1')),
                permissions=rows(cur.execute('SELECT o.id AS operator_id,p.code FROM dbo.operators o JOIN dbo.role_permissions rp ON rp.role_id=o.role_id JOIN dbo.permissions p ON p.id=rp.permission_id WHERE o.is_active=1')),
                roles=rows(cur.execute('SELECT id,name,is_builtin FROM dbo.roles')),
                role_codes=rows(cur.execute('SELECT rp.role_id,p.code FROM dbo.role_permissions rp JOIN dbo.permissions p ON p.id=rp.permission_id')),
                cameras=rows(cur.execute('SELECT id,name,device_identifier FROM dbo.cameras WHERE is_enabled=1')),
                recent_pin=rows(cur.execute("SELECT COALESCE(CONVERT(varchar(36),e.record_id),'sql-'+CONVERT(varchar(30),a.id)) AS record_id,a.finished_at,a.decision FROM dbo.access_attempts a LEFT JOIN dbo.edge_records e ON e.sql_id=a.id AND e.record_type='attempt' WHERE a.method='pin' AND a.decision IN ('granted','denied') AND a.finished_at>=DATEADD(second,?,SYSUTCDATETIME())",-int(current_settings['pin_failure_window_seconds']))))

    def import_edge_record(self, record, validate_current=False, pin=None, *, event_ids=None):
        """One transaction per UUID/version; a lost acknowledgement is safe to retry."""
        def stamp(value):
            return datetime.fromisoformat(value).replace(tzinfo=None) if value else None
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.EdgeImport')
            prior=cur.execute('SELECT record_version,sql_id,outcome,reason FROM dbo.edge_records WHERE record_id=?',record['id']).fetchone()
            version=record.get('version',1)
            if prior and prior[0]>=version:
                if event_ids is not None:
                    if record['type']=='event':
                        event_ids.append(prior[1])
                    else:
                        event_ids.extend(row[0] for row in cur.execute(
                            'SELECT id FROM dbo.system_events WHERE access_attempt_id=?',prior[1]))
                return prior[2],prior[3]
            if record['type']=='event':
                eid=self.event(cur,record['kind'],record.get('details',{}),
                    camera=record.get('camera'),severity=record.get('severity','info'),recipients=record.get('recipients',()))
                cur.execute('UPDATE dbo.system_events SET created_at=? WHERE id=?',stamp(record['created_at']),eid)
                cur.execute('INSERT dbo.edge_records VALUES (?,?,?, ?,NULL,NULL)',record['id'],'event',version,eid)
                if event_ids is not None:
                    event_ids.append(eid)
                return None,None
            self.lock(cur,'FaceAccessControl.Credentials')
            outcome,reason=record['decision'],record.get('reason')
            uid=record.get('user_id')
            if validate_current and uid is not None and outcome in ('granted','pending'):
                status=cur.execute('SELECT status FROM dbo.users WHERE id=?',uid).fetchval()
                if status!='active':
                    outcome,reason='denied','person_no_longer_active'
                elif pin is not None:
                    encoded=cur.execute('SELECT pin_verifier FROM dbo.user_credentials WHERE user_id=?',uid).fetchval()
                    if not encoded or not verify_pin(encoded,pin):
                        outcome,reason='denied','invalid_pin'
            if validate_current and outcome in ('granted','pending') and version>0 and not available(self.read_availability(cur),record.get('controller_id')):
                outcome,reason='denied','controller_unavailable'
            zone_rejected=False
            zone=record.get('zone_id')
            if validate_current and uid is not None and outcome in ('granted','pending'):
                zone=cur.execute('SELECT zone_id FROM dbo.controller_zones WHERE controller_id=?',record.get('controller_id')).fetchval()
                if not cur.execute('SELECT 1 FROM dbo.user_zones WHERE user_id=? AND zone_id=?',uid,zone).fetchone():
                    outcome,reason='denied','zone_denied' if zone is not None else 'controller_zone_unknown'
                    zone_rejected=True
            if outcome!='pending' and not record.get('finished_at'):
                record=dict(record,finished_at=datetime.utcnow().isoformat())
            if prior:
                aid=prior[1]
                cur.execute('UPDATE dbo.access_attempts SET finished_at=?,user_id=?,method=?,decision=?,reason_code=?,zone_id=COALESCE(?,zone_id) WHERE id=?',
                    stamp(record.get('finished_at')),uid,record['method'],outcome,reason,zone,aid)
                cur.execute('UPDATE dbo.edge_records SET record_version=?,outcome=?,reason=? WHERE record_id=?',version,outcome,reason,record['id'])
            else:
                aid=cur.execute('INSERT dbo.access_attempts(started_at,finished_at,user_id,method,decision,reason_code,settings_revision_id,zone_id,controller_id) OUTPUT INSERTED.id VALUES (?,?,?,?,?,?,?,?,?)',
                    stamp(record['started_at']),stamp(record.get('finished_at')),uid,record['method'],outcome,reason,record['revision'],zone,record.get('controller_id')).fetchval()
                cur.execute('INSERT dbo.edge_records VALUES (?,?,?,?,?,?)',record['id'],'attempt',version,aid,outcome,reason)
            previous=prior[0] if prior else -1
            if zone_rejected and record['method'] in ('face','face_pin'):
                self.event(cur,'zone_access_alert',self.security_details({'controller_id':record.get('controller_id'),'zone_id':zone,'user_id':uid}),user=uid,attempt=aid,severity='warning',recipients=('security',))
            for event in record.get('events',[]):
                if event['version']<=previous:
                    continue
                kind=event['kind']; details=dict(event.get('details',{})); recipients=event.get('recipients',())
                if event['version']==version and kind.startswith('access_') and kind!='access_started':
                    kind='access_'+outcome; details['reason']=reason
                    if outcome!='granted': recipients=()
                eid=self.event(cur,kind,details,user=uid,attempt=aid,
                    severity='warning' if kind in ('access_denied','access_error') else event.get('severity','info'),recipients=recipients)
                cur.execute('UPDATE dbo.system_events SET created_at=? WHERE id=?',stamp(event['created_at']),eid)
                if event_ids is not None:
                    event_ids.append(eid)
            if previous<1 and version>=1:
                for obs in record.get('observations',[]):
                    cur.execute('INSERT dbo.camera_observations(access_attempt_id,camera_id,candidate_user_id,match_score,face_count,result_code) VALUES (?,?,?,?,?,?)',
                        aid,obs['camera_id'],obs.get('user_id'),obs.get('cosine'),obs.get('face_count',0),obs['result'])
            return outcome,reason

    def heartbeat(self, controller_id, name, simulated=False, ip_address=None):
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.Heartbeat')
            cur.execute("UPDATE dbo.controller_heartbeats SET name=?,last_seen_at=SYSUTCDATETIME(),simulated_offline=?,ip_address=? WHERE controller_id=?; IF @@ROWCOUNT=0 INSERT dbo.controller_heartbeats(controller_id,name,last_seen_at,simulated_offline,ip_address) VALUES (?,?,SYSUTCDATETIME(),?,?)",
                        name,simulated,ip_address,controller_id,controller_id,name,simulated,ip_address)

    def reception_controller_ip(self):
        with self.transaction() as cur:
            row=cur.execute('''SELECT TOP(1) h.ip_address
                FROM dbo.controller_heartbeats h
                JOIN dbo.controller_zones z ON z.controller_id=h.controller_id
                WHERE z.zone_id=1 AND h.ip_address IS NOT NULL AND LTRIM(RTRIM(h.ip_address))<>''
                ORDER BY h.last_seen_at DESC''').fetchone()
            return row[0] if row else None

    def reception_peer(self, endpoint_id, mode, address, port, pairing, controller_id=None):
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.IntercomEndpoints')
            if mode=='controller' and controller_id:
                self.lock(cur,'FaceAccessControl.Credentials')
                cur.execute("""UPDATE dbo.controller_zones SET zone_id=1 WHERE controller_id=?;
                    IF @@ROWCOUNT=0 INSERT dbo.controller_zones(controller_id,zone_id) VALUES (?,1)""",
                    controller_id,controller_id)
            cur.execute("""IF OBJECT_ID('dbo.intercom_endpoints','U') IS NULL
                CREATE TABLE dbo.intercom_endpoints (
                    endpoint_id uniqueidentifier PRIMARY KEY, mode varchar(10) NOT NULL,
                    ip_address varchar(45) NOT NULL, port int NOT NULL,
                    pairing char(64) NOT NULL, seen_at datetime2 NOT NULL)""")
            cur.execute("""DELETE dbo.intercom_endpoints WHERE seen_at<DATEADD(second,-30,SYSUTCDATETIME()) OR endpoint_id=?;
                INSERT dbo.intercom_endpoints VALUES (?,?,?,?,?,SYSUTCDATETIME())""",
                endpoint_id,endpoint_id,mode,address,port,pairing)
            peers=cur.execute("""SELECT ip_address,port FROM dbo.intercom_endpoints
                WHERE mode=? AND pairing=? AND endpoint_id<>?
                ORDER BY seen_at DESC,endpoint_id""",
                'controller' if mode=='reception' else 'reception',pairing,endpoint_id)
            return list(dict.fromkeys((ip,int(port)) for ip,port in peers))

    def check_controller_heartbeats(self):
        with self.transaction() as cur:
            self.lock(cur,'FaceAccessControl.Heartbeat')
            result=rows(cur.execute("SELECT controller_id,name,ip_address,last_seen_at,simulated_offline,alert_active,CASE WHEN simulated_offline=1 OR last_seen_at<DATEADD(hour,-24,SYSUTCDATETIME()) THEN 1 ELSE 0 END AS offline FROM dbo.controller_heartbeats"))
            for row in result:
                offline=bool(row['offline'])
                if offline!=bool(row['alert_active']):
                    kind='controller_offline' if offline else 'controller_restored'
                    self.event(cur,kind,{'controller':row['name'],'controller_id':str(row['controller_id']),
                        'simulated':bool(row['simulated_offline']),'threshold_hours':24},
                        severity='error' if offline else 'info',recipients=('client','service'))
                    cur.execute('UPDATE dbo.controller_heartbeats SET alert_active=? WHERE controller_id=?',offline,row['controller_id'])
                    row['transition']=kind
            return result
