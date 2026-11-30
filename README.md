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

Logowanie SQL wymaga trybu mieszanego i skonfigurowanego loginu na serwerze. Aby połączenie było automatyczne, zapamiętaj hasło w aplikacji. Dla zdalnego SQL podaj `SERWER,PORT`; TCP/IP i dostęp przez zaporę konfiguruje administrator.

## Sterownik ODBC

[Pobierz Microsoft ODBC Driver 18 for SQL Server — wybierz Windows x64](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server)

Zainstaluj sterownik na każdym komputerze uruchamiającym aplikację. Wymagana jest wersja **18 x64**; sam Driver 17 nie wystarczy. Nie trzeba tworzyć źródła danych ODBC DSN.

Instalator ODBC 18.7 lub nowszy zawiera wymagany runtime Visual C++. Przy starszym sterowniku postępuj zgodnie z wymaganiami podanymi na stronie Microsoft.
