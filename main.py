# INSTALL: py -m pip install -r requirements.txt && py download_models.py
# BUILD: powershell -ExecutionPolicy Bypass -File build.ps1
from accesscontrol.gui import main

if __name__ == '__main__':
    raise SystemExit(main())
