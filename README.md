# Face Access Control — 1.0.4

A Windows classroom application for two-camera biometric entry control, a unique PIN fallback, and a simulated wall controller. Python, PySide6, OpenCV YuNet/SFace and **Microsoft SQL Server**. There is no SQLite database and no Excel export used as storage.

## Download and install prerequisites

For the packaged application, use Windows 11 x64, two cameras available to Windows desktop applications, and a running SQL Server instance. Python, Git, Visual Studio and SSMS are **not required to run the EXE**. Internet access is needed to download the package/installers; the application and bundled models can then run offline against a local SQL Server.

| Component | Official download | Required? |
| --- | --- | --- |
| SQL Server 2022 Express | [Microsoft installer download page](https://www.microsoft.com/en-us/download/details.aspx?id=108838) | Yes, unless an existing SQL Server instance is available. The integration checks use SQL Server 2022. |
| Microsoft ODBC Driver 18 for SQL Server | [Microsoft download page — choose Windows x64](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server) | Yes, on every computer running the application. Driver 17 alone is insufficient. |
| Microsoft Visual C++ v14 Redistributable x64 | [Microsoft x64 installer](https://aka.ms/vc14/vc_redist.x64.exe) · [official instructions](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) | Install if requested by an older ODBC installer or a missing-runtime error. ODBC 18.7 and later include the runtime. |
| SQL Server Management Studio | [Microsoft SSMS download and installation](https://learn.microsoft.com/en-us/ssms/install/install) | Optional, for inspecting the database or troubleshooting permissions. It does not replace the SQL Server engine. |
| Python 3.12 x64 | [Official Windows downloads](https://www.python.org/downloads/windows/) | Only for running source code or building the EXE. |

Download links verified on 30 November 2026. The current SQL Server 2022 Express Download Center page uses ID **108838**; older links using ID 104781 may no longer work.

## Set up SQL Server Express on the laptop

1. Run the SQL Server 2022 Express installer with installation privileges. Install the **Database Engine** (Express), not only management tools or LocalDB. A basic installation is sufficient; for a custom installation select **Database Engine Services**.
2. Record the instance name shown by setup. This guide uses the named instance `SQLEXPRESS`, reached locally as `.\SQLEXPRESS`. If setup uses another name, enter that name in the application. An unnamed default instance can be reached as `localhost`.
3. Use **Windows authentication** for the simplest local setup. Ensure the Windows account that will initialize the application database is a SQL Server administrator; in custom setup use **Add Current User** on the database engine configuration page. Windows administrator status alone does not automatically grant SQL Server permissions.
4. Open Windows **Services** and check that **SQL Server (SQLEXPRESS)** is running. Use automatic startup for normal laptop use. Use the actual instance name if different.
5. Install **ODBC Driver 18 x64**. No ODBC DSN needs to be created: the application builds the connection directly.

For the same-laptop setup, you do not need to open an inbound firewall port just to follow these instructions. For a SQL Server on another computer, its administrator must configure TCP/IP, the actual listening port and firewall access; use `SERVER,PORT` in the application. Do not assume every named instance listens on port 1433.

SQL authentication is optional. It requires mixed authentication mode on the SQL Server and a separately configured SQL login. In the application clear **Uwierzytelnianie Windows** and enter that login and password. The demonstration operator selector is independent of this SQL connection identity.

## First launch of the Windows package

1. Open [GitHub Actions](https://github.com/projektwsbpm/aplikacjadostepowa/actions) and choose a **successful** run of **Validate and build Windows**. Download **FaceAccessControl-Windows** from **Artifacts** (GitHub sign-in may be needed). Artifacts are retained for 14 days; if none is available, the repository owner can run the workflow again with **Run workflow**.
2. Extract the downloaded artifact ZIP. Then extract the application ZIP inside it to a permanent folder, for example `C:\Apps\FaceAccessControl`. Do not start the application from inside the ZIP.
3. Keep `FaceAccessControl.exe` and the `models` folder together. The folder must contain `face_detection_yunet_2023mar.onnx`, `face_recognition_sface_2021dec.onnx` and the model license notices. The packaged version already includes the models; no Python/model-download command is needed.
4. Start `FaceAccessControl.exe` and open **3 · Konfiguracja**.
5. Set **Serwer / instancja** to your actual instance (for example `.\SQLEXPRESS`) and **Baza danych** to `FaceAccessControl`. A custom database name is allowed: start with a letter and use letters, digits or underscores (up to 128 characters).
6. Select **Uwierzytelnianie Windows**. For a local SQL instance using a self-signed certificate, explicitly select **Ufaj certyfikatowi serwera (lokalne środowisko szkolne)**. Leave it clear when the server certificate is properly trusted. This option keeps encryption enabled but bypasses certificate verification for that connection.
7. For a new database select **Create database if missing** and click **Inicjalizuj bazę**. The SQL identity must be allowed to create a database and its tables. The application creates the schema, default settings, roles and demonstration accounts; no manual execution of the SQL script is needed.
8. Confirm **Connected: FaceAccessControl** appears at the top. On later launches the application connects automatically to the saved database using Windows authentication or a saved SQL password; **Połącz / sprawdź** remains available for manual retries. Repeated initialization preserves existing data; when returning to an already initialized database, connect first and select Administrator before initializing again.
9. Configure cameras, load models and enroll a person as described below.

The Polish user manual with editable screenshot placeholders is available as [Instrukcja uzytkownika DOCX](docs/Face_Access_Control_Instrukcja_Uzytkownika.docx).

## Cameras and the first person

1. Connect both cameras. In Windows **Settings → Privacy & security → Camera**, allow camera access and access for desktop applications. Close other applications that may hold the cameras, such as Teams, a browser camera preview or the Camera app.
2. Select the **Administrator** demonstration operator. In the third tab click **Wykryj kamery**, choose two different entries for **Kamera A** and **Kamera B**, then **Uruchom wybrane kamery**. Both should report `online`.
3. Check the two local ONNX paths and click **Wczytaj / sprawdź modele**. If the application folder was moved, use **Przeglądaj** to point to the models in the new folder.
4. In **2 · Zarządzanie**, click **Dodaj osobę**. Enter first name, last name and a unique PIN of 4–8 digits. The same form shows a live camera preview. Keep exactly one face inside the frame and click **Dodaj twarz** once detection succeeds. **Zapisz osobę** stays disabled until a face has been captured. The person, PIN and face template are committed together; cancellation or SQL failure creates no partial person.
5. To replace the face of an existing person, select them and click **Zarejestruj twarz**. Use the same live preview and explicit capture, then **Zapisz twarz**. Enrollment uses a current camera frame; no photograph is saved. Recognition by both cameras uses the saved template.
6. Open **1 · Kontroler** and press **Rozpocznij skanowanie**. The controller does not display live footage, a name or the match index. It shows the decision and enables the PIN keypad only for the permitted scenarios.

On each restart the application automatically connects to the saved database (SQL passwords must be remembered in Windows Credential Manager); then detect/select/start the cameras and load the models. Saved people and face templates remain in SQL; the model engine also loads automatically when first needed. Both cameras must have worked in the current session before their joint failure enables PIN-only access.

## Common startup problems

| Symptom | What to check |
| --- | --- |
| ODBC driver missing / data source not found | Install Microsoft ODBC Driver **18 x64**. Driver 17 or an x86-only installation is not sufficient for this package. |
| Server not found / timeout | Check the SQL service, actual instance name and server address. For remote SQL check TCP/IP, port and firewall with the administrator. |
| Login failed / CREATE DATABASE denied | Use the intended Windows/SQL identity. Have a SQL administrator grant the setup permissions or prepare the database. |
| Certificate chain is not trusted | For the local classroom instance use the explicit Trust server certificate option; otherwise install/use a properly trusted SQL certificate. |
| Invalid object name / tables missing | Initialize the selected database using an authorized SQL identity. Verify that the configured database name is the intended one. |
| Cameras are absent or unverified | Check USB connections and Windows camera permission, close competing camera applications, then detect and select two devices again. Unverified startup failures do not enable PIN-only access. |
| Model missing / cannot load model | Extract the full package, retain the models folder, and correct both ONNX paths using Browse. |
| No enrolled faces | Add a person and enroll their face. A changed recognition model requires enrollment for that model. |
| Missing DLL / Visual C++ runtime error | Install or repair the official Visual C++ v14 Redistributable x64 linked above. |
| SQL unavailable during use | Access is blocked, including PIN-only access. Restore SQL connectivity, then retry. |

## Run from source instead

Only use this route when developing or when you do not use the packaged EXE. Install Python 3.12 x64 in addition to SQL Server and ODBC, open PowerShell in the repository folder, and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python download_models.py
.\.venv\Scripts\python main.py
```

Then follow the same database, camera and enrollment steps above.

SQL passwords are kept in memory by default. The optional remember checkbox uses Windows Credential Manager. Preferences and rotating diagnostic logs are stored in `%LOCALAPPDATA%\FaceAccessControl`. PINs and face images are never written to those files. A template embedding, not a source image, is saved in SQL Server.

## Four tabs

| Tab | Functions |
| --- | --- |
| Kontroler | Wall-controller simulation, scan button, neutral result screen, conditional PIN keypad, cancel |
| Zarządzanie | People, status, face enrollment, PIN change/test, entry history, operators, built-in/custom roles and permission conflicts |
| Konfiguracja | SQL setup and initialization, camera discovery and selection, model paths, thresholds/timeouts |
| Diagnostyka | Dedicated scrollable event log, decisions, failures and simulated notification recipients |

The account selector at the top changes the operator and available actions. Initial accounts: Administrator, Reception, Service, Viewer. Create a custom role, then assign it to a new or existing operator; the operator is immediately available in the selector. Each operator has one role. SQL write methods recheck the operator's permissions. Built-in roles are read-only; configurable permission conflicts apply to custom roles. The built-in Administrator is the intentional all-permissions role.

The selector is an explicit **classroom account simulation**, not production operator authentication. Physical door actuation, actual notification delivery, and biometric liveness detection are not implemented. Notifications are stored with `status=simulated`; the application does not claim to have sent email/SMS.

## Access decisions

| Provisional match index | Outcome |
| --- | --- |
| 80 or higher | Grant, if person is active |
| 60 to below 80 | Require that person's PIN |
| 50 to below 60 | Request camera check and PIN; a successful PIN also notifies the administrator (simulated) |
| Below 50 / unknown person | Deny; no PIN keypad |
| Two cameras report different people, ambiguous match, or multiple faces | Retry; no grant |
| Both previously working cameras stop delivering frames | PIN-only mode; the unique PIN identifies the person |

The index is `max(0, min(100, cosine_similarity * 100))`. It is **not a calibrated probability**. Thresholds are configurable and are deliberately left at the agreed 80/60/50 values for the first real-camera trial. Different identities within 0.03 cosine are treated as ambiguous. Recognition models are pinned and SHA-256-verified by the download helper; templates are tied to the SFace model checksum.

Both camera workers remain active between scans. A failure is detected from missing frames (default 3 seconds); frames older than 0.75 seconds are never used for recognition. A loss notifies service and the other camera continues. Initial permission/driver failures are `unverified`, not confirmed hardware outages: **both cameras must have worked during the current application session before dual-camera failure can enable PIN-only access**. Restarting the application with both cameras already missing therefore requires restoring the cameras first. Detection enumerates Windows DirectShow devices; after changing USB ports or device order, detect and select cameras again.

Low-detail image detection suggests checking focus, lighting and lens cleanliness. It is a heuristic, not proof of a dirty camera. Such notifications are rate limited to one per camera per minute. Failed cameras retry opening automatically. A driver that blocks a native call cannot freeze the GUI; its capture worker is a daemon and stale frames are rejected.

PINs contain 4–8 digits; repeated digits and ascending/descending sequences (such as `0000`, `1234`, `9876`) are rejected. PINs are unique across people, verified with Argon2id, and never logged. Creating/changing a rejected PIN is not counted as an entry failure. In PIN-only mode, every third failed attempt within the default 300-second window records a security notification; a successful PIN-only entry resets the sequence. Each failed PIN completes one attempt; press the scan button for another. A pending PIN expires after 60 seconds. If either camera recovers during PIN-only entry, retry face scanning.

Every scan begins with a durable SQL entry attempt. Camera observations, the final decision, audit events and notifications are transactional. A grant appears only after commit. SQL failure blocks entry, including PIN-only entry. On restart, an interrupted attempt can remain pending in history until the stale-attempt cleanup runs; it never grants access.

## Database

`sql/001_schema.sql` is the idempotent SQL Server schema; initialization also seeds roles, permissions, demonstration operators and settings. `docs/database.md` describes keys and relationships. A deleted person is anonymized and loses PIN/face templates; their entry records remain. History includes **all entry attempts and outcomes**, and no exits. The GUI displays the newest 500 records; older records remain in SQL. Default minimum retention is five years. The explicit **Usuń historię starszą niż okres retencji** command removes only completed attempts and old standalone events beyond the configured period; it does not run automatically.

Threshold and timeout changes create a settings revision. Each entry attempt records the revision used for its decision. Camera indices, model paths and SQL endpoint are machine preferences; business settings, users and history are in SQL Server.

## Windows executable

```powershell
.\.venv\Scripts\Activate.ps1
.\build.ps1
```

Output: `dist/FaceAccessControl-Windows.zip`, containing a stable-name **FaceAccessControl.exe**, the external `models` directory and notices. Extract the whole ZIP into one folder. Python is not required on the destination computer; SQL Server access and ODBC Driver 18 remain prerequisites. Model downloads happen at preparation/build time, not while running the application. The executable is unsigned.

GitHub Actions runs the focused checks against a disposable real SQL Server and then builds the Windows package. Download **FaceAccessControl-Windows** from a successful workflow run's Artifacts section; extract the artifact ZIP and then the application ZIP inside it. No release is published automatically.

## Verification

```powershell
python -m pip install pytest
python -m pytest -q
```

The small regression suite checks decision boundaries, camera conflicts, PIN rules, dual-camera fallback, SQL failure/timeout and GUI permission visibility. The real database scenario is skipped locally unless `FAC_TEST_SQL_SERVER`, `FAC_TEST_SQL_PASSWORD` and optionally `FAC_TEST_SQL_USER` are supplied. It creates and deletes its own uniquely named test database; never point it at a restricted production server.

For the laptop trial: enroll one person, try both cameras independently, test a wrong/correct PIN, unplug one camera then both, and stop SQL Server. Check the recorded outcomes and simulated recipients. This trial is still needed: offscreen tests do not validate your USB hardware, camera permissions, lighting or actual recognition accuracy.

## Interface changes in 1.0.1

The application interface is Polish. Tabs: **1 · Kontroler**, **2 · Zarządzanie**,
**3 · Konfiguracja**, **4 · Diagnostyka**. Configuration requires `settings.manage`;
diagnostics requires `diagnostics.view`. Mouse-wheel input does not change numeric
fields or closed selection controls, even when focused; use typing, arrow keys or
buttons to edit values.

For tests with one camera, select **Tryb awaryjny do testów — jedna kamera (A)** in
**Konfiguracja**, choose Camera A, then click **Uruchom wybrane kamery**. The mode is
saved locally and shown in a yellow banner while running. Camera B is ignored in
this mode. Uncheck and restart the selected cameras to return to the normal two-camera
mode. The same face thresholds and PIN checks apply. Failure of the only test camera
does **not** activate PIN-only fallback; that scenario still requires two previously
verified cameras to fail. Checkbox changes take effect only when cameras are restarted.

## Enrollment diagnostics (1.0.2)

The registration form continuously reports zero, one or multiple detected faces and shows
rectangles around detections. Only a fresh frame containing exactly one face can be captured.
A captured template enables saving; changing the selected camera discards that capture.
Inspect **4 · Diagnostyka** for the camera name, camera state, resolution, frame age,
face count, brightness (0–255), image-detail indicator, and explicit rejection reason.
Unchanged failures are logged at most every five seconds; changes are logged immediately.
Brightness and image detail are diagnostic hints, not an automatic block on enrollment.
Images, embeddings and PINs are not written to logs. The live preview is only in enrollment;
the wall controller remains a neutral message display.

Existing incomplete records from older versions are not deleted automatically. Select one
and use **Zarejestruj twarz** to complete its enrollment.

### Preview performance (1.0.3)

Enrollment preview uses an independent 33 ms timer (approximately 30 FPS), while face
analysis runs at most four times per second on a worker thread. A slow detector no
longer holds back the live image. The capture driver is asked for 30 FPS; actual
camera FPS still depends on hardware and lighting. Existing access rules and face
capture validation are unchanged.

## Camera health and physical PIN keyboard (1.0.4)

The PIN field regains focus after asynchronous processing/refresh. Use the number row
or numpad (Num Lock on), Enter to submit, and Backspace to erase. Onscreen keypad clicks
keep keyboard focus in the PIN field. Input is disabled only while an operation runs.

Missing/stale frames, no face and multiple faces have separate messages. Nearly black
frames are withheld from recognition immediately; a sustained two-second condition is
reported as possibly disabled/covered/too dark. This is an image-quality heuristic,
not proof that the hardware is switched off. Normal frames restore recognition automatically.
Obscuring a camera does not trigger PIN-only access, including in single-camera test mode.

After connecting to SQL, saved camera selections start automatically if the selected
operator has configuration permission. Current device identifiers are checked before
starting; missing devices are reported and never silently replaced. The saved single-camera
test selection is restored too. Initial configuration still requires selecting and starting
the camera(s) once. Enrollment preview is horizontally corrected only for display;
recognition and saved face templates use the original camera frames.
