## 1.4.61

- Zapisuj hasło SQL w AppData po udanym logowaniu. Checkbox steruje dodatkowym zapisem w Menedżerze poświadczeń.
- Uruchamiaj dwukierunkowy interkom Opus przez WebRTC z eliminacją echa SpeexDSP.
- Zachowaj podgląd oczekującego manipulatora i automatyczne przejście do następnego wywołania.

## 1.4.55

- Audyt i konsolidacja całego backlogu: interkom, role urządzeń, tryb serwisowy, harmonogram, SQL/SD, kamery, rejestracja twarzy, antyspoofing i workflow build/release.
- Zachowano zakończenie rozmowy bez otwierania drzwi, brak timeoutu aktywnej rozmowy, automatyczne IP z heartbeat SQL z ręcznym fallbackiem oraz komunikaty połączenia.
- Tryb serwisowy używa tej samej klawiatury co PIN; przed pierwszym błędem pokazuje instrukcję, a klawisze 2/4/6/8/0 wykonują odpowiednio wyłączenie, nawigację, naprawę i wyjście. Start, błędny PIN i anulowanie są audytowane.
- Harmonogram tygodniowy jest bezterminowy; święta mają osobny wybór roku, nazwy, tryb normalny/weekend/niestandardowy, fallback po HTTP 403 i deduplikację Wigilii. Zapis pokazuje sukces dopiero po odczycie potwierdzającym stan z SQL.
- Połączenia SQL zapisują bezpieczny dziennik diagnostyczny z rozróżnieniem błędu serwera, portu/zapory, sterownika, uwierzytelnienia i TLS. Zakres COM obejmuje pełną operację ODBC, aby bezpiecznie obsłużyć ponowienie po błędnych danych.
- Symulacje awarii są sesyjne i nie są zapisywane przy zamykaniu aplikacji. Budowa Windows tworzy onefile i onedir z modelami, dźwiękami, dokumentacją oraz zależnościami audio.
- Dodano opcjonalny backend `aiortc` + `sounddevice` (Opus/DTLS-SRTP, pełny duplex, sygnalizacja przez istniejący kanał); dotychczasowy Qt audio pozostaje fallbackiem.
- Workflow buduje Windows i Ubuntu oraz publikuje release wyłącznie ręcznie po uruchomieniu workflow; build macOS usunięto z automatu.

## 1.4.52

- INT-07: keep an authenticated intercom connection alive indefinitely while the call is quiet; only pairing has a timeout, and an active call ends explicitly or when the socket closes.

## 1.4.51

- Use a more permissive YuNet threshold during face enrollment, while continuing to assess and save template quality from the original camera frame.
- After model warm-up, run a non-access diagnostic scan on each configured camera and log the result without creating an access attempt.
- Keep boot model handling to loading only and report camera availability as a simple `OK` / `Nie wykryto` check.
- Prevent the availability calendar from changing month when the mouse wheel is used over it.
- Lower the YuNet face-box detection gate for both enrollment and access on soft laptop-camera images; recognition score and anti-spoofing thresholds remain unchanged.
- INT-01: allow reception to end an intercom call without opening the door.
- INT-02: controller heartbeat zapisuje własny adres IPv4 w SQL; recepcja pobiera adres manipulatora przypisanego do strefy 1.
- INT-03: publish the updated intercom state immediately after connection actions.
- INT-04: keep the existing echo guard and reduce avoidable audio start buffering.
- INT-05: show the role-specific connection message on the controller.
- INT-06: restrict the reception workstation to the reception view while it is in reception mode.
- INT-07: remove the bell timeout after an intercom call has been answered; ending the call is explicit.
- SRV-01: retain audit records for successful and failed service-console attempts.
- SRV-02: make service diagnostics check camera transport and image health without running a face access scan.
- SRV-03: add contextual repair actions to service keys 2 and 8.
- UI-01: keep the availability calendar from changing month on mouse-wheel use.

## 1.4.23

- Add default-on half-duplex echo suppression: mute outbound microphone audio during audible incoming playback and its buffer/tail interval.
- Ignore silence and DC offset, clear suppression when a call ends, and use asymmetric release timing to avoid simultaneous-talk lockstep.
- Allow disabling simple suppression in LAN configuration when using headsets.

## 1.4.22

- Discover the paired controller IP automatically on the LAN using authenticated UDP discovery; rediscover after disconnect. Keep manual IP as an optional override.

- Store the doorbell as a portable sounds/filename.wav reference next to the executable, independent of the shortcut working directory.
- Allow saving the filename before supplying the WAV and ship the sounds folder in the Windows ZIP.

## 1.4.21

- Play the same doorbell WAV on the paired receiving station only while its selected operator has the Reception role; keep local playback for every role.
- Send one-shot events per button press with role-session validation, deduplication and no replay after role switches or reconnection.
- Transfer the source WAV automatically (up to 16 MB), without configuring another sound on the receiving computer.

## 1.4.20

- Reserve zone 1 (Recepcja) for a single explicitly assigned controller; remove implicit zone assignment and allow clearing assignments.
- Add administrator-created custom zones, dynamic assignment forms and security filters, with offline zone membership enforcement.

- Remove the Non grata status, per-person audible flag, alarm configuration, generated security alerts and sound playback on access decisions.
- Remove the unused SQL status extension and sound column without changing user statuses.
- Keep the doorbell, reception panel and LAN intercom. Document unwanted-person marking and 3D cameras as future optional features only.

## 1.4.19

- Add an office-only reception panel triggered by the doorbell, with live preview, intercom, simulated door release and security call.
- Add paired TCP LAN transport for two Windows stations, bidirectional microphone audio and camera preview; stop audio on timeout, role loss and disconnect.
- Enforce reception permissions and office assignment on the controller; audit manual door release and security calls with simulated notifications.
- Document LAN configuration and keep normal access-result payloads compatible with existing consumers.

## 1.4.18

- Add an always-visible doorbell button below the controller keypad and a separate local WAV selection, save and playback test.
- Ring without starting an access attempt or requiring SQL connectivity.

## 1.4.17

- Replace the audible checkbox with Non grata status: deny access, notify security (demo simulation) and play the configured WAV alarm.
- Apply to recognized faces and valid PINs, including offline attempts. Keep ambiguous faces subject to PIN identification.
- Derive the hidden audible flag from status; automatically extend the SQL status constraint.

## 1.4.16

- Add an optional audible checkbox per person and a local WAV file setting with test playback.
- Play once after granted face or PIN access, including offline access; never on refusal, pending PIN or service scans.
- Migrate the audible flag automatically with existing users disabled by default.

## 1.4.15

- Highlight enrollment validation, weak/duplicate PIN, capture and save errors in larger, bold red text.
- Use the same prominent styling for warning dialogs and face similarity confirmation. Reset inline styling when normal guidance resumes.

## 1.4.14

- Add a demo service view with two camera previews, diagnostic-only logs and a test scan that does not create access attempts.
- Add a demo security view with access outcomes, historical zones and security alert acknowledgements.
- Provision the demo roles and extend the SQL schema at connection time.

## 1.4.13

- Keep up to three distinct neutral templates and two smile templates from early and later moments of the same enrollment.

## 1.4.12

- Guide face enrollment through a neutral scan and a smile prompt, keeping the sharpest usable neutral sample and up to two distinct smile samples.
- Save or replace the entire enrollment in one transaction. Check all samples for duplicates, and rank distinct accounts during recognition.

## 1.4.11

- Prevent the live diagnostics console from replaying records already displayed in the SD-to-SQL synchronization block or logged directly. Keep all records in SQL history.

## 1.4.10

- Decouple the calibration preview from face sampling, expose camera capture modes and show negotiated and measured FPS.
- Add mirror and 180-degree preview orientation in the standalone calibrator.
- Import the SFace calibration proposal into a selected decision threshold with scale conversion and validation.

## 1.4.9

- Keep the event history filter open while selecting multiple types and cap its size with a scrollable list.

## 1.4.8

- Remove manually configured permission conflicts. Each operator has one role and role permission prerequisites still apply.

## 1.4.7

- List confirmed SD-to-SQL records in a delimited block after the synchronization summary.

## 1.4.6

- Report SD-to-SQL synchronization after a simulated SQL outage, including an empty queue.
- Simulate failure of both configured cameras without restarting the application to exercise PIN-only entry.
- Allow deleting custom roles without operator assignments and audit each deletion.
- Enlarge event history filter checkboxes and their clickable rows.
- Refresh the enrollment preview at up to 50 FPS and resize the frame before rendering.

## 1.4.5

- Validate names, PIN strength and PIN availability before enrollment capture. Keep the form and scan open on save errors or declined duplicate-face exceptions.
- Use high-contrast checkbox indicators throughout the desktop application and monitor.

## 1.4.4

- Block duplicate accounts when both name fields and the face template match, including on rename or face replacement.

## 1.4.3

- Check enrollment and replacement templates against other accounts and require explicit confirmation for matches at the configured grant threshold.
- Resolve ambiguous face matches by PIN within the matched accounts. Log candidate IDs and the outcome in the attempt history.

## 1.4.2

- Match controller UUIDs consistently when enforcing offline zones. Restore the assignment from the encrypted SD snapshot after restart; deny access when the local assignment is missing or invalid instead of falling back to zone 1.
- Select the current controller consistently in the zone management dialog and log its restored offline zone.

# 1.4.1

- Show SD-to-SQL synchronization start, progress, confirmed access-history counts and completion/failure after database reconnection. Keep unacknowledged records queued for retry.

- Isolate SQL initialization in a spawned worker so a native failure during schema maintenance cannot terminate the GUI. Preserve existing database authorization and transactional migrations, report worker exit codes, and log initialization stages plus native crashes.
- Include intermediate FPS candidates such as 50 only within each resolution/media format range; label candidates explicitly and retain negotiated and measured FPS verification.

# 1.4.0

- Read driver-advertised resolution/FPS/media format combinations via DirectShow, with explicit supported/unsupported/unknown autofocus states.
- Add per-camera mode and autofocus preferences in Configuration; restore preferences at startup and show actual driver parameters and measured FPS.
- Apply changes on the camera capture thread, keep the other camera running, roll back modes that produce no frames, and prevent configuration failures from enabling PIN-only access.

# 1.3.1

- Ask for confirmation before restoring default operating settings. Explain the affected parameters and preserved data; Cancel is the default and Escape action.

# 1.3.0

- Add temporal full-frame rectangular-border evidence around the face. A border alone never rejects a live PAD result; combined with uncertain/spoof evidence it rejects without PIN fallback.
- Wait for improved face sharpness and request repositioning for excessively close or clipped faces. Persist inspection details online and offline.

# 1.2.1

- Controller zone audit shows the controller name, previous and new zone, and the operator name/login in live diagnostics and history.

# 1.2.0

- Add three access zones, multi-zone user checkboxes and per-controller assignment.
- Simulate a security alert for a recognized face attempting access outside its assigned zones, including offline journaling.
- Enforce zone membership for face and PIN entry online and from the encrypted offline snapshot.
- Add independent role permissions for user-zone and controller-zone management; migrate existing users/controllers to zone 1.

# 1.1.2

- Keep boot diagnostics limited to events since application startup; do not replay older SQL events after boot or reconnect.
- Add a separate, paginated SQL event history with local date range and multiple selectable event types.

# 1.1.1

- Show a red system-unavailable message on the wall controller when SQL is offline and local storage fails. Keep technical details in diagnostics without a modal dialog.

## 1.1.0
- Add an encrypted virtual SD card with users/ and access_log/ folders. Cache user status, PIN verifiers and face vectors; keep the encryption key in the OS credential vault.
- Continue access decisions offline using the last synchronized snapshot and journal entries before reporting access granted. Synchronize UUID/version records transactionally without duplicates when SQL returns; administration stays online-only.
- At 90% capacity remove only SQL-acknowledged logs. Alert if storage reaches 90% while SQL remains offline; block entry if neither SQL nor SD can record it.
- Add persisted simulation switches for SQL failure, SD failure, SD full and controller offline >24 h.
- Start on diagnostics, perform real power/camera/SQL/card/model checks, warm up inference and switch to the controller after checks finish and at least ten seconds elapsed.
- Add independent FaceAccessMonitor.exe for the database host: check all registered controller heartbeats, alert after >24 h, deduplicate alerts and report recovery. Notifications remain simulated.

## 1.0.13
- During entry scans only, black/uniform grey frames first log a simulated switch to night mode. After five continuous seconds, log suspected shutter obstruction and a simulated service notification.
- Reset the timer when usable imagery returns; each entry starts its own timer, regardless of earlier camera state. Short scan timeouts allow the five-second check. A usable second camera can still complete recognition normally.
- Enrollment retains its existing immediate camera guidance; idle monitoring does not run the night-mode simulation. Controller refusal text and anti-spoof/PIN rules remain unchanged.

## 1.0.12
- Monitor Windows AC power once per second: laptop battery operation simulates emergency power, with client and service notifications in diagnostics.
- Log restored primary power on reconnect. Notify once per transition; startup on battery also produces an event. Unknown readings do not fabricate outages.
- Queue power events while disconnected from SQL and retry failed writes after 30 seconds; controller messages remain unchanged.

## 1.0.11

- Count combined controller button/Space start requests, including during an active scan or pending PIN. Five requests within ten seconds record one diagnostic incident and one simulated security notification.
- Rearm after thirty seconds without requests. Repeated input does not start concurrent scans or change the controller message. Held-key auto-repeat is excluded.

## 1.0.10

- Reject repeated PIN motifs (1212, 123123, 121212, including partial repetitions) and sequential digits crossing zero, in both creation and PIN changes. Existing stored PINs are unchanged and must be replaced through operator management.
- Build the calibration companion separately with build_calibration.ps1 and its own workflow/artifact (FaceCalibration-EXE), containing only FaceCalibration.exe.
- Remove the companion executable and its build from the main application package. The standalone calibrator reuses the main application's models and saved SQL configuration.

## 1.0.9

- Apply the agreed piecewise decision scale: raw SFace 0/51/100 maps to 0/80/100 points. Existing configured decision thresholds use this scale without rounding.
- Keep the calibration companion on raw SFace scores to avoid recalibrating already transformed values. Stored face vectors remain compatible.
- Preserve controller messages and diagnostic output; no new score details are displayed there.
- This single-person calibration is a decision scale, not an estimate of recognition probability. Default displayed thresholds 50/60/80 correspond to raw scores 31.875/38.25/51.

## 1.0.8

- Show a uniform Polish refusal message on the controller; retain detailed reasons in diagnostics.
- Ship the standalone FaceCalibration companion in the same Windows package.

## Companion FaceCalibration 1.0.0

- Add a separate read-only Polish calibration GUI using the existing SQL configuration, credential vault and local models.
- Compare a 30-second camera session to one explicitly selected stored SFace template; export accepted vectors, per-frame scores, PAD diagnostics and rejection reasons to JSON.
- Propose minimum accepted score minus a configurable margin (default 2 points), only with at least 20 accepted samples. No database or threshold changes. Single-person results do not measure false acceptance.
- Include FaceCalibration.exe in the Windows package and smoke-test both executables.

# Changelog

## 1.0.7

- Resolve all models from models beside the executable (or source launcher), ignore and remove saved absolute model paths, and show read-only locations.
- Require MiniFASNetV2 and V1SE to agree across five fresh samples spanning at least 0.6 seconds. Any uncertain or spoof frame ends the attempt without PIN. Log both model scores.
- Require explicit verified PAD evidence before submitting a face-associated PIN; keep the two-camera failure PIN path separate.
- RGB anti-spoofing remains experimental; validate photographs and screens on the target cameras.

## 1.0.6

- Add offline MiniFASNetV2 anti-spoofing with a checksum-pinned ONNX model, separate audit results and a configurable default 0.80 score threshold (not probability).
- Require three fresh consecutive accepted samples from the same camera/candidate. Suspected spoofing denies access; uncertainty and model errors never enable face/PIN access. The existing dual-camera-failure PIN path remains separate.
- Add a circular status/start button, green/blue/red messages, two decorative camera lenses and a conditional PIN keypad; support controller-scoped Space and keyboard PIN handling.
- Separate operator and role lists, show permissions when assigning a role and default new operators to Viewer.
- Update the user manual. Real camera/photo/replay validation remains a deployment acceptance check.

- Add a configuration button to restore and save all default business settings using the existing permission checks and audit trail.
- Keep SQL connection, camera selection and model paths unchanged.

## 1.0.5

- Show the camera power hint for black or predominantly uniform grey frames.
- Keep the plain no-face message for white backgrounds and other scenes without a face.

## 1.0.4

- Restore PIN keyboard focus after asynchronous refresh; number row/numpad, Enter and Backspace work without refocusing.
- Separate camera failures, nearly black images, missing faces and multiple-face results.
- Confirm black-image warnings after two seconds; obscured cameras never enable PIN-only fallback.
- Correct enrollment preview orientation without changing recognition frames or stored templates.
- Automatically restart saved camera selections after SQL connection, checking current device identities first.

## 1.0.3

- Render live enrollment preview independently at a target of 30 FPS; face analysis stays at up to four passes per second.
- Request 30 FPS from the camera and remove the extra 35 ms capture delay.
- Discard stale preview frames and old detection overlays; stop both timers when enrollment closes.

## 1.0.2

- Automatically connect to the saved SQL endpoint at startup using Windows authentication or a stored SQL password.

- Live face enrollment preview with detected-face rectangles and explicit capture.
- New people require a captured face and PIN; all three records commit atomically.
- Enrollment diagnostics distinguish missing/stale frames, zero faces and multiple faces,
  and include camera identity, image dimensions, frame age, brightness and image detail.
- Existing people can re-enroll through the same preview; cancelling does not write data.

## 1.0.1

- Polish interface, setting descriptions, validation messages and diagnostic labels.
- Separate Configuration (3) and Diagnostics (4) tabs with independent permissions.
- Mouse wheel scrolls past numeric and selection fields without changing their values.
- Explicit single-camera test mode; a single camera failure does not enable PIN-only access.

## 1.0.0

- Initial three-tab PySide6 application and Microsoft SQL Server schema.
- Concurrent camera capture, YuNet/SFace recognition, entry rules and unique-PIN fallback.
- People, face templates, operator/custom roles, audit history and simulated notifications.
- SQL initialization, editable thresholds, diagnostic terminal and Windows build workflow.
