$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install -r requirements.txt pyinstaller==6.12.0
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
python download_models.py
if ($LASTEXITCODE -ne 0) { throw 'Model download or verification failed' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FaceAccessControl --add-data 'sql;sql' --hidden-import keyring.backends.Windows --hidden-import pygrabber.dshow_graph main.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
New-Item -ItemType Directory -Force dist/models | Out-Null
Copy-Item models/* dist/models/ -Force
Copy-Item README.md,THIRD_PARTY_NOTICES.md dist/ -Force
Compress-Archive -Path dist/FaceAccessControl.exe,dist/models,dist/README.md,dist/THIRD_PARTY_NOTICES.md -DestinationPath dist/FaceAccessControl-Windows.zip -Force
Write-Host 'Built dist/FaceAccessControl-Windows.zip'
