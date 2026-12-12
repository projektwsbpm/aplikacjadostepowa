$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
# Recreate generated output so removed modules and documents cannot survive a rebuild.
if (Test-Path dist) { Remove-Item dist -Recurse -Force }
python -m pip install -r requirements.txt pyinstaller==6.12.0
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
$vcpkgRoot = $env:VCPKG_INSTALLATION_ROOT
if (-not $vcpkgRoot) { $vcpkgRoot = $env:VCPKG_ROOT }
if (-not $vcpkgRoot) { $vcpkgRoot = Split-Path (Get-Command vcpkg.exe -ErrorAction Stop).Source }
$vcpkg = Join-Path $vcpkgRoot 'vcpkg.exe'
& $vcpkg install speexdsp:x64-windows --classic
if ($LASTEXITCODE -ne 0) { throw 'SpeexDSP installation failed' }
$speexRoot = Join-Path $vcpkgRoot 'installed/x64-windows'
$speexDll = Get-ChildItem (Join-Path $speexRoot 'bin') -Filter '*speexdsp.dll' | Select-Object -First 1
if (-not $speexDll) { throw 'SpeexDSP DLL missing' }
$speexBinary = "$($speexDll.FullName):."
$speexCopyright = Join-Path $speexRoot 'share/speexdsp/copyright'
python download_models.py
if ($LASTEXITCODE -ne 0) { throw 'Model download or verification failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessControl --add-binary $speexBinary --collect-data cv2 --collect-all pyodbc --collect-all aiortc --collect-all sounddevice --hidden-import pyodbc --hidden-import av --add-data 'sql;sql' --add-data 'assets;assets' --add-data 'sounds;sounds' --hidden-import keyring.backends.Windows --hidden-import pygrabber.dshow_graph main.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessMonitor --collect-all pyodbc --collect-all aiortc --collect-all sounddevice --hidden-import pyodbc --hidden-import av --add-data 'sql;sql' --add-data 'assets;assets' --add-data 'sounds;sounds' --hidden-import keyring.backends.Windows monitor.py
if ($LASTEXITCODE -ne 0) { throw 'Monitor build failed' }
# Windows Defender and some endpoint products are less suspicious of an onedir
# distribution than a self-extracting onefile executable.
python -m PyInstaller --noconfirm --clean --onedir --windowed --name FaceAccessControl-Directory --add-binary $speexBinary --collect-data cv2 --collect-all pyodbc --collect-all aiortc --collect-all sounddevice --hidden-import pyodbc --hidden-import av --add-data 'sql;sql' --add-data 'assets;assets' --add-data 'sounds;sounds' --hidden-import keyring.backends.Windows --hidden-import pygrabber.dshow_graph main.py
if ($LASTEXITCODE -ne 0) { throw 'Windows onedir build failed' }
python -m PyInstaller --noconfirm --clean --onedir --windowed --name FaceAccessMonitor-Directory --collect-all pyodbc --collect-all aiortc --collect-all sounddevice --hidden-import pyodbc --hidden-import av --add-data 'sql;sql' --add-data 'sounds;sounds' --hidden-import keyring.backends.Windows monitor.py
if ($LASTEXITCODE -ne 0) { throw 'Windows monitor onedir build failed' }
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
# Exercise the same SQL helper import from the directory build.  The onefile
# smoke test alone does not catch a missing pyodbc collection in onedir.
$directorySmoke = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist/FaceAccessControl-Directory/FaceAccessControl-Directory.exe') -ArgumentList '--sql-diagnostics-smoke-test' -PassThru
if (-not $directorySmoke.WaitForExit(45000)) { $directorySmoke.Kill(); throw 'Directory SQL helper startup timed out' }
if ($directorySmoke.ExitCode -ne 0) { throw 'Directory SQL helper startup failed' }
Remove-Item Env:QT_QPA_PLATFORM
New-Item -ItemType Directory -Force dist/models | Out-Null
Copy-Item models/* dist/models/ -Force
New-Item -ItemType Directory -Force dist/sounds | Out-Null
Copy-Item sounds/* dist/sounds/ -Force
Copy-Item README.md,THIRD_PARTY_NOTICES.md,IMPLEMENTED_MANIFEST.md dist/ -Force
New-Item -ItemType Directory -Force dist/docs | Out-Null
Copy-Item $speexCopyright dist/docs/SpeexDSP-LICENSE.txt -Force
Copy-Item docs/offline-and-monitor.md,docs/recepcja-interkom.md,docs/dodatkowe-funkcje.md,docs/Face_Access_Control_Funkcje_Planowane.docx,docs/Face_Access_Control_Instrukcja_Uzytkownika.docx dist/docs/ -Force
Compress-Archive -Path dist/FaceAccessControl.exe,dist/FaceAccessMonitor.exe,dist/models,dist/docs,dist/sounds,dist/README.md,dist/THIRD_PARTY_NOTICES.md,dist/IMPLEMENTED_MANIFEST.md -DestinationPath dist/FaceAccessControl-Windows.zip -Force
foreach ($bundle in @('FaceAccessControl-Directory','FaceAccessMonitor-Directory')) {
    New-Item -ItemType Directory -Force (Join-Path "dist/$bundle" 'models'),(Join-Path "dist/$bundle" 'sounds'),(Join-Path "dist/$bundle" 'docs') | Out-Null
    Copy-Item models/* (Join-Path "dist/$bundle" 'models') -Force
    Copy-Item sounds/* (Join-Path "dist/$bundle" 'sounds') -Force
    Copy-Item $speexCopyright "dist/$bundle/docs/SpeexDSP-LICENSE.txt" -Force
    Copy-Item docs/offline-and-monitor.md,docs/recepcja-interkom.md,docs/dodatkowe-funkcje.md,docs/Face_Access_Control_Funkcje_Planowane.docx,docs/Face_Access_Control_Instrukcja_Uzytkownika.docx (Join-Path "dist/$bundle" 'docs') -Force
    Copy-Item README.md,THIRD_PARTY_NOTICES.md,IMPLEMENTED_MANIFEST.md "dist/$bundle" -Force
}
Compress-Archive -Path dist/FaceAccessControl-Directory,dist/FaceAccessMonitor-Directory -DestinationPath dist/FaceAccessControl-Windows-Directory.zip -Force
Write-Host 'Built dist/FaceAccessControl-Windows.zip and dist/FaceAccessControl-Windows-Directory.zip'
