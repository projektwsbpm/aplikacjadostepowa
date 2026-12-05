$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install -r requirements.txt pyinstaller==6.12.0
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
python download_models.py
if ($LASTEXITCODE -ne 0) { throw 'Model download or verification failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessControl --collect-data cv2 --add-data 'sql;sql' --add-data 'assets;assets' --hidden-import keyring.backends.Windows --hidden-import pygrabber.dshow_graph main.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessMonitor --add-data 'sql;sql' --add-data 'assets;assets' --hidden-import keyring.backends.Windows monitor.py
if ($LASTEXITCODE -ne 0) { throw 'Monitor build failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessGateway --collect-data cv2 --add-data 'sql;sql' --hidden-import keyring.backends.Windows gateway.py
if ($LASTEXITCODE -ne 0) { throw 'Gateway build failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessManipulator --collect-data cv2 --hidden-import pygrabber.dshow_graph --exclude-module pyodbc --exclude-module accesscontrol.database --exclude-module accesscontrol.resilient manipulator.py
if ($LASTEXITCODE -ne 0) { throw 'Manipulator build failed' }
# Verify the shipped PAD model executes with the pinned OpenCV runtime.
python -c "from accesscontrol.antispoof import AntiSpoofEngine; import numpy as np; e=AntiSpoofEngine('models/MiniFASNetV2.onnx'); print(e.evaluate(np.zeros((160,160,3),dtype=np.uint8),(40,40,60,60),0.8))"
if ($LASTEXITCODE -ne 0) { throw 'Anti-spoof model validation failed' }
# Verify spawning the SQL maintenance helper inside the actual windowed EXE.
$maintenanceSmoke = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist/FaceAccessControl.exe') -ArgumentList '--maintenance-smoke-test' -PassThru
if (-not $maintenanceSmoke.WaitForExit(45000)) { $maintenanceSmoke.Kill(); throw 'SQL helper startup timed out' }
if ($maintenanceSmoke.ExitCode -ne 0) {
    Get-Content (Join-Path $env:LOCALAPPDATA 'FaceAccessControl/crash.log') -ErrorAction SilentlyContinue
    throw 'Packaged SQL helper startup failed'
}
# Verify that the actual frozen application starts and exits cleanly.
$env:QT_QPA_PLATFORM = 'offscreen'
$smokeProcess = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist/FaceAccessControl.exe') -ArgumentList '--smoke-test' -PassThru
if (-not $smokeProcess.WaitForExit(45000)) {
    $smokeProcess.Kill()
    throw 'Packaged application did not finish its startup check'
}
if ($smokeProcess.ExitCode -ne 0) { throw 'Packaged application startup failed' }
$monitorSmoke = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist/FaceAccessMonitor.exe') -ArgumentList '--smoke-test' -PassThru
if (-not $monitorSmoke.WaitForExit(45000)) { $monitorSmoke.Kill(); throw 'Monitor startup timed out' }
if ($monitorSmoke.ExitCode -ne 0) { throw 'Monitor startup failed' }
foreach ($program in @('FaceAccessGateway', 'FaceAccessManipulator')) {
    $process = Start-Process -FilePath (Join-Path $PSScriptRoot "dist/$program.exe") -ArgumentList '--smoke-test' -PassThru
    if (-not $process.WaitForExit(45000)) { $process.Kill(); throw "$program startup timed out" }
    if ($process.ExitCode -ne 0) { throw "$program startup failed" }
}
Remove-Item Env:QT_QPA_PLATFORM
New-Item -ItemType Directory -Force dist/models | Out-Null
Copy-Item models/* dist/models/ -Force
New-Item -ItemType Directory -Force dist/sounds | Out-Null
Copy-Item sounds/* dist/sounds/ -Force
Copy-Item README.md,THIRD_PARTY_NOTICES.md dist/ -Force
New-Item -ItemType Directory -Force dist/docs | Out-Null
Copy-Item docs/manipulator-centralny.md,docs/offline-and-monitor.md,docs/recepcja-interkom.md,docs/dodatkowe-funkcje.md,docs/Face_Access_Control_Funkcje_Planowane.docx,docs/Face_Access_Control_Instrukcja_Uzytkownika.docx dist/docs/ -Force
Compress-Archive -Path dist/FaceAccessControl.exe,dist/FaceAccessMonitor.exe,dist/FaceAccessGateway.exe,dist/FaceAccessManipulator.exe,dist/models,dist/docs,dist/sounds,dist/README.md,dist/THIRD_PARTY_NOTICES.md -DestinationPath dist/FaceAccessControl-Windows.zip -Force
Write-Host 'Built dist/FaceAccessControl-Windows.zip'
