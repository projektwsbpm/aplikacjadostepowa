#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" -m pip install -r requirements.txt pyinstaller==6.12.0
"$PYTHON_BIN" download_models.py
rm -rf dist build

DATA_ARGS=(--add-data "sql:sql" --add-data "assets:assets" --add-data "sounds:sounds")
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name FaceAccessControl "${DATA_ARGS[@]}" --collect-data cv2 main.py
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name FaceAccessMonitor "${DATA_ARGS[@]}" monitor.py

mkdir -p dist/models dist/docs
cp -f models/* dist/models/
cp -f README.md THIRD_PARTY_NOTICES.md dist/
cp -f docs/offline-and-monitor.md docs/recepcja-interkom.md docs/dodatkowe-funkcje.md dist/docs/
cp -f docs/Face_Access_Control_Funkcje_Planowane.docx docs/Face_Access_Control_Instrukcja_Uzytkownika.docx dist/docs/

case "$(uname -s)" in
  Darwin) PLATFORM=macOS ;;
  Linux) PLATFORM=Ubuntu ;;
  *) echo "Unsupported platform: $(uname -s)" >&2; exit 1 ;;
esac
(cd dist && zip -qr "FaceAccessControl-${PLATFORM}.zip" FaceAccessControl FaceAccessMonitor models docs README.md THIRD_PARTY_NOTICES.md)
echo "Built dist/FaceAccessControl-${PLATFORM}.zip"
