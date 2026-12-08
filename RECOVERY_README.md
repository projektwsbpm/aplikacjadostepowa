# Face Access Control — odzyskanie zmian (wersja bazowa 1.4.27)

Paczka zawiera wyłącznie pełne zmienione i nowe pliki do nałożenia na repozytorium `projektwsbpm/aplikacjadostepowa`. Nie jest pełną kopią repozytorium ani gotowym EXE. Nie nadpisano repozytorium.

## Zakres
- 2: symbole kamer przeniesione nad przycisk skanowania.
- 5: podglądy serwisowy, kalibratora i recepcji LAN odbijane poziomo; rejestracja już miała odbicie. Nie zmieniono klatek używanych do rozpoznawania, wzorców ani transmisji JPEG. Usunięto wybór orientacji w kalibratorze.
- 6: zakładki zarządzania, konfiguracji i diagnostyki zależą od rzeczywistych uprawnień; domyślna rola Reception traci users.view/history.view przy inicjalizacji schematu. Zabezpieczono też starsze cache offline. Nie zmieniono ról własnych.
- 7: rzeczywisty poziom baterii, alert odłączenia AC, progi monitoringu i krytyczny (50/20), symulacja kolejnych progów po wykryciu pracy na baterii, 5 s odstępu; powiadomienia symulowane do klienta i serwisu. Kolejka ponawia zapis.
- 8: wspólny licznik błędów PIN w aplikacji (PIN-only oraz twarz + PIN), szyfrowany trwały plik lokalny na manipulator (poza symulowaną kartą SD), domyślne 3/60/60; poprawny PIN nie resetuje licznika, blokada nie wpływa na bezpośrednią biometrię. Zaktualizowano też starszą bezpośrednią ścieżkę Database.submit_pin. Przy błędzie szyfrowanego licznika PIN aplikacja odmawia dostępu tą metodą. Nie synchronizuje się stanu blokady między różnymi instalacjami używającymi tego samego identyfikatora; założenie jeden proces na manipulator. W starych ustawieniach bez klucza pin_block_seconds okno równe 300 jest traktowane jako poprzednia wartość domyślna i zmieniane na 60; inne wartości pozostają.

## Pozostałe wymagania — NIE WDROŻONO
1. Rozbudowany tryb serwisowy, przytrzymanie spacji i PIN serwisu, przełączniki dzwonka i rozszerzone alerty ze zdjęciem.
3. Tryb demonstracyjny bez SQL z ulotnymi danymi.
4. Kalendarz dostępności manipulatorów i święta.

Nie podniesiono numeru wersji do 1.4.30, ponieważ backlog nie jest zamknięty. Brak testu integracji Windows/Qt/SQL i pełnego buildu EXE. Repozytorium źródłowe odczytano przez GitHub; 12 bazowych plików potwierdzono sumami blob SHA-1, a nie wygenerowanymi rekonstrukcjami. Manifest podaje identyfikatory źródłowe zmienionych plików. Testy znajdują się w tests/. Testy wymagające Qt/ODBC/Windows należy uruchomić w CI repozytorium. Przed scaleniem porównać diff, uruchomić workflow build i przetestować scenariusze na sprzęcie.

Sugerowany commit: `Recover verified UI, battery and PIN changes from 1.4.27`.

## Wynik weryfikacji lokalnej
- Wszystkie 14 plików Python: poprawna składnia (AST).
- `python -m pytest -q tests/test_pin_guard.py tests/test_power.py -k "not queue"`: 8 passed, 1 deselected.
- Test kolejki GUI pominięty: brak PySide6 i pyodbc. Brak rzeczywistego SQL Server, kamer i Windows.
