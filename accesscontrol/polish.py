"""Polish presentation labels; persisted identifiers remain language-independent."""
import json
import re
from datetime import datetime, timezone

SETTING_LABELS = {
    'antispoof_threshold':'Próg antyspoofingu (wynik modelu 0,50–0,99)',
    'face_grant_threshold':'Próg zatwierdzenia twarzy',
    'face_pin_threshold':'Próg żądania PIN-u',
    'face_camera_check_threshold':'Próg sprawdzenia kamery i PIN-u',
    'pin_failure_limit':'Liczba błędnych PIN-ów do powiadomienia',
    'pin_timeout_seconds':'Czas na wpisanie PIN-u (s)',
    'pin_failure_window_seconds':'Okno zliczania błędnych PIN-ów (s)',
    'pin_block_seconds':'Czas blokady weryfikacji PIN-u (s)',
    'battery_monitor_threshold':'Próg ciągłego monitoringu baterii (%)',
    'battery_critical_threshold':'Próg krytyczny baterii (%)',
    'camera_failure_timeout_seconds':'Czas wykrycia awarii kamery (s)',
    'scan_timeout_seconds':'Maksymalny czas skanowania (s)',
    'message_display_seconds':'Czas wyświetlania komunikatu (s)',
    'access_history_retention_years':'Okres przechowywania historii (lata)',
}
PERMISSION_LABELS = {
    'reception.control':'Recepcja — podgląd, interkom i otwarcie drzwi',
    'zones.manage':'Tworzenie stref niestandardowych','zone_created':'Utworzono strefę',
    'users.zones':'Przypisywanie użytkowników do stref','controllers.zones':'Zmiana strefy manipulatora',
    'users.view':'Podgląd osób','users.create':'Dodawanie osób',
    'users.edit':'Edycja osób i rejestracja twarzy','users.delete':'Usuwanie osób',
    'pins.change':'Zmiana PIN-u','pins.test':'Sprawdzanie PIN-u',
    'history.view':'Podgląd historii wejść','diagnostics.view':'Podgląd pełnej diagnostyki',
    'service.mode':'Tryb serwisowy', 'security.alerts':'Podgląd i potwierdzanie alertów ochrony',
    'roles.manage':'Zarządzanie rolami',
    'operators.manage':'Zarządzanie operatorami','settings.manage':'Zarządzanie konfiguracją',
}
LABELS = {
    'presentation_checked':'Kontrola kadru i obrysu wokół twarzy',
    'presentation_border_suspected':'Podejrzenie prezentacji zdjęcia lub ekranu — prostokątny obrys wokół twarzy i niepotwierdzona żywa twarz',
    'face_too_close':'Twarz zbyt blisko lub częściowo poza kadrem — odsuń się od kamery',
    'face_blurred':'Obraz twarzy nieostry — sprawdź ostrość i spróbuj ponownie',
    'camera_partially_blocked':'Kamera jest częściowo zasłonięta — odsłoń obiektyw i spróbuj ponownie',
    'face_partially_blocked':'Twarz jest częściowo zasłonięta — odsłoń twarz i spróbuj ponownie',
    'quality_issue':'Problem z kadrem', 'border_detected':'Wykryto obrys',
    'border_confirmed':'Obrys potwierdzony w kolejnych klatkach (sygnał pomocniczy)',
    'border_samples':'Kolejne klatki z obrysem',

    'zone_access_alert':'Rozpoznany użytkownik bez dostępu do strefy — alert do ochrony',
    'user_id':'Użytkownik', 'ambiguous_face_pin':'Twarz pasuje do kilku kont. Wymagany PIN.',
    'candidate_ids':'Identyfikatory kandydatów', 'accepted_face_matches':'Zaakceptowane podobieństwo do kont',
    'controller_zone_unknown':'Brak zapamiętanej strefy manipulatora — dostęp offline zablokowany','zone_ids':'Strefy','zone_id':'Strefa','zone_denied':'Brak dostępu do strefy manipulatora','user_zones_changed':'Zmieniono strefy użytkownika','controller_zone_changed':'Zmieniono strefę manipulatora',
    'info':'Informacja','warning':'Ostrzeżenie',
    'database_offline':'Baza SQL offline — powiadomiono klienta i serwis (symulacja)',
    'database_offline_restored':'Przywrócono połączenie z SQL — powiadomiono klienta i serwis (symulacja)',
    'sd_unavailable':'Karta SD niedostępna — powiadomiono klienta i serwis (symulacja)',
    'sd_unavailable_restored':'Przywrócono dostęp do karty SD — powiadomiono klienta i serwis (symulacja)',
    'sd_full':'Karta SD pełna — powiadomiono klienta i serwis (symulacja)',
    'sd_full_restored':'Karta SD ponownie ma wolne miejsce — powiadomiono klienta i serwis (symulacja)',
    'offline_storage_90':'Karta SD zajęta w co najmniej 90%, system nadal offline — powiadomiono klienta i serwis (symulacja)',
    'offline_storage_90_restored':'Ustąpił alarm zapełnienia karty przy pracy offline',
    'sd_cleaned':'Automatyczne czyszczenie SD: usunięto najstarsze logi potwierdzone w SQL',
    'sd_write_failed':'Nie można zapisać wejścia ani w SQL, ani na SD — dostęp zablokowany',
    'sd_write_failed_restored':'Przywrócono możliwość zapisu logów na SD',
    'controller_simulated_offline':'Włączono symulację manipulatora offline ponad 24 h',
    'controller_simulated_offline_restored':'Wyłączono symulację manipulatora offline',
    'controller_offline':'Manipulator offline ponad 24 godziny',
    'controller_restored':'Przywrócono kontakt z manipulatorem',
    'simulation':'Symulacja',
    'simulated':'symulacja',
    'controller':'Manipulator',
    'controller_id':'ID manipulatora',
    'threshold_hours':'Próg godzin',

    'camera_night_mode':'Wykryto czarny lub jednolicie szary obraz — przełączenie w tryb nocny (symulacja)',
    'camera_scan_obscured':'Nie wykryto obrazu przez 5 sekund — kamera może być zasłonięta przysłoną',
    'camera_shutter_suspected':'Nie wykryto obrazu — sprawdź, czy kamera jest zasłonięta przysłoną',
    'emergency_power':'System pracuje na zasilaniu awaryjnym',
    'primary_power_restored':'Przywrócono zasilanie podstawowe',
    'battery_monitoring':'Niski poziom baterii — ciągły monitoring',
    'battery_critical':'Krytyczny poziom baterii — wymagane natychmiastowe działanie',
    'battery_percent':'Poziom baterii (%)',
    'pin_locked':'Weryfikacja PIN-u czasowo zablokowana',
    'pin_guard_unavailable':'Niedostępny bezpieczny licznik prób PIN',
    'block_seconds':'Czas blokady (s)',
    'observed_at':'Czas wykrycia',
    'login':'Login','display_name':'Nazwa operatora','role_name':'Rola','name':'Nazwa roli','role_type':'Typ roli',
    'antispoof_checked':'Weryfikacja antyspoofingowa',
    'spoof_suspected':'Podejrzenie zdjęcia lub ekranu — odmowa wejścia',
    'antispoof_uncertain':'Nie udało się zweryfikować twarzy. Spróbuj ponownie',
    'smile_required':'Nie potwierdzono uśmiechu podczas dodatkowego sprawdzenia',
    'live':'Zaakceptowana','spoof':'Podejrzenie zdjęcia lub ekranu','uncertain':'Wynik niejednoznaczny',
    'state':'Wynik','live_score':'Wynik klasy żywej twarzy','attack_score':'Wynik klasy ataku',
    'model_results':'Wyniki modeli','sha256':'Suma kontrolna','threshold':'Próg','samples':'Liczba kolejnych klatek',

    **SETTING_LABELS, **PERMISSION_LABELS,
    'Administrator':'Administrator','Reception':'Recepcja','Service':'Serwis','Security':'Ochrona','Viewer':'Obserwator',
    'id':'ID','first_name':'Imię','last_name':'Nazwisko','status':'Status','started_at':'Data rozpoczęcia',
    'method':'Metoda','decision':'Decyzja','reason_code':'Powód','reason':'Powód',
    'reception_security_called':'Recepcja wezwała ochronę',
    'reception_bell':'Dzwonek do recepcji', 'reception_intercom':'Interkom recepcji',
    'reception_intercom_ended':'Zakończono rozmowę z recepcją',
    'reception_door_opened':'Recepcja otworzyła drzwi (symulacja)',
    'active':'Aktywna','blocked':'Zablokowana','deleted':'Usunięta','face':'Twarz','pin':'PIN','face_pin':'Twarz i PIN',
    'granted':'Zatwierdzono','denied':'Odmowa','pending':'Oczekiwanie','retry':'Ponowna próba','error':'Błąd','interrupted':'Przerwano',
    'camera_unavailable':'Kamera niedostępna','camera_image_blocked':'Nie wykryto twarzy, sprawdź czy kamera jest włączona',
    'obscured':'Obraz czarny lub jednolicie szary','checking_image':'Sprawdzanie obrazu',
    'camera_obscured':'Obraz kamery czarny lub jednolicie szary','camera_checking_image':'Sprawdzanie obrazu kamery',
    'online':'Działa','unavailable':'Awaria','unverified':'Niezweryfikowana',
    'both_cameras_unavailable':'Awaria obu kamer','face_match':'Rozpoznano twarz','pin_match':'Poprawny PIN',
    'camera_check_pin':'Sprawdzenie kamery i PIN','multiple_faces':'Wiele twarzy','no_usable_face':'Brak twarzy do rozpoznania',
    'different_people':'Różne osoby przed kamerami','inconsistent_camera_results':'Sprzeczne wyniki kamer',
    'unknown_person':'Nieznana osoba','ambiguous_match':'Niejednoznaczne dopasowanie','blocked_person':'Osoba zablokowana',
    'person_no_longer_active':'Osoba nie jest już aktywna','invalid_pin':'Niepoprawny PIN','pin_timeout':'Minął czas na PIN',
    'cancelled':'Anulowano','application_closed':'Zamknięto aplikację','cameras_recovered':'Kamery odzyskały obraz',
    'login_start_spam':'Wielokrotne uruchamianie logowania',
    'presses':'Liczba naciśnięć','window_seconds':'Okno czasowe (s)','quiet_seconds':'Cisza do ponownego uzbrojenia (s)',
    'service_scan_failed':'Skan serwisowy wykrył problem','service_scan_passed':'Test zakończony poprawnie',
    'service_models_unavailable':'Nie można wczytać modeli rozpoznawania',
    'service_camera_not_configured':'Kamera nie jest skonfigurowana',
    'service_log_unavailable':'Brak zapisu diagnostyki',
    'scan_failed':'Błąd skanowania','low_match_score':'Niski wynik dopasowania',
    'service':'Serwis','administrator':'Administrator','client':'Klient','security':'Ochrona','simulated':'symulacja',
    'schema_initialized':'Zainicjalizowano schemat bazy','settings_changed':'Zmieniono ustawienia',
    'person_saved':'Zapisano osobę','pin_changed':'Zmieniono PIN','pin_tested':'Sprawdzono PIN','person_deleted':'Usunięto osobę',
    'template_count':'Liczba wzorców',
    'face_enrolled':'Zarejestrowano twarz','role_saved':'Zapisano rolę','role_deleted':'Usunięto rolę','operator_saved':'Zapisano operatora',
    'permission_conflict_changed':'Zmieniono konflikt uprawnień','cameras_configured':'Skonfigurowano kamery',
    'access_started':'Rozpoczęto próbę wejścia','access_granted':'Zatwierdzono wejście','access_denied':'Odmowa wejścia',
    'access_pending':'Oczekiwanie na PIN','access_retry':'Wymagana ponowna próba','access_error':'Błąd próby wejścia',
    'access_interrupted':'Przerwano próbę wejścia','camera_quality_check_requested':'Zlecono sprawdzenie jakości obrazu',
    'pin_failure_limit':'Osiągnięto limit błędnych PIN-ów','camera_online':'Kamera działa',
    'camera_unavailable':'Kamera niedostępna','camera_unverified':'Kamera niezweryfikowana',
    'camera_quality_suspected':'Podejrzenie niskiej jakości obrazu','history_retention_applied':'Wykonano retencję historii',
    'camera':'Kamera','detail':'Szczegóły','before':'Przed zmianą','after':'Po zmianie','revision':'Wersja',
    'version':'Wersja','matches':'Zgodność','model':'Model','role_id':'ID roli','permissions':'Uprawnienia',
    'target_id':'ID operatora','left':'Uprawnienie A','right':'Uprawnienie B','removed':'Usunięto',
    'devices':'Urządzenia','failures':'Nieudane próby','years':'Lata','attempts_removed':'Usunięte próby',
    'Waiting for first frame':'Oczekiwanie na pierwszy obraz',
    'Configured camera is absent from DirectShow enumeration':'Skonfigurowana kamera nie jest dostępna',
    'Camera did not return a frame':'Kamera nie zwróciła obrazu',
    'Low image detail; check lighting, focus and lens. This is a heuristic.':'Mało szczegółów obrazu; sprawdź oświetlenie, ostrość i obiektyw. Ocena orientacyjna.',
}
ERRORS = {
    'Database operation is busy. Retry shortly.':'Trwa operacja na bazie. Spróbuj ponownie za chwilę.',
    'Database name must use letters, digits and underscores, starting with a letter.':'Nazwa bazy musi zaczynać się literą i zawierać tylko litery, cyfry i podkreślenia.',
    'Initialize the database first.':'Najpierw zainicjalizuj bazę danych.',
    'Provide first name, last name and a valid status.':'Podaj imię, nazwisko i poprawny status.',
    'Person no longer exists.':'Ta osoba już nie istnieje.',
    'This PIN is already assigned. Choose another code.':'Ten PIN jest już przypisany. Wybierz inny kod.',
    'Invalid role name or permissions.':'Niepoprawna nazwa roli lub uprawnienia.',
    'Built-in roles are read-only. Create a custom role.':'Role wbudowane są tylko do odczytu. Utwórz rolę niestandardową.',
    'Provide login and display name.':'Podaj login i nazwę wyświetlaną.',
    'Keep at least one built-in Administrator operator.':'Musi pozostać co najmniej jeden operator z wbudowaną rolą Administrator.',
    'Attempt is no longer pending.':'Ta próba już nie oczekuje na zakończenie.',
    'Start a new entry attempt.':'Rozpocznij nową próbę wejścia.',
    'PIN is not enabled for this attempt.':'PIN nie jest dostępny dla tej próby.',
    'PIN must contain 4 to 8 digits.':'PIN musi zawierać od 4 do 8 cyfr.',
    'PIN is too simple. Choose another code.':'PIN jest zbyt prosty. Wybierz inny kod.',
    'Face thresholds must satisfy 0 <= low < PIN < grant <= 100.':'Progi muszą spełniać: 0 ≤ sprawdzenie kamery < PIN < zatwierdzenie ≤ 100.',
    'Invalid recognition score':'Niepoprawny wynik rozpoznania',
    'Enroll at least one face for the current recognition model.':'Zarejestruj co najmniej jedną twarz dla bieżącego modelu.',
    'Selected camera has no fresh image.':'Wybrana kamera nie ma aktualnego obrazu.',
    'Enrollment requires exactly one visible face.':'Rejestracja wymaga dokładnie jednej widocznej twarzy.',
    'Download the YuNet and SFace models first (python download_models.py).':'Brak modeli YuNet lub SFace. Wskaż pliki ONNX z folderu models w zakładce Konfiguracja.',
    'Invalid face embedding':'Niepoprawny wzorzec twarzy',
}

LABELS.update({
    'controller_unavailable':'Manipulator niedostępny według harmonogramu',
    'availability_changed':'Zmieniono harmonogram dostępności',
    'sql_connection_failed':'Nie udało się połączyć z SQL — szczegóły zapisano w sql-connection.log',
    'service_console_started':'Uruchomiono tryb serwisowy PIN-em',
    'service_pin_auth_started':'Rozpoczęto logowanie do trybu serwisowego',
    'service_console_exited':'Zakończono tryb serwisowy',
    'service_pin_cancelled':'Anulowano wpisywanie PIN-u serwisowego',
    'service_repair_succeeded':'Wykonano akcję naprawczą trybu serwisowego',
    'service_repair_failed':'Akcja naprawcza trybu serwisowego nie powiodła się',
    'service_module_disabled':'Wyłączono moduł zgłaszający błąd',
    'service_module_disable_failed':'Nie udało się wyłączyć modułu zgłaszającego błąd',
    'service_options_changed':'Zmieniono konfigurację trybu serwisowego i ochrony',
    'service_pin_locked':'PIN serwisowy nadal zablokowany',
    'service_console_disabled':'Próba uruchomienia wyłączonego trybu serwisowego — alert ochrony',
    'service_pin_invalid':'Niepoprawny PIN serwisowy',
    'service_pin_limit':'Osiągnięto limit prób PIN-u serwisowego — alert ochrony',
    'extended_alert':'Alert rozszerzony (symulacja)',
    'photo_status':'Zdjęcie', 'captured':'dołączono',
})


def label(value):
    return LABELS.get(str(value),str(value))


TIMESTAMP_FORMAT = '%Y-%m-%d %H:%M:%S'
ISO_DATETIME = re.compile(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?')


def display_timestamp(value):
    """Render a persisted UTC or offset-aware timestamp in local whole seconds."""
    if value is None:
        return ''
    if isinstance(value, str) and ISO_DATETIME.fullmatch(value):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone().strftime(TIMESTAMP_FORMAT)
    return str(value)


def details_text(value):
    if isinstance(value, datetime):
        return display_timestamp(value)
    if isinstance(value,str):
        if ISO_DATETIME.fullmatch(value):
            return display_timestamp(value)
        try:
            value=json.loads(value)
        except (ValueError,TypeError):
            return label(value)
    if isinstance(value,dict):
        if {'controller_name','previous_zone_id','zone_id','operator_name','operator_login'} <= value.keys():
            from .zones import zone_title
            return (f"Manipulator {value['controller_name']} przypisano do strefy {zone_title(value['zone_id'],{value['zone_id']:value['zone_name']} if value.get('zone_name') else None)}. "
                    f"Poprzednia strefa: {zone_title(value['previous_zone_id'],{value['previous_zone_id']:value['previous_zone_name']} if value.get('previous_zone_name') else None)}. "
                    f"Zmiany dokonał: {value['operator_name']} ({value['operator_login']}).")
        return '; '.join(f'{label(k)}: {details_text(v)}' for k,v in value.items() if k!='photo_jpeg_b64')
    if isinstance(value,list):
        return ', '.join(details_text(v) for v in value)
    if isinstance(value,bool):
        return 'tak' if value else 'nie'
    if isinstance(value,float):
        return f'{value:.2f}'
    return '' if value is None else label(value)


def error_text(error):
    text=str(error)
    if text in ERRORS:
        return ERRORS[text]
    for prefix,translation in [('The selected operator does not have permission: ','Operator nie ma uprawnienia: '),('Invalid integer setting: ','Niepoprawne ustawienie całkowite: '),('Invalid timeout: ','Niepoprawny czas: ')]:
        if text.startswith(prefix):
            return translation+label(text[len(prefix):])
    # Keep driver diagnostics intact so their error codes remain useful for support.
    return 'Szczegóły błędu: '+text
