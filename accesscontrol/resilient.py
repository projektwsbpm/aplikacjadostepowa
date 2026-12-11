"""SQL-first storage with authenticated offline credentials and durable entry journal."""
import base64
import copy
import hashlib
import re
import threading
import time
import uuid
from datetime import datetime, timezone
import pyodbc
from .config import APP_DIR, effective_settings, local_ipv4
from .power import power_event_details, POWER_EVENTS
from .pin_guard import PinGuard, PinGuardStore
from .demo_roles import SECURITY_ALERTS
from .polish import label
from .sd_card import VirtualSD, CardError, CardFull
from .rules import verify_pin, Decision
from .availability import available
from .service_access import expanded_alert


def utcnow():
    return datetime.now(timezone.utc).isoformat()


class EntryStorageUnavailable(CardError):
    """Neither SQL nor the local card can safely support this entry."""


def synchronized_record_line(record):
    if record['type']=='attempt':
        stamp=record['finished_at'] or record['started_at']
        fields=['Próba wejścia',label(record['decision']),label(record['method'])]
        if record.get('reason'):
            fields.append(f"Powód: {label(record['reason'])}")
        if record.get('user_id') is not None:
            fields.append(f"Osoba: {record['user_id']}")
    else:
        stamp=record['created_at']
        fields=[label(record['kind'])]
        camera_name=record.get('details',{}).get('camera')
        if camera_name:
            fields.append(str(camera_name))
    original_time=datetime.fromisoformat(stamp).astimezone().strftime('%Y-%m-%d %H:%M:%S')
    return ' · '.join([original_time,*fields])


class ResilientDatabase:
    def __init__(self, sql, config, notify=None, card=None):
        self.sql=sql
        self.config=dict(config)
        identity=hashlib.sha256((config.get('server','').casefold()+'|'+config.get('database','').casefold()).encode()).hexdigest()
        self.card=card or VirtualSD(APP_DIR/'virtual_sd'/identity[:16],identity,int(config.get('sd_capacity_mb',64))*1024*1024)
        # Per-controller encrypted state is deliberately independent of simulated SD failures.
        controller=str(config.get('controller_id','')).casefold()
        pin_identity=hashlib.sha256(controller.encode()).hexdigest()
        pin_root=(self.card.root/'pin_security') if card is not None else APP_DIR/'pin_security'/pin_identity
        self.pin_guard=PinGuard(PinGuardStore(pin_root,pin_identity,cipher=self.card.cipher if card is not None else None))
        self.capture_security_photo=None
        self.notify=notify or (lambda *args:None)
        self.online=False
        self.last_health_error=''
        self.cache=None
        self.attempts={}
        self.reception_call=None
        self.alerts=[]
        self.states={}
        self.lock=threading.RLock()
        self.last_probe=0.0
        self.schema_ready=False
        self.reported_offline_zone=None
        self.report_simulated_recovery=False
        self.logged_event_ids=set()
        self.set_flags(config,initial=True)

    def set_flags(self, config, initial=False):
        with self.lock:
            self.config.update(config)
            if hasattr(self.sql,'config'):
                self.sql.config['extended_security_alerts']=bool(self.config.get('extended_security_alerts'))
            previous_simulation=self.simulate_db if not initial else False
            self.simulate_db=bool(self.config.get('simulate_db_failure'))
            if previous_simulation and not self.simulate_db:
                self.report_simulated_recovery=True
            self.card.failed=bool(self.config.get('simulate_sd_failure'))
            self.card.full=bool(self.config.get('simulate_sd_full'))
            for key,active in [('sd_unavailable',self.card.failed),('sd_full',self.card.full),
                               ('controller_simulated_offline',bool(self.config.get('simulate_controller_offline')))]:
                self._state(key,active)
            if self.simulate_db:
                self.online=False
                self._state('database_offline',True)
            self.last_probe=0.0

    def _state(self, key, active):
        previous=self.states.get(key,False)
        self.states[key]=active
        if previous==active:
            return
        kind=key if active else key+'_restored'
        self.notify(kind,'error' if active else 'success')
        self.alerts.append(dict(id=str(uuid.uuid4()),type='event',version=1,kind=kind,
            created_at=utcnow(),severity='warning' if active else 'info',details={'simulation':key=='controller_simulated_offline' or self.simulate_db or self.card.failed or self.card.full},recipients=['client','service']))

    def _down(self):
        self.online=False
        self._state('database_offline',True)

    @staticmethod
    def _connection_error(exc):
        if isinstance(exc,(pyodbc.Error,ConnectionError,TimeoutError)):
            return True
        # Database.connect wraps native ODBC errors with a safe, user-facing
        # RuntimeError that includes the diagnostic-log path.  Keep it in the
        # offline/retry path instead of treating a bad server/port as a fatal
        # application exception.
        return isinstance(exc,RuntimeError) and ('Nie można połączyć z SQL' in str(exc) or
                                                   'SQL nie odpowiada' in str(exc))

    def refresh_source(self, force=False):
        with self.lock:
            if not force and time.monotonic()-self.last_probe<5:
                if not self.online: self._require_cache()
                return
            self.last_probe=time.monotonic()
            if not self.simulate_db:
                try:
                    if not self.schema_ready:
                        self.sql.ensure_edge_schema();self.schema_ready=True
                    snapshot=self.sql.offline_snapshot()
                except Exception as exc:
                    if not self._connection_error(exc): raise
                    self.last_health_error=str(exc)
                    self._down()
                else:
                    self.last_health_error=''
                    self.online=True
                    self._state('database_offline',False)
                    self.cache=snapshot
                    try:
                        self.card.save_users(snapshot)
                        self._state('sd_unavailable',False)
                    except CardFull:
                        self._state('sd_full',True)
                    except OSError:
                        self._state('sd_unavailable',True)
            else:
                self._down()
            if not self.online:
                self._require_cache()
            self.maintenance(sync=self.online)

    def _require_cache(self):
        # Do not keep granting from RAM after an SD failure.
        try:
            self.cache=self.card.load_users()
        except OSError as exc:
            raise EntryStorageUnavailable(str(exc)) from exc
        zone=self._controller_zone(self.cache)
        state=(str(self.config.get('controller_id','')).casefold(),zone)
        if state!=self.reported_offline_zone:
            self.reported_offline_zone=state
            if zone is None:
                self.notify('Brak zapamiętanej strefy manipulatora — dostęp offline zablokowany. Połącz z SQL i przypisz strefę.','error')
            else:
                self.notify(f'Odtworzono lokalną strefę manipulatora: {zone}. Uprawnienia offline są sprawdzane z szyfrowanej kopii SD.','info')
        return self.cache

    def _controller_zone(self, snapshot):
        # SQL Server may serialize UUIDs in uppercase; UUID equality is case-insensitive.
        try:
            identity=uuid.UUID(str(self.config['controller_id']))
            matches=[row['zone_id'] for row in (snapshot or {}).get('controller_zones',[])
                     if uuid.UUID(str(row['controller_id']))==identity]
        except (ValueError,TypeError,KeyError,AttributeError):
            return None
        from .zones import ZONES
        known={z['id'] for z in snapshot.get('zones',[])} if snapshot and 'zones' in snapshot else set(ZONES)
        return matches[0] if len(matches)==1 and matches[0] in known else None

    def _import_logged_record(self, record):
        event_ids=[]
        self.sql.import_edge_record(record,event_ids=event_ids)
        self.logged_event_ids.update(event_ids)

    def maintenance(self, sync=True):
        with self.lock:
            if self.online and sync:
                pending=[]
                copied=0
                attempts_copied=0
                granted_copied=0
                try:
                    pending=self.card.records(pending_only=True)
                    attempts_total=sum(r['type']=='attempt' for r in pending)
                    if pending:
                        self.notify(f'Synchronizacja SD → SQL: rozpoczęto. Historia prób wejścia: {attempts_total}; pozostałe zdarzenia: {len(pending)-attempts_total}.','info')
                    elif self.report_simulated_recovery:
                        self.notify('Synchronizacja SD → SQL zakończona: kolejka jest pusta.','success')
                    for record in pending:
                        # A persisted pending session cannot be resumed after a restart.
                        if record['type']=='attempt' and record['decision']=='pending' and record['id'] not in self.attempts:
                            record.update(decision='error',reason='interrupted',finished_at=utcnow(),version=record['version']+1)
                            self._add_event(record,'access_error',{'reason':'interrupted'})
                        self._import_logged_record(record)
                        self.card.acknowledge(record)
                        copied+=1
                        if record['type']=='attempt':
                            attempts_copied+=1
                            granted_copied+=record['decision']=='granted'
                            # Keep large queues readable while showing the first/final entry.
                            if attempts_copied==1 or attempts_copied%10==0 or attempts_copied==attempts_total:
                                self.notify(f'Synchronizacja SD → SQL: potwierdzono {attempts_copied}/{attempts_total} wpisów historii prób wejścia.','technical')
                    if pending:
                        self.notify(f'Synchronizacja SD → SQL zakończona: {attempts_copied} wpisów historii prób wejścia (w tym {granted_copied} przyznanych wejść) i {copied-attempts_copied} pozostałych zdarzeń. Brak zaległych wpisów z tej partii.','success')
                    self.report_simulated_recovery=False
                except Exception as exc:
                    problem='błąd połączenia SQL' if self._connection_error(exc) else ('błąd karty SD' if isinstance(exc,OSError) else 'błąd zapisu')
                    remaining=str(len(pending)-copied) if pending else 'nieustalona liczba'
                    self.notify(f'Synchronizacja SD → SQL przerwana: {problem}. Potwierdzono {copied} wpisów; do ponowienia: {remaining}. Niepotwierdzone wpisy pozostają na karcie.','error')
                    if self._connection_error(exc): self._down()
                    elif isinstance(exc,OSError): self._state('sd_unavailable',True)
                    else: raise
                if copied:
                    lines=['###################### Lista zsynchronizowanych zdarzeń ######################']
                    lines.extend(synchronized_record_line(record) for record in pending[:copied])
                    lines.append('################################################')
                    self.notify('\n'.join(lines),'info')
            try:
                cleaned=self.card.cleanup()
                status=self.card.status()
                self._state('sd_unavailable',False)
                self._state('sd_full',status['free']<=0)
                self._state('offline_storage_90',not self.online and status['percent']>=90)
                if cleaned: self.notify('sd_cleaned','info')
            except OSError:
                self._state('sd_unavailable',True)
            for record in list(self.alerts):
                try:
                    if self.online:
                        self._import_logged_record(record)
                    else:
                        self.card.write_record(record)
                except Exception as exc:
                    if self._connection_error(exc): self._down()
                    elif not isinstance(exc,OSError): raise
                    break
                self.alerts.remove(record)

    def health(self):
        with self.lock:
            self.last_health_error=''
            try:
                self.refresh_source(force=True)
                if self.online:
                    self.sql.heartbeat(self.config['controller_id'],self.config.get('controller_name','Manipulator'),bool(self.config.get('simulate_controller_offline')),local_ipv4())
            except Exception as exc:
                self.last_health_error=self.last_health_error or str(exc)
                if self._connection_error(exc): self._down()
                elif isinstance(exc,OSError):
                    # Background health checks report once in diagnostics, not
                    # a repeating modal dialog when SQL and SD are both down.
                    self._state('sd_unavailable',True)
                else: raise
            return self.online

    def reception_controller_ip(self):
        with self.lock:
            if not self.online:
                return None
            return self.sql.reception_controller_ip()

    def _snapshot(self):
        if self.cache is None: self.refresh_source(force=True)
        if not self.online: self._require_cache()
        return self.cache

    def settings(self):
        with self.lock:
            self.refresh_source()
            data=self._snapshot()
            return data['revision'],effective_settings(data['settings'])

    def templates(self, model):
        with self.lock:
            return [dict(t,embedding=base64.b64decode(t['embedding'])) for t in self._snapshot()['templates'] if t['model_identifier']==model]

    def operators(self): return copy.deepcopy(self._snapshot()['operators'])
    def permissions(self, operator):
        snapshot=self._snapshot()
        codes={row['code'] for row in snapshot['permissions'] if row['operator_id']==operator}
        if not self.online:
            account=next((row for row in snapshot['operators'] if row['id']==operator),None)
            if account and any(row['id']==account['role_id'] and row['name']=='Service'
                               and row['is_builtin'] for row in snapshot['roles']):
                return {'service.mode'}  # Limit older cached Service accounts until SQL updates the role.
            if account and any(row['id']==account['role_id'] and row['name']=='Reception'
                               and row['is_builtin'] for row in snapshot['roles']):
                return codes-{'users.view','history.view'}
        return codes
    def roles(self): return copy.deepcopy(self._snapshot()['roles'])
    def role_codes(self, role): return {r['code'] for r in self._snapshot()['role_codes'] if r['role_id']==role}

    def _authorize(self, operator, code):
        if code not in self.permissions(operator): raise PermissionError('Brak uprawnienia: '+code)

    def zones(self):
        from .zones import ZONES
        return copy.deepcopy(self._snapshot().get('zones',[dict(id=z,name=name) for z,name in ZONES.items()]))

    def save_availability(self, operator, controllers, policy):
        """Persist the schedule through SQL and immediately refresh the cache."""
        self._authorize(operator,'settings.manage')
        if not self.online or self.simulate_db:
            raise ConnectionError('Harmonogram wymaga aktywnego połączenia z SQL.')
        return self._admin('save_availability',operator,controllers,policy)

    def people(self, operator):
        self._authorize(operator,'users.view')
        data=self._snapshot()
        return [dict({k:u[k] for k in ('id','first_name','last_name','status')},zone_ids=','.join(str(z['zone_id']) for z in data.get('user_zones',[]) if z['user_id']==u['id'])) for u in data['users']]

    def history(self, operator):
        self._authorize(operator,'history.view')
        if self.online: return self._admin('history',operator)
        users={u['id']:u for u in self._snapshot()['users']}
        return [dict(id=r['id'],started_at=r['started_at'],first_name=users.get(r.get('user_id'),{}).get('first_name'),
            last_name=users.get(r.get('user_id'),{}).get('last_name'),method=r['method'],decision=r['decision'],reason_code=r.get('reason'),zone_id=r.get('zone_id'))
            for r in sorted(self.card.records(),key=lambda r:r.get('started_at',''),reverse=True) if r['type']=='attempt'][:500]

    def events(self, operator, *, live=False, **filters):
        with self.lock:
            if not self.permissions(operator)&{'diagnostics.view','service.mode'}:
                raise PermissionError('Brak uprawnienia do diagnostyki.')
            if not self.online:
                return []  # Current offline events are emitted directly into diagnostics.
            events=self._admin('events',operator,**filters)
            if live:
                return [event for event in events if event['id'] not in self.logged_event_ids]
            return events

    def security_alerts(self, operator):
        with self.lock:
            self._authorize(operator,'security.alerts')
            if self.online:
                return self._admin('security_alerts',operator)
            alerts=[]
            for record in self.card.records():
                events=record.get('events',[]) if record['type']=='attempt' else [record]
                for event in events:
                    if event.get('kind') not in SECURITY_ALERTS or 'security' not in event.get('recipients',()):
                        continue
                    details=event.get('details',{})
                    alerts.append(dict(id=None,created_at=event['created_at'],event_type=event['kind'],
                        zone_id=details.get('zone_id',record.get('zone_id')),controller_name=details.get(
                            'controller_name',self.config.get('controller_name')),details_json=details,acknowledged_at=None,acknowledged_by=None))
            return sorted(alerts,key=lambda alert:alert['created_at'],reverse=True)[:500]

    def register_cameras(self, operator, devices):
        self._authorize(operator,'settings.manage')
        if self.online: return self._admin('register_cameras',operator,devices)
        known={c['device_identifier']:c for c in self._snapshot()['cameras']}
        if any(d['identifier'] not in known for d in devices):
            raise CardError('Nowe kamery wymagają połączenia z bazą.')
        return [dict(d,id=known[d['identifier']]['id']) for d in devices]

    def _admin(self, method, *args, **kwargs):
        with self.lock:
            if not self.online or self.simulate_db:
                raise ConnectionError('Operacja zarządzania wymaga połączenia z bazą SQL.')
            try:
                result=getattr(self.sql,method)(*args,**kwargs)
            except Exception as exc:
                if self._connection_error(exc): self._down()
                raise
            if method.startswith(('save_','change_','delete_','enroll','register_')):
                self.refresh_source(force=True)
            return result

    def __getattr__(self, name):
        if name.startswith('_'): raise AttributeError(name)
        return lambda *args,**kwargs:self._admin(name,*args,**kwargs)

    @staticmethod
    def _add_event(record, kind, details=None, recipients=(), severity='info'):
        record.setdefault('events',[]).append(dict(version=record['version'],kind=kind,details=details or {},
            recipients=list(recipients),severity=severity,created_at=utcnow()))

    def security_details(self, details):
        return expanded_alert(details, bool(self.config.get('extended_security_alerts')),self.capture_security_photo)

    def set_security_capture(self, callback):
        self.capture_security_photo=callback
        self.sql.capture_security_photo=callback

    def scan_if_available(self, scan):
        with self.lock:
            self.refresh_source(force=True)
            snapshot=self._snapshot()
            if not available(snapshot.get('availability',{}),self.config.get('controller_id')):
                aid=self.start_attempt('face',snapshot['revision'])
                outcome,reason=self.finish_attempt(aid,Decision('denied','controller_unavailable'))
                return dict(outcome=outcome,reason=reason)
        return scan()

    def _persist_attempt(self, record, pin=None):
        with self.lock:
            for event in record.get('events',[]):
                if 'security' in event.get('recipients',()) and event['version']==record['version']:
                    event['details']=self.security_details(event.get('details',{}))
            if self.online and not self.simulate_db:
                try:
                    result=self.sql.import_edge_record(record,validate_current=True,pin=pin)
                except Exception as exc:
                    if not self._connection_error(exc): raise
                    self._down()
                else:
                    record['decision'],record['reason']=result
                    try: self.card.acknowledge(record)
                    except OSError: pass
                    return result
            self._require_cache()
            if record['version']>0 and record['decision'] in ('pending','granted') and not available(self.cache.get('availability',{}),self.config.get('controller_id')):
                record.update(decision='denied',reason='controller_unavailable',finished_at=utcnow())
                for event in record.get('events',[]):
                    if event['version']==record['version'] and event['kind'].startswith('access_'):
                        event.update(kind='access_denied',details={'reason':'controller_unavailable'},recipients=[])
            zone=record.get('zone_id')
            if record.get('user_id') is not None and record['decision'] in ('pending','granted'):
                person=next((u for u in self.cache['users'] if u['id']==record['user_id']),None)
                if not person or person['status']!='active':
                    record.update(decision='denied',reason='person_no_longer_active')
            if record.get('user_id') is not None and record['decision'] in ('pending','granted'):
                zone=self._controller_zone(self.cache)
                record['zone_id']=zone
                if zone is None or not any(z['user_id']==record['user_id'] and z['zone_id']==zone for z in self.cache.get('user_zones',[])):
                    record.update(decision='denied',reason='zone_denied' if zone is not None else 'controller_zone_unknown',finished_at=utcnow())
                    if record['method'] in ('face','face_pin'):
                        self._add_event(record,'zone_access_alert',self.security_details({'controller_id':self.config['controller_id'],'zone_id':zone,'user_id':record['user_id']}),('security',),'warning')
                    for event in record.get('events',[]):
                        if event['version']==record['version'] and event['kind'].startswith('access_'):
                            event.update(kind='access_denied',details={'reason':record['reason']},recipients=[])
            try:
                self.card.write_record(record)
            except OSError:
                self._state('sd_write_failed',True)
                raise EntryStorageUnavailable('Brak SQL i możliwości zapisu na SD — dostęp zablokowany.')
            self._state('sd_write_failed',False)
            if record.get('reason')=='zone_denied' and record['method'] in ('face','face_pin'):
                self.notify(f"Użytkownik {record['user_id']} bez dostępu: manipulator {self.config.get('controller_name',self.config['controller_id'])}, strefa {zone} — powiadomiono ochronę (symulacja).",'error')
            self.maintenance(sync=False)
            return record['decision'],record.get('reason')

    def reception_state(self):
        # Read snapshots without waiting for a worker's SQL/SD lock on the GUI thread.
        enabled=self._controller_zone(self.cache)==1
        call=self.reception_call
        if not enabled or (call and call.get('expires') is not None and time.monotonic()>=call['expires']):
            call=None
        return dict(enabled=enabled,call=dict(call) if call else None)

    def reception_peer(self, endpoint_id, mode, address, port, pairing):
        with self.lock:
            assign=mode=='controller' and self._controller_zone(self.cache)!=1
            controller_id=self.config['controller_id'] if assign else None
            peers=self._admin('reception_peer',endpoint_id,mode,address,port,pairing,controller_id)
            if assign:
                self.refresh_source(force=True)
            return peers

    def ring_reception(self):
        with self.lock:
            state=self.reception_state()
            if not state['enabled']:
                return False
            call=state['call'] or dict(id=str(uuid.uuid4()),expires=time.monotonic()+120,intercom=False)
            self.record_event('reception_bell',{'call_id':call['id'],'zone_id':1,'simulation':True})
            self.reception_call=call
            return True

    def reception_action(self,operator,call_id,action):
        with self.lock:
            self.refresh_source(force=True)
            self._authorize(operator,'reception.control')
            state=self.reception_state()
            call=state['call']
            if not state['enabled'] or not call or call['id']!=call_id:
                raise ValueError('Wywołanie wygasło lub manipulator nie jest przypisany do strefy 1 — Recepcja.')
            if action not in ('intercom','end','open','security'):
                raise ValueError('Nieprawidłowa czynność recepcji.')
            if action=='open' and not available(self._snapshot().get('availability',{}),self.config.get('controller_id')):
                raise ValueError('Manipulator niedostępny według harmonogramu.')
            if action=='open' and any(a['decision']=='pending' for a in self.attempts.values()):
                raise ValueError('Najpierw zakończ trwającą próbę wejścia.')
            kind='reception_door_opened' if action=='open' else 'reception_security_called' if action=='security' else 'reception_intercom_ended' if action=='end' else 'reception_intercom'
            talking=not call['intercom'] if action=='intercom' else False
            self.record_event(kind,{'operator_id':operator,'call_id':call_id,'zone_id':1,
                                   'simulation':action!='intercom','intercom_active':talking},
                              ('security',) if action in ('open','security') else ())
            if action in ('open','end'):
                self.reception_call=None
            elif action=='intercom':
                self.reception_call['intercom']=talking
                if talking:
                    # Once answered, the conversation is ended explicitly by
                    # reception or the caller; it is not killed by the bell timeout.
                    self.reception_call['expires']=None
            return action

    def start_attempt(self, method, revision):
        with self.lock:
            self.refresh_source(force=True)
            record=dict(id=str(uuid.uuid4()),type='attempt',version=0,method=method,revision=revision,controller_id=self.config['controller_id'],
                started_at=utcnow(),finished_at=None,decision='pending',reason=None,user_id=None,observations=[],
                zone_id=self._controller_zone(self.cache))
            self._add_event(record,'access_started',{'method':method})
            self._persist_attempt(record)
            self.attempts[record['id']]=record
            return record['id']

    def finish_attempt(self, aid, decision, observations=()):
        with self.lock:
            record=self.attempts[aid]
            if record['decision']!='pending': raise ValueError('Attempt is no longer pending.')
            record=copy.deepcopy(record)
            record.update(version=record['version']+1,decision=decision.outcome,reason=decision.reason,user_id=decision.user_id,
                finished_at=None if decision.outcome=='pending' else utcnow(),observations=list(observations))
            if decision.outcome=='pending': record['method']='face_pin'
            details = {'reason':decision.reason}
            if decision.candidate_ids:
                record['candidate_ids'] = list(decision.candidate_ids)
                details['candidate_ids'] = record['candidate_ids']
            self._add_event(record,'access_'+decision.outcome,details)
            for obs in observations:
                if 'presentation' in obs: self._add_event(record,'presentation_checked',obs['presentation'])
                if 'antispoof' in obs: self._add_event(record,'antispoof_checked',obs['antispoof'])
            if decision.reason=='camera_check_pin':
                self._add_event(record,'camera_quality_check_requested',{'reason':'low_match_score'},('service','client'),'warning')
            result=self._persist_attempt(record)
            self.attempts[aid]=record
            return result

    def submit_pin(self, aid, pin, settings):
        with self.lock:
            self.refresh_source(force=True)
            record=copy.deepcopy(self.attempts[aid])
            if record['decision']!='pending' or record['method'] not in ('pin','face_pin'):
                raise ValueError('Start a new entry attempt.')
            settings=effective_settings(settings)
            if not available(self._snapshot().get('availability',{}),self.config.get('controller_id')):
                return self.finish_attempt(aid,Decision('denied','controller_unavailable'))
            try:
                blocked=self.pin_guard.blocked()
            except OSError:
                blocked=True
                unavailable=True
            else:
                unavailable=False
            person=None
            if not blocked and re.fullmatch(r'[0-9]{4,8}',pin):
                person=next((u for u in self._snapshot()['users'] if u.get('pin_verifier') and verify_pin(u['pin_verifier'],pin)),None)
            candidates = record.get('candidate_ids', ()) if record['reason']=='ambiguous_face_pin' else ()
            granted=bool(person and person['status']=='active' and (record['method']=='pin' or person['id']==record['user_id'] or person['id'] in candidates))
            prior=record['reason']
            uid=record['user_id'] if record['method']=='face_pin' else (person['id'] if person else None)
            if candidates and person and person['id'] in candidates:
                uid = person['id']
            reason=('pin_guard_unavailable' if unavailable else 'pin_locked') if blocked else ('pin_match' if granted else ('blocked_person' if person and person['status']!='active' else 'invalid_pin'))
            record.update(version=record['version']+1,user_id=uid,decision='granted' if granted else 'denied',reason=reason,finished_at=utcnow())
            self._add_event(record,'access_'+record['decision'],{'reason':reason,'method':record['method']},
                            ('administrator',) if granted and prior=='camera_check_pin' else ())
            if reason=='invalid_pin':
                try:
                    failures,triggered=self.pin_guard.failure(settings['pin_failure_limit'],
                        settings['pin_failure_window_seconds'],settings['pin_block_seconds'])
                except OSError:
                    record['reason']='pin_guard_unavailable'
                    record['events'][-1]['details']['reason']='pin_guard_unavailable'
                else:
                    if triggered:
                        self._add_event(record,'pin_failure_limit',{'failures':failures,
                            'block_seconds':settings['pin_block_seconds'],'controller_name':self.config.get('controller_name'),
                            'zone_id':record.get('zone_id')},('security',),'error')
            result=self._persist_attempt(record,pin=pin if granted else None)
            self.attempts[aid]=record
            return result

    def record_event(self, kind, details, recipients=(), camera=None, *, already_logged=False, severity=None):
        if 'security' in recipients:
            details=self.security_details(details)
        record=dict(id=str(uuid.uuid4()),type='event',version=1,kind=kind,details=details,camera=camera,
            severity=severity or ('warning' if recipients else 'info'),recipients=list(recipients),created_at=utcnow())
        with self.lock:
            if self.online and not self.simulate_db:
                try:
                    if already_logged:
                        self._import_logged_record(record)
                    else:
                        self.sql.import_edge_record(record)
                    return
                except Exception as exc:
                    if not self._connection_error(exc): raise
                    self._down()
            self.card.write_record(record)

    def record_power_event(self, kind, observed_at, percent=None, simulated=False):
        self.record_event(kind,power_event_details(kind,observed_at,percent,simulated),
                          ('client','service'),already_logged=True,severity=POWER_EVENTS[kind])

    def record_start_spam(self):
        with self.lock:
            snapshot=self._snapshot()
            self.record_event('login_start_spam',{'presses':5,'window_seconds':10,'quiet_seconds':30,
                'controller_name':self.config.get('controller_name'),
                'zone_id':self._controller_zone(snapshot)},('security',),already_logged=True)

    def camera_event(self, camera, kind, details, recipients=(), *, already_logged=False):
        self.record_event(kind,details,recipients,camera,already_logged=already_logged)
