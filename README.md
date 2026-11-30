# Face Access Control — 1.0.0

A Windows classroom application for two-camera biometric entry control, a unique PIN fallback, and a simulated wall controller. Python, PySide6, OpenCV YuNet/SFace and **Microsoft SQL Server**. There is no SQLite database and no Excel export used as storage.

## Run on Windows

1. Install Python 3.12 x64, Microsoft SQL Server 2019 or later (Express is sufficient), and **Microsoft ODBC Driver 18 for SQL Server x64**. Start the SQL Server instance. The SQL login or Windows account needs access to the target database; initial schema creation requires DDL privileges. Creating a database also requires server-level permission.
2. In the repository folder:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python -m pip install -r requirements.txt
   .\.venv\Scripts\python download_models.py
   .\.venv\Scripts\python main.py
   ```

3. Open **Diagnostics / configuration**. Set server/instance (for example `.\SQLEXPRESS`), database and authentication. For a local self-signed SQL certificate, explicitly select **Trust server certificate**. With a properly trusted server certificate leave it unchecked. Select **Create database if missing** only if needed; click **Initialize database**. Repeated initialization preserves existing data. **Connect / test** opens an already initialized database.
4. Click **Detect cameras**, select two different devices and **Start selected cameras**. Both should become `online`. Load the local ONNX models. Camera access must be enabled in Windows privacy settings.
5. Choose the Administrator demonstration account. Add a person with a unique PIN. Select the person, click **Enroll face**, and look at the selected camera while saving. There must be exactly one face in the frame.
6. Open **Controller** and press the scan button. One camera can see the person while the other sees an empty scene. The controller does not display camera footage, a person's name, or their similarity score.

SQL passwords are kept in memory by default. The optional remember checkbox uses Windows Credential Manager. Preferences and rotating diagnostic logs are stored in `%LOCALAPPDATA%\FaceAccessControl`. PINs and face images are never written to those files. A template embedding, not a source image, is saved in SQL Server.

## Three tabs

| Tab | Functions |
| --- | --- |
| Controller | Wall-controller simulation, scan button, neutral result screen, conditional PIN keypad, cancel |
| Management | People, status, face enrollment, PIN change/test, entry history, operators, built-in/custom roles and permission conflicts |
| Diagnostics / configuration | SQL setup and initialization, two-camera discovery and selection, model paths, thresholds/timeouts, event log and simulated notification recipients |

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

`sql/001_schema.sql` is the idempotent SQL Server schema; initialization also seeds roles, permissions, demonstration operators and settings. `docs/database.md` describes keys and relationships. A deleted person is anonymized and loses PIN/face templates; their entry records remain. History includes **all entry attempts and outcomes**, and no exits. The GUI displays the newest 500 records; older records remain in SQL. Default minimum retention is five years. The explicit **Apply history retention** command removes only completed attempts and old standalone events beyond the configured period; it does not run automatically.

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
