# Centrala i manipulator prezentacyjny — 1.4.24

## Uruchomienie przez prowadzącego

1. Na komputerze z SQL skonfiguruj i sprawdź bazę w pełnym `FaceAccessControl.exe`. Zapisz konfigurację i hasło. Baza musi być zainicjalizowana. Pozostaw folder `models` obok plików EXE.
2. Z tego samego konta Windows uruchom `FaceAccessGateway.exe`, następnie **Uruchom centralę**. Centrala korzysta z konfiguracji i magazynu poświadczeń pełnej aplikacji. Inni uczestnicy ich nie otrzymują.
3. W Zaporze Windows dopuść na komputerze centrali TCP 47863 (HTTPS) i UDP 47863 (wykrywanie), tylko w sieci prezentacji. Komputery muszą mieć łączność; izolacja klientów Wi-Fi i różne VLAN-y mogą blokować automatyczne wykrywanie. Nie trzeba otwierać SQL dla uczestników.
4. Zaznacz **Prezentacja: pozwól nowym manipulatorom dołączać**. Wybierz **Eksportuj ZIP dla uczestników**. Rozdaj TEN plik, nie całą paczkę administracyjną. Zawiera EXE, profil konkretnej centrali i opcjonalny dźwięk dzwonka. Nie zawiera loginu SQL, wzorców twarzy ani bazy.
5. Uczestnik rozpakowuje ZIP, uruchamia `FaceAccessManipulator.exe` na Windows 11 i zezwala na kamerę. Wykrywane są pierwsze dwie kamery, a przy jednej używany jest wariant jednokamerowy. Uczestnik nie wybiera roli, strefy ani parametrów SQL.
6. W pełnej aplikacji odśwież listę manipulatorów i przypisz strefę nowemu urządzeniu (nazwa komputera i UUID). Bez przypisania strefy dostęp pozostaje zablokowany. W razie potrzeby zarejestruj uczestnika i nadaj mu prawa do tej strefy. Dołączenie komputera nie nadaje praw osobie.
7. Po dołączeniu uczestników wyłącz możliwość nowych rejestracji. Już zarejestrowane manipulatory nadal działają. Zamknięcie centrali odłącza wszystkie manipulatory.

## Działanie i ograniczenia prezentacji

- Rozpoznawanie, antyspoofing, PIN, sprawdzanie stref i zapis historii wykonuje centrala. Klient wysyła JPEG i wpisany PIN przez TLS. Nie przesyła decyzji, identyfikatora rozpoznanej osoby ani wektora twarzy do zatwierdzenia.
- Certyfikat centrali jest przypięty do paczki uczestnika. Sprawdzenie następuje przed wysłaniem PIN-u lub tokenu. Zmiana IP nie wymaga nowej paczki; zmiana certyfikatu lub zaproszenia wymaga eksportu.
- Wykrywanie UDP jest uwierzytelniane zaproszeniem. Po dołączeniu każde urządzenie otrzymuje własny token zapisany w `%LOCALAPPDATA%/FaceAccessManipulator`. Centrala zapisuje tylko jego skrót. Zaproszenie jest przeznaczone dla uczestników prezentacji, a nie do publicznego publikowania.
- Brak łączności z centralą blokuje manipulator. Po około 5 sekundach nieaktywności centrala anuluje oczekiwanie na PIN. Po ponownym połączeniu trzeba rozpocząć nową próbę. Klient nie ma lokalnej kopii użytkowników ani trybu SQL offline. Awarię samego SQL obsługuje dotychczasowy mechanizm SD po stronie centrali.
- W tej wersji centrala przyjmuje do 16 aktywnych manipulatorów i 100 zarejestrowanych urządzeń. Rozpoznaje jedną osobę naraz; pozostałym zwraca komunikat o zajętości. To celowe ograniczenie współdzielonych modeli na laptopie, nie deklaracja obsługi 16 równoległych skanów.
- Do rozpoczęcia próby potrzebny jest aktualny obraz z co najmniej jednej kamery. Uproszczony klient nie uruchamia samodzielnego dostępu PIN po odłączeniu kamer.
- Dzwonek klienta gra lokalnie (jeśli do eksportu dodano skonfigurowany WAV), zapisuje zdarzenie `terminal_bell` i pokazuje je w oknie centrali. **Nowy klient nie obsługuje jeszcze panelu recepcji, zdalnego otwierania ani głosowego interkomu.** Istniejący interkom i dzwonek 1:1 pozostają w pełnej aplikacji bez zmian.
- Centrala jest aplikacją z oknem, którą trzeba pozostawić uruchomioną. Nie jest jeszcze usługą Windows uruchamianą przed zalogowaniem użytkownika.
- Interfejs API udostępnia wyłącznie dołączenie, połączenie, obraz, rozpoczęcie/anulowanie próby, PIN, status i dzwonek. Nie udostępnia SQL, konfiguracji, historii, list użytkowników ani operacji administratora. Posiadacz paczki/tokenu może odtworzyć dozwolone wywołania protokołu innym programem; celem jest ograniczenie operacji i ukrycie poświadczeń SQL, nie rozpoznawanie pliku EXE jako jedynego zaufanego klienta.
- Model prezentacyjny: urządzenia uczestników są zaufane jako źródła obrazu. TLS i antyspoofing nie stanowią sprzętowego potwierdzenia, że klatka pochodzi z fizycznej kamery. Pakiet nie jest przeznaczony do publicznego wystawienia w Internecie.

## Weryfikacja

Testy protokołu obejmują autoryzację, izolację urządzeń, brak operacji administracyjnych, certyfikat TLS, walidację JPEG, świeżość klatek, brak PIN bez rozpoczętej próby, timeout i utratę połączenia. Build Windows wykonuje test uruchomienia obu nowych EXE. Rzeczywista kamera, SQL, zapora i komunikacja dwóch komputerów wymagają testu na miejscu.
