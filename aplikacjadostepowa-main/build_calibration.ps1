$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install -r requirements.txt pyinstaller==6.12.0
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
# Standalone EXE only; use the models folder already shipped with the main app.
$env:QT_QPA_PLATFORM = 'offscreen'
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceCalibration --hidden-import keyring.backends.Windows --hidden-import pygrabber.dshow_graph calibration.py
if ($LASTEXITCODE -ne 0) { throw 'Calibration build failed' }
$calibrationSmoke = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist/FaceCalibration.exe') -ArgumentList '--smoke-test' -PassThru
if (-not $calibrationSmoke.WaitForExit(45000)) {
    $calibrationSmoke.Kill()
    throw 'Calibration startup timed out'
}
if ($calibrationSmoke.ExitCode -ne 0) { throw 'Calibration startup failed' }
Remove-Item Env:QT_QPA_PLATFORM
Write-Host 'Built dist/FaceCalibration.exe (place beside the main application and models folder)'
