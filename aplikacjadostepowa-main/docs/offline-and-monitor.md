# Wirtualna karta SD, boot i monitor manipulatorów

Od wersji 1.1.0 aplikacja otwiera zakładkę Diagnostyka. Sprawdza zasilanie, SQL, kartę SD, dostępne kamery i modele; wykonuje również próbne przetwarzanie modeli. Po zakończeniu sprawdzeń i upływie co najmniej 10 sekund przechodzi do skanowania. Przy pierwszym uruchomieniu bez konfiguracji należy wskazać bazę i kamery w Konfiguracji. Błędy są widoczne w logu; zakończenie bootu nie oznacza, że każdy test zakończył się sukcesem.

## Karta i praca offline

Wirtualna karta znajduje się w `%LOCALAPPDATA%\FaceAccessControl\virtual_sd\<identyfikator bazy>`. Ma dwa foldery: `users` (zaszyfrowana kopia użytkowników, statusów, weryfikatorów PIN i wektorów twarzy) oraz `access_log` (zaszyfrowane logi). Klucz pozostaje w magazynie poświadczeń konta Windows, poza kartą. Sama kopia folderów nie wystarcza do odczytu danych na innym koncie/komputerze.

Pierwsza synchronizacja wymaga działającego SQL. Po awarii aplikacja korzysta z ostatniej poprawnej kopii; zmiany dokonane w bazie podczas rozłączenia będą znane dopiero po przywróceniu łączności. Zarządzanie użytkownikami, rolami i ustawieniami wymaga SQL. Awaria samej karty nie zatrzymuje dostępu, jeśli SQL działa.

Wejście offline zostaje zatwierdzone dopiero po zapisaniu go na karcie. Po powrocie SQL logi trafiają do bazy z oryginalnym czasem zdarzenia. Identyfikatory i wersje wpisów chronią przed duplikatami przy ponawianiu synchronizacji. Oczekująca na PIN sesja przerwana zamknięciem programu nie jest wznawiana.

Pojemność karty jest wirtualnym limitem, domyślnie 64 MB. Od 90% zajętości usuwane są wyłącznie najstarsze logi już potwierdzone przez SQL. Przy co najmniej 90% i braku SQL pojawia się alert, że system nadal jest offline. Niewysłane wpisy i użytkownicy nie są automatycznie usuwani. Brak miejsca lub awaria karty przy niedostępnym SQL blokuje nowe wejścia, aby nie wpuszczać bez śladu w historii.

## Przełączniki testowe

W zakładce Konfiguracja dostępne są: „Symuluj awarię bazy SQL”, „Symuluj awarię karty SD”, „Symuluj przepełnienie karty SD” i „Symuluj manipulator offline ponad 24 h”. Ustawienia są zapamiętywane, więc boot sprawdza również pozostawione aktywne symulacje. Przełączniki działają na logikę aplikacji; nie wyłączają prawdziwej bazy i nie zapełniają fizycznego dysku.

Aby sprawdzić zapis offline: najpierw połącz SQL i zarejestruj użytkownika, włącz awarię SQL, wykonaj wejście, wyłącz awarię i sprawdź historię. Włączenie przepełnienia SD wraz z awarią SQL pokaże alert o pracy offline i brak możliwości zapisania kolejnego wejścia.

## Niezależny monitor przy bazie

Uruchom `FaceAccessMonitor.exe` na komputerze z dostępem do SQL, najlepiej na serwerze bazy, i pozostaw program włączony. Wpisz połączenie do tej samej bazy, wybierz uwierzytelnianie i kliknij „Zapisz i sprawdź teraz”. Program sprawdza wszystkie zarejestrowane manipulatory co minutę. Manipulator wysyła sygnał obecności co około 10 sekund podczas pracy aplikacji.

Brak sygnału przez ponad 24 godziny powoduje jeden alert do klienta i serwisu; następny wpis powstaje po przywróceniu kontaktu. Przełącznik „Symuluj manipulator offline ponad 24 h” oznacza rekord jako testowy i pozwala otrzymać alert podczas najbliższego sprawdzenia monitora, bez czekania 24 godzin. Nie zmienia daty prawdziwego ostatniego sygnału. Aby stan symulacji dotarł do monitora, manipulator musi mieć połączenie z SQL.

Monitor działa niezależnie od aplikacji manipulatora. Zamknięty monitor nie prowadzi kontroli; po uruchomieniu ocenia aktualny stan zapisany w SQL. Wszystkie powiadomienia w tym projekcie są symulowane — zapisywane w logach i bazie, bez wysyłania e-maili/SMS.

## Diagnostyka i historia (od 1.1.2)

Główna diagnostyka pokazuje boot i zdarzenia od bieżącego uruchomienia. Odświeżenie ani powrót SQL nie dopisują wcześniejszych zdarzeń do tego widoku. Przycisk „Przeglądaj historię logów” otwiera osobne archiwum zdarzeń SQL. Wybierz lokalne daty Od–Do (dla jednego dnia ustaw tę samą datę), zaznacz typy zdarzeń w rozwijanym menu i kliknij „Pokaż / odśwież”. Wyniki mają strony po 500 wpisów. Historia wymaga połączenia z SQL i uprawnienia do diagnostyki; nie czyści ani nie modyfikuje zapisanych danych.

## Strefy dostępu (od 1.2.0)

Strefy testowe: 1 — Wejście główne, 2 — Biura, 3 — Zaplecze techniczne. Przy dodawaniu osoby zaznacz checkboxy jednej, dwóch lub trzech stref. Późniejsze zmiany: zaznacz osobę i kliknij „Strefy użytkownika”. Brak zaznaczeń oznacza brak dostępu do wszystkich stref. Pod panelem operatorów znajduje się przypisanie zarejestrowanego manipulatora do jednej strefy.

Role mają niezależne uprawnienia „Przypisywanie użytkowników do stref” oraz „Zmiana strefy manipulatora”. Pierwsze wymaga też podglądu osób. Administrator ma oba uprawnienia. Operator tworzący osobę bez prawa przypisywania stref tworzy ją bez dostępu — uprawniony operator musi później przypisać strefy.

Aktualizacja przypisuje dotychczasowe osoby i manipulatory do strefy 1. Pierwsze uruchomienie nowej wersji wymaga połączenia z SQL, aby zaktualizować schemat i kopię SD. Przy kolejnych awariach SQL działają ostatnie zsynchronizowane przypisania. Zmiany innych stanowisk trafiają do manipulatora przy odświeżeniu połączenia; podczas braku łączności dopiero po jej odzyskaniu. PIN nie omija kontroli stref. Na manipulatorze pozostaje „Odmowa dostępu”, a przyczyna „Brak dostępu do strefy manipulatora” pojawia się w diagnostyce.

Rozpoznanie twarzy użytkownika bez uprawnienia do strefy powoduje dodatkowy alert do ochrony (symulacja), z identyfikatorem użytkownika, manipulatora i strefy. Alerty offline zapisują się na SD i synchronizują po powrocie SQL.

## Kontrola kadru i obrysu (od 1.3.0)

Podczas skanowania wejścia aplikacja analizuje cały obraz w poszukiwaniu zamkniętego, prostokątnego obrysu otaczającego twarz. Potwierdzenie wymaga co najmniej trzech kolejnych świeżych klatek z tej samej kamery i tej samej osoby, obejmujących co najmniej 0,3 s. Przerwa, zniknięcie obrysu lub zmiana osoby resetuje serię. Sam obrys nie oznacza ataku: przy pozytywnej weryfikacji modeli antyspoofingu pozostaje tylko sygnałem diagnostycznym. Potwierdzony obrys razem z wynikiem „spoof” lub „uncertain” powoduje odmowę z przyczyną podejrzenia prezentacji zdjęcia/ekranu. Nie umożliwia przejścia do PIN-u. Brak obrysu nigdy nie zastępuje antyspoofingu.

Twarz zajmująca co najmniej 80% szerokości lub 90% wysokości obrazu albo dotykająca brzegu kadru wymaga ponownego ustawienia: „Odsuń się od kamery”. Przy bardzo niskiej szczegółowości obszaru twarzy aplikacja czeka w ramach czasu skanowania na poprawę obrazu (np. ustawienie ostrości przez kamerę); przy braku poprawy pokazuje „Obraz nieostry — Spróbuj ponownie”. Są to heurystyki kadru i jakości, nie pomiar odległości, wykrycie autofocusa ani dowód ataku. Nie sterują mechanizmem ostrości kamery. Rejestracja użytkownika pozostaje bez zmian.

Kontrola obrysu i jakości zapisuje zdarzenie diagnostyczne zarówno online, jak i w dzienniku SD przy braku SQL. Manipulator nadal pokazuje ogólne „Odmowa dostępu” przy podejrzeniu ataku; szczegóły pozostają w logu. Prototyp wymaga sprawdzenia na używanych kamerach i rzeczywistych zdjęciach/ekranach; testy syntetyczne sprawdzają logikę, a nie skuteczność biometryczną.
