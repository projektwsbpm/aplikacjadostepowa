# Recepcja i interkom LAN — 1.4.19

## Co działa

- Dzwonek manipulatora działa we wszystkich strefach i ma własny plik WAV.
- Tylko manipulator jawnie przypisany do strefy **1 — Recepcja** wywołuje recepcję. Brak przypisania nie uruchamia recepcji.
- Panel jest dostępny dla roli Recepcja (Reception) i Administrator. Uprawnienie reception.control dodaje się automatycznie przy połączeniu SQL.
- Po dzwonku przez 120 sekund dostępny jest podgląd pierwszej działającej kamery. Bez wywołania nie ma transmisji obrazu.
- **Interkom** uruchamia prawdziwe dwukierunkowe audio przez LAN; ponowne kliknięcie kończy rozmowę. Program używa domyślnego mikrofonu i wyjścia audio Windows, dostosowując PCM do formatu urządzeń. Nie nagrywa rozmów.
- **Otwórz drzwi** symuluje otwarcie drzwi do Recepcji, zapisuje operatora i identyfikator wywołania oraz kończy wywołanie. Wpis jest widoczny jako alert ochrony. Nie steruje fizycznym przekaźnikiem i nie zmienia wcześniejszych decyzji rozpoznawania twarzy.
- **Wezwij ochronę** zapisuje wezwanie wraz ze strefą i operatorem; pojawia się w panelu ochrony. Powiadomienia zewnętrzne pozostają symulowane.
- Nie można otworzyć drzwi po wygaśnięciu wywołania, zmianie strefy ani podczas trwającej próby wejścia. Komputer przy wejściu ponownie sprawdza uprawnienie recepcji.
- Utrata połączenia zatrzymuje audio, a nieaktualny panel znika. Po ponownym połączeniu rozmowę trzeba uruchomić przyciskiem.

## Konfiguracja dwóch komputerów Windows 11

1. Uruchom tę samą wersję aplikacji na obu komputerach, w tej samej zaufanej sieci lokalnej. Połącz obie aplikacje z tą samą bazą SQL. Pozostaw różne identyfikatory manipulatorów generowane przez aplikację — nie kopiuj całego lokalnego pliku konfiguracji.
2. Jako Administrator przypisz **komputer przy wejściu** do strefy **1 — Recepcja** i uruchom na nim kamery. Komputer recepcji nie wymaga własnej kamery ani przypisania do Recepcji: panel dotyczy strefy zdalnego manipulatora.
3. Na komputerze przy wejściu: Konfiguracja → Recepcja i interkom — dwa komputery LAN → Stanowisko **Komputer przy wejściu**. Pozostaw port **47861**, skopiuj wyświetlony kod parowania i kliknij **Zapisz i uruchom połączenie**.
4. W Zaporze Windows zezwól aplikacji na ruch przychodzący TCP i UDP na wybranym porcie w sieci prywatnej. Możesz ograniczyć regułę do IP komputera recepcji. Nie przekierowuj tego portu z Internetu — ten transport demonstracyjny używa TCP bez TLS.
5. Na komputerze recepcji: wybierz **Komputer recepcji**, pozostaw IP puste (automatyczne wykrywanie), ustaw identyczny port i kod parowania, następnie kliknij **Zapisz i uruchom połączenie**. Adres 127.0.0.1 służy wyłącznie testowi na jednej maszynie.
6. Na komputerze recepcji przełącz operatora na **Recepcja / Reception**. Nadal nie ma logowania hasłem do demonstracyjnego wyboru roli; kod parowania łączy urządzenia.
7. Naciśnij dzwonek przy wejściu. Otwórz zakładkę **Recepcja • Dzwonek** na drugim komputerze. Sprawdź obraz, następnie przycisk **Interkom**, **Wezwij ochronę** i **Otwórz drzwi**.
8. W Windows → Prywatność i zabezpieczenia → Mikrofon zezwól aplikacjom klasycznym na korzystanie z mikrofonu. W ustawieniach Dźwięku wybierz właściwe domyślne urządzenia. Najlepiej testować w słuchawkach: proste tłumienie echa można wtedy wyłączyć.

Adres, port i kod są zapamiętywane lokalnie. Po ponownym uruchomieniu aplikacji administrator uruchamia połączenie przyciskiem w konfiguracji. Przycisk **Rozłącz** zamyka połączenie i mikrofon. Ten wariant obsługuje jedną parę stanowisk, nie centralę wielu wejść.

## Sprawdzenia przed prezentacją

- Dwie fizyczne maszyny: kamera, mikrofon, głośnik, firewall, rozpoczęcie i zakończenie rozmowy.
- Zmiana strefy manipulatora na 2, 3 lub strefę niestandardową: dzwonek nadal odtwarza dźwięk, panel recepcji znika.
- Odłączenie sieci podczas rozmowy: mikrofony zatrzymują się, brak możliwości zdalnego otwarcia.
- Wezwanie ochrony: alert zawiera strefę, operatora i identyfikator wywołania w szczegółach zdarzenia.
- Offline SQL: na stanowiskach potrzebna jest wcześniejsza synchronizacja uprawnień i przypisania strefy. Zdarzenia są buforowane na lokalnej karcie SD.

Automatyczne testy obejmują lokalny transport TCP, format audio, uprawnienia, wygaśnięcie wywołania, zmianę strefy, odmowę otwarcia podczas próby wejścia i zapis wezwania ochrony. Nie zastępują próby z rzeczywistymi urządzeniami audio na dwóch komputerach Windows.

## Jeden manipulator recepcji i własne strefy (1.4.20)

Strefa **1 — Recepcja** może być przypisana do jednego manipulatora. Próba przypisania drugiego jest odrzucana. Aby przenieść funkcję recepcji, najpierw zmień strefę poprzedniego manipulatora albo wybierz „Nieprzypisany”, a dopiero potem przypisz nowy. Nieprzypisany manipulator nie otrzymuje automatycznie strefy 1.

Jeśli w starszej konfiguracji więcej niż jeden manipulator miał jawne przypisanie do strefy 1, panel recepcji jest nieaktywny do czasu usunięcia nadmiarowych przypisań. Aktualizacja nie przenosi samodzielnie manipulatorów do innych stref.

W Zarządzaniu kliknij **Dodaj strefę**, wpisz unikalną nazwę i zapisz. Numer jest nadawany automatycznie. Nowa strefa pojawi się w wyborze strefy manipulatora, uprawnieniach osób, formularzu dodawania osoby i filtrach ochrony. Tworzenie wymaga uprawnienia „Tworzenie stref niestandardowych” i połączenia SQL; Administrator otrzymuje je automatycznie. Istniejące przypisania i nazwy stref są dostępne offline po synchronizacji. Strefy niestandardowe obsługują zwykły dzwonek, bez panelu recepcji.

## Dźwięk po obu stronach (1.4.21)

Dzwonek zawsze odtwarza się na komputerze, na którym naciśnięto przycisk. Dla manipulatora 1 — Recepcja połączonego przez LAN ten sam plik WAV jest również odtwarzany na drugim komputerze, ale wyłącznie wtedy, gdy jest tam wybrana rola **Recepcja / Reception**. Administrator, Ochrona, Serwis i inne role pozostają ciche, nawet jeżeli mają dostęp do panelu.

Dźwięk wybiera się przy wejściu. Odbiorca otrzymuje plik automatycznie; nie trzeba ustawiać go ponownie. Transmisja obsługuje WAV do 16 MB. Odtworzenie po drugiej stronie może rozpocząć się z opóźnieniem wynikającym z przesłania pliku. Każde naciśnięcie uruchamia pojedyncze odtworzenie, bez zapętlenia. Zmiana roli lub utrata połączenia zatrzymuje zdalny dzwonek; wcześniejsze naciśnięcia nie są odtwarzane po ponownym połączeniu ani po powrocie do roli recepcji.

## Folder dzwonka (1.4.22)

Umieść plik WAV w folderze `sounds` obok `FaceAccessControl.exe`. W konfiguracji dzwonka wpisz samą nazwę pliku lub `sounds/nazwa.wav`. Program zapisuje ścieżkę względną, więc przeniesienie całego folderu aplikacji nie wymaga zmiany ustawienia. Nazwę można zapisać przed dostarczeniem pliku. Recepcja nadal otrzymuje dźwięk automatycznie przez LAN.

## Automatyczne wykrywanie IP (1.4.22)

Pole IP pozostaw puste na stanowisku recepcji. Aplikacja wyszukuje manipulator w lokalnej sieci przez UDP na skonfigurowanym porcie (domyślnie 47861), sprawdza odpowiedź przy użyciu wspólnego kodu parowania i łączy się przez TCP. Kod nie jest wysyłany w pakietach wykrywania; odpowiedź jest podpisana HMAC i zawiera identyfikator bieżącego zapytania. Po utracie połączenia IP jest wyszukiwane ponownie.

Oba komputery powinny być w tej samej sieci lokalnej, bez izolacji klientów Wi-Fi. Zapora na komputerze przy wejściu musi zezwalać na TCP i UDP na wybranym porcie w sieci prywatnej. W sieciach rozdzielonych routerem lub VLAN-em automatyczne wykrywanie rozgłoszeniowe może być niedostępne — pozostaje opcjonalne ręczne wskazanie IP.

## Proste tłumienie echa (1.4.23)

Domyślnie włączona opcja „Proste tłumienie echa (rozmowa naprzemienna)” wycisza sygnał wysyłany z mikrofonu, gdy odtwarzany jest głos z drugiego stanowiska. Uwzględnia bufor głośnika oraz krótką przerwę po zakończeniu głosu. Cisza i bardzo cichy szum nie przedłużają wyciszenia. Przy równoczesnym rozpoczęciu mówienia recepcja szybciej odzyskuje możliwość nadawania.

Jest to proste tłumienie przez naprzemienne nadawanie, a nie pełny algorytm usuwający echo podczas jednoczesnej rozmowy. Najlepiej mówić na zmianę. Dla rozmowy w słuchawkach można odznaczyć opcję w konfiguracji LAN i zapisać/uruchomić połączenie ponownie. Ustawienie jest zapamiętywane osobno na każdym komputerze.
