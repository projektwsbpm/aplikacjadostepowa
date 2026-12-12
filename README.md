# SQL Server i sterownik ODBC

## SQL Server Express

[Pobierz SQL Server 2022 Express — Microsoft](https://www.microsoft.com/en-us/download/details.aspx?id=108838)

1. Zainstaluj silnik **SQL Server Express**. Przy instalacji niestandardowej wybierz **Database Engine Services**.
2. Zapisz nazwę instancji. Dla `SQLEXPRESS` lokalny adres to `.\SQLEXPRESS`.
3. Wybierz uwierzytelnianie Windows. Konto inicjalizujące bazę musi mieć uprawnienia SQL do utworzenia bazy i tabel; podczas instalacji niestandardowej użyj **Add Current User**.
4. Sprawdź w usługach Windows, czy **SQL Server (SQLEXPRESS)** działa, i ustaw automatyczne uruchamianie.

Jeżeli masz już dostępną instancję SQL Server, nie musisz instalować kolejnej.

W aplikacji, w **3 · Konfiguracja**, wpisz serwer i nazwę bazy, np. `FaceAccessControl`. Wybierz **Uwierzytelnianie Windows**, zaznacz **Utwórz bazę, jeśli nie istnieje** i kliknij **Inicjalizuj bazę**. Dla istniejącej bazy użyj **Połącz / sprawdź**. Przy kolejnych uruchomieniach połączenie jest automatyczne.

Dla lokalnej instancji szkolnej z certyfikatem samopodpisanym dostępna jest opcja **Ufaj certyfikatowi serwera (lokalne środowisko szkolne)**. Pomija sprawdzanie certyfikatu, zachowując szyfrowanie.

Logowanie SQL wymaga trybu mieszanego i skonfigurowanego loginu na serwerze. Po udanym połączeniu aplikacja zapisuje hasło jawnym tekstem w `%LOCALAPPDATA%\FaceAccessControl\sql-credentials.json`. Opcjonalnie zapisuje je także w Menedżerze poświadczeń Windows. Dla zdalnego SQL podaj `SERWER,PORT`; TCP/IP i dostęp przez zaporę konfiguruje administrator.

## Sterownik ODBC

[Pobierz Microsoft ODBC Driver 18 for SQL Server — wybierz Windows x64](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server)

Zainstaluj sterownik na każdym komputerze uruchamiającym aplikację. Wymagana jest wersja **18 x64**; sam Driver 17 nie wystarczy. Nie trzeba tworzyć źródła danych ODBC DSN.

Instalator ODBC 18.7 lub nowszy zawiera wymagany runtime Visual C++. Przy starszym sterowniku postępuj zgodnie z wymaganiami podanymi na stronie Microsoft.


### Dzwonek manipulatora (1.4.18)

Przycisk 🔔 na dole manipulatora odtwarza dźwięk także wtedy, gdy klawiatura PIN jest ukryta. W Konfiguracji → Dzwonek manipulatora wybierz lokalny plik WAV (PCM), kliknij „Zapisz dźwięk” i sprawdź „Odtwórz testowo”. Ustawienie jest zapamiętywane na komputerze. Dzwonek działa bez połączenia SQL i nie tworzy próby wejścia. Pusta zapisana ścieżka wyłącza dźwięk.

### Recepcja i interkom LAN (1.4.19)

Dzwonek w strefie 1 — Recepcja włącza panel recepcji z kamerą i przyciskami Interkom, Otwórz drzwi oraz Wezwij ochronę. Głos i obraz mogą być przesyłane między dwoma komputerami Windows 11; otwarcie drzwi i powiadomienia ochrony pozostają symulowane. Szczegóły konfiguracji: [docs/recepcja-interkom.md](docs/recepcja-interkom.md).

### Dodatkowe funkcje planowane

Poza bieżącym zakresem programu pozostają: oznaczanie osób niepożądanych (odmowa, alert ochrony i opcjonalny alarm) oraz obsługa kamer 3D. Opis propozycji: [docs/dodatkowe-funkcje.md](docs/dodatkowe-funkcje.md). Żadna z tych funkcji nie jest dostępna w wersji 1.4.20.

Aktualizacja usuwa nieużywane pole audible, dodatkowy status i ustawienie alarmu. Nie zmienia statusów osób.

### Strefy (1.4.20)

Strefa 1 — Recepcja jest dostępna dla jednego manipulatora. Nowe strefy tworzy administrator przyciskiem „Dodaj strefę” w Zarządzaniu, a następnie przypisuje je do osób i manipulatorów. Ustawienia są synchronizowane do pracy offline. Aby zwolnić przypisanie recepcji, wybierz „Nieprzypisany” lub inną strefę dla dotychczasowego manipulatora.

### Dzwonek na recepcji (1.4.21)

Dźwięk gra lokalnie oraz na połączonym stanowisku LAN z wybraną rolą Recepcja. Przy innych rolach gra wyłącznie przy wejściu. Źródłowy plik WAV jest przesyłany automatycznie (do 16 MB); na odbiorcy nie trzeba wybierać osobnego dźwięku.

### Przenośny dzwonek i automatyczne IP (1.4.22)

Plik dzwonka umieść w folderze `sounds` obok aplikacji. W ustawieniu wpisz jego nazwę; aplikacja zapisuje względne `sounds/nazwa.wav`. Nazwę można podać później.

Stanowisko recepcji automatycznie wykrywa IP komputera przy wejściu, gdy pole IP jest puste. Wybierz role stanowisk i ustaw identyczny kod parowania oraz port. Wykrywanie wymaga wspólnej sieci lokalnej i dostępnego UDP; obraz, głos i sterowanie używają TCP (domyślnie oba 47861).
### Build on Ubuntu

On Ubuntu with Python 3.12 and the native ODBC/audio dependencies installed, run:

```bash
bash ./build.sh
```

The resulting `dist/FaceAccessControl-Ubuntu.zip` contains the application, monitor, models and documentation. macOS is not part of the automated build. Windows uses `build.ps1` and produces both `FaceAccessControl-Windows.zip` (onefile) and `FaceAccessControl-Windows-Directory.zip` (onedir, recommended when antivirus flags onefile).

For explicit platform checks use `build-ubuntu.sh` or `build-macos.sh`; each refuses to run on the wrong operating system.

