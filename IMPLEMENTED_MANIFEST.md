# Face Access Control 1.4.55 — manifest pakietu

To jest lista sprawdzonych elementów tej paczki. Pozycje oznaczone jako
opcjonalny backend nie zastępują jeszcze domyślnego transportu Qt; są gotowym
PoC do wyboru po teście urządzeń audio.

| Obszar | Stan w paczce |
|---|---|
| Interkom: zakończenie rozmowy bez otwierania drzwi | zaimplementowane |
| Interkom: automatyczne IP z heartbeat SQL + ręczny adres | zaimplementowane |
| Interkom: szybkie rozpoczęcie rozmowy i brak timeoutu aktywnej rozmowy | zaimplementowane |
| Interkom: Opus, filtr 50/100 Hz, tłumienie echa i audio Qt | zaimplementowane |
| Interkom: aiortc + sounddevice, Opus/DTLS-SRTP, pełny duplex, sygnalizacja przez kanał kontrolny | opcjonalny backend PoC w `accesscontrol/intercom_rtc.py` |
| Interkom: komunikaty połączenia, dzwonek, obraz i wezwanie ochrony | zaimplementowane |
| Tryby urządzenia: wyłączone, recepcja manipulator/stacja, ochrona manipulator/stacja | zaimplementowane w konfiguracji GUI |
| Widok recepcji tylko dla stanowiska recepcji | zaimplementowane |
| Ochrona: historia wejść i alerty bez diagnostyki | zaimplementowane |
| Serwis: logowanie rozpoczęcia, sukcesu, błędu PIN i anulowania | zaimplementowane |
| Serwis: klawiatura PIN, instrukcja przed pierwszym błędem, 4/6/2/8/0/ENTER | zaimplementowane |
| Serwis: diagnostyka bez próby dostępu, naprawa i wyłączenie modułu | zaimplementowane |
| Harmonogram tygodniowy bezterminowy | zaimplementowane |
| Święta: rok, nazwy, normalny dzień/weekend/niestandardowe godziny | zaimplementowane |
| Święta: fallback po 403 i deduplikacja Wigilii | zaimplementowane |
| Harmonogram: zapis potwierdzany ponownym odczytem; brak fałszywego sukcesu | zaimplementowane |
| SQL: komunikat przy pierwszym uruchomieniu, log połączenia, firewall/port/ODBC/TLS | zaimplementowane |
| SQL: bezpieczne ponowienie po błędnych danych i pełny zakres COM ODBC | zaimplementowane |
| Symulacje awarii | sesyjne; nie są zapisywane do konfiguracji |
| Kamera: sprawdzenie obrazu bez mylącego „Nie wykryto” dla działającej kamery | zaimplementowane |
| Rejestracja twarzy: 3 neutralne + 2 uśmiech, jasność ROI twarzy, nie tła | zaimplementowane |
| Antyspoofing: niepewność → dodatkowe „Uśmiechnij się :)”, obrys/kadr/odległość | zaimplementowane |
| Build Windows onefile + onedir z modelami, sounds i dokumentacją | skonfigurowane w `build.ps1` |
| Build Ubuntu + ręczny GitHub Release | skonfigurowane w workflow |
| Build macOS w automatycznym workflow | usunięty zgodnie z zakresem |

## Weryfikacja

Uruchomione lokalnie po zmianach:

```text
113 passed, 1 skipped
```

Test SQL Server wymaga uruchomionej instancji SQL i dlatego jest pomijany bez
`FAC_TEST_SQL_SERVER`. Testy natywnego mikrofonu/głośnika wymagają urządzeń i
PortAudio; ich brak nie blokuje domyślnego backendu Qt.
