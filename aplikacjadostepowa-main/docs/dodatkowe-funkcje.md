# Dodatkowe funkcje planowane

Face Access Control — propozycje dalszego rozwoju, 5 grudnia 2026 r.

Poniższe funkcje nie należą do bieżącego zakresu aplikacji i nie są dostępne w wersji 1.4.20. Ich dodanie wymaga osobnego wdrożenia i testów.

## Oznaczanie osób niepożądanych

Proponowane rozszerzenie pozwoli uprawnionemu operatorowi oznaczyć osobę jako niepożądaną i później usunąć to oznaczenie. Rozpoznanie takiej osoby będzie skutkowało odmową dostępu, wpisem w historii oraz powiadomieniem ochrony. Opcjonalnie będzie można włączyć alarm dźwiękowy i wskazać jego plik.

Przy twarzy pasującej do kilku kont dodatkowa weryfikacja powinna rozstrzygać tożsamość przed uruchomieniem reakcji przypisanej do konkretnej osoby. Do ustalenia pozostają uprawnienia do nadawania oznaczeń, zasady ich przeglądu oraz zachowanie funkcji przy pracy offline.

Kryteria przyszłego odbioru: odmowa dla oznaczonej osoby, poprawne powiadomienie ochrony, opcjonalny dźwięk, rejestrowanie zmiany oznaczenia oraz brak alarmu dla osoby błędnie dopasowanej do kilku kont.

## Obsługa kamer 3D

Proponowane rozszerzenie obejmie kamery dostarczające obraz i dane o głębi. Dane te mogą stanowić dodatkowy sygnał podczas wykrywania twarzy i weryfikacji, czy przed kamerą znajduje się rzeczywista osoba, a nie zdjęcie lub ekran. Skuteczność wymaga potwierdzenia na wybranym sprzęcie.

Zakres przyszłych prac: wybór zgodnej kamery i sterowników dla Windows, pobieranie oraz synchronizacja obrazu i głębi, kalibracja, wykorzystanie danych w decyzji dostępowej oraz obsługa braku lub błędnych pomiarów głębi. Należy też ustalić współpracę z obecnymi kamerami 2D i tryb awaryjny.

Kryteria przyszłego odbioru: stabilny odczyt danych 3D, testy na żywej twarzy, zdjęciu i ekranie, pomiar czasu reakcji oraz kontrolowane zachowanie po zasłonięciu lub odłączeniu kamery. Konkretne modele kamer i progi nie są jeszcze wybrane.
