"""Real startup checks; the GUI separately enforces a ten-second minimum."""
import time
import numpy as np
from .database import Database
from .resilient import ResilientDatabase
from .service import AccessService
from .cameras import detect_devices
from .power import read_ac_power


def boot_system(config, password, report):
    report('BOOT: sprawdzanie zasilania…','technical')
    power=read_ac_power()
    report('Zasilanie: '+('podstawowe' if power is True else 'awaryjne — bateria' if power is False else 'stan niedostępny'),'info')
    db=None
    service=None
    sql_error=None
    devices=[]
    if config.get('server') and config.get('database'):
        report('BOOT: sprawdzanie SQL i szyfrowanej karty SD…','technical')
        db=ResilientDatabase(Database(config,password),config,report)
        try:
            db.health()
            if not db.online and db.last_health_error:
                sql_error=db.last_health_error
                report(sql_error,'error')
            report('SQL: online.' if db.online else 'SQL: offline — używana kopia użytkowników z karty SD.','success' if db.online else 'info')
            report('Karta SD: '+str(db.card.root),'technical')
            status=db.card.check_write()
            report(f"Karta SD: zapis sprawny, zajętość {status['percent']:.1f}%.",'success')
        except Exception as exc:
            sql_error=str(exc)
            report('Magazyn danych: '+str(exc),'error')
        if db.cache is not None:
            service=AccessService(db,config)
    else:
        sql_error='Brak konfiguracji SQL. Uzupełnij serwer i bazę w zakładce Konfiguracja.'
        report('SQL: '+sql_error,'error')
    report('BOOT: wykrywanie kamer…','technical')
    try:
        devices=detect_devices()
        report(f'Wykryto kamer: {len(devices)}.','info')
        saved=config.get('cameras',[])
        if service and saved:
            available={d['identifier']:d for d in devices}
            registered=[]
            for camera in saved:
                current=available.get(camera['identifier'])
                registered.append(dict(camera,index=current['index'] if current else camera['index']))
                if current is None: report('Brak kamery: '+camera['name'],'error')
            service.start_cameras(registered)
            deadline=time.monotonic()+max(3,db.cache['settings']['camera_failure_timeout_seconds'])
            while time.monotonic()<deadline:
                snapshots=service.snapshots(db.cache['settings'])
                if snapshots and all(s.get('timestamp') for s in snapshots): break
                time.sleep(0.1)
            for snapshot in service.snapshots(db.cache['settings']):
                report('Kamera '+snapshot['device']['name']+': '+('Wykryto' if snapshot.get('timestamp') else 'Nie wykryto'),
                       'success' if snapshot.get('timestamp') else 'error')
        elif service:
            report('Kamery nie zostały jeszcze skonfigurowane.','error')
    except Exception as exc:
        report('Sprawdzanie kamer: '+str(exc),'error')
    models_ok=False
    report('BOOT: wczytywanie YuNet, SFace i antyspoofingu…','technical')
    try:
        target=service or AccessService(None,config)
        target.load_models()
        sample=np.zeros((160,160,3),dtype=np.uint8)
        target.engine.extract_details(sample)
        # Warm the recognition network and anti-spoofing model silently.
        target.engine.recognizer.feature(np.zeros((112,112,3),dtype=np.uint8))
        target.antispoof.evaluate(sample,(40,40,60,60),0.8)
        models_ok=True
        report('Modele wczytane.','success')
        if service and service.cameras:
            report('BOOT: sprawdzanie kamer…','technical')
            for camera in service.cameras:
                try:
                    # The camera check answers whether a frame is arriving;
                    # face detection is only a silent warm-up probe and must
                    # never turn a working camera into "Nie wykryto".
                    snapshot=camera.snapshot()
                    detected=bool(snapshot.get('timestamp'))
                    # One silent probe lets the camera/engine settle before the
                    # first real access attempt. Boot reports only the simple
                    # result, never enrollment diagnostics.
                    service.enrollment_sample(camera.device['id'])
                    status='Sprawdzono' if detected else 'Nie wykryto'
                except Exception:
                    status='Sprawdzono' if locals().get('detected',False) else 'Nie wykryto'
                report(f"BOOT: kamera {camera.device['name']}: {status}",
                       'success' if status=='Sprawdzono' else 'warning')
        elif service:
            report('BOOT: sprawdzanie kamer: Nie wykryto','warning')
    except Exception as exc:
        report('Modele niedostępne: '+str(exc),'error')
    return dict(db=db if service else None,service=service,devices=devices,models_ok=models_ok,
                sql_error=sql_error)
