$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install -r requirements.txt pyinstaller==6.12.0
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
python download_models.py
if ($LASTEXITCODE -ne 0) { throw 'Model download or verification failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessControl --add-data 'sql;sql' --hidden-import keyring.backends.Windows --hidden-import pygrabber.dshow_graph main.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
# Verify the shipped PAD model executes with the pinned OpenCV runtime.
python -c "from accesscontrol.antispoof import AntiSpoofEngine; import numpy as np; e=AntiSpoofEngine('models/MiniFASNetV2.onnx'); print(e.evaluate(np.zeros((160,160,3),dtype=np.uint8),(40,40,60,60),0.8))"
if ($LASTEXITCODE -ne 0) { throw 'Anti-spoof model validation failed' }
# Verify that the actual frozen application starts and exits cleanly.
$env:QT_QPA_PLATFORM = 'offscreen'
$smokeProcess = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist/FaceAccessControl.exe') -ArgumentList '--smoke-test' -PassThru
if (-not $smokeProcess.WaitForExit(45000)) {
    $smokeProcess.Kill()
    throw 'Packaged application did not finish its startup check'
}
if ($smokeProcess.ExitCode -ne 0) { throw 'Packaged application startup failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceCalibration --hidden-import keyring.backends.Windows --hidden-import pygrabber.dshow_graph calibration.py
if ($LASTEXITCODE -ne 0) { throw 'Calibration build failed' }
$calibrationSmoke = Start-Process -FilePath (Join-Path $PSScriptRoot 'dist/FaceCalibration.exe') -ArgumentList '--smoke-test' -PassThru
if (-not $calibrationSmoke.WaitForExit(45000)) {
    $calibrationSmoke.Kill()
    throw 'Calibration startup timed out'
}
if ($calibrationSmoke.ExitCode -ne 0) { throw 'Calibration startup failed' }
Remove-Item Env:QT_QPA_PLATFORM
New-Item -ItemType Directory -Force dist/models | Out-Null
Copy-Item models/* dist/models/ -Force
Copy-Item README.md,THIRD_PARTY_NOTICES.md dist/ -Force
Compress-Archive -Path dist/FaceAccessControl.exe,dist/FaceCalibration.exe,dist/models,dist/README.md,dist/THIRD_PARTY_NOTICES.md -DestinationPath dist/FaceAccessControl-Windows.zip -Force
Write-Host 'Built dist/FaceAccessControl-Windows.zip'
