#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

find_speex() {
  local library
  library="$(dpkg-query -L libspeexdsp1 2>/dev/null | awk '/\/libspeexdsp\.so\.1$/ { print }')" || true
  if [[ ! -f "$library" ]]; then
    library="$(LC_ALL=C ldconfig -p | awk '$1 == "libspeexdsp.so.1" && !found { print $NF; found = 1 }')" || true
  fi
  [[ -f "$library" ]] && printf '%s\n' "$library"
}

if ! SPEEX_LIBRARY="$(find_speex)"; then
  if [[ "${GITHUB_ACTIONS:-}" == "true" && "${RUNNER_OS:-}" == "Linux" ]]; then
    sudo apt-get update -qq
    sudo apt-get install -y libspeexdsp1
  fi
  if ! SPEEX_LIBRARY="$(find_speex)"; then
    echo 'Cannot locate libspeexdsp.so.1. Install the libspeexdsp1 package.' >&2
    exit 1
  fi
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" -m pip install -r requirements.txt pyinstaller==6.12.0
"$PYTHON_BIN" download_models.py
rm -rf dist build

DATA_ARGS=(--add-data "sql:sql" --add-data "assets:assets" --add-data "sounds:sounds")
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name FaceAccessControl "${DATA_ARGS[@]}" --add-binary "$SPEEX_LIBRARY:." --collect-data cv2 --collect-all aiortc --collect-all sounddevice --hidden-import av main.py
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name FaceAccessMonitor "${DATA_ARGS[@]}" --collect-all aiortc --collect-all sounddevice --hidden-import av monitor.py

dist/FaceAccessControl --intercom-smoke-test
mkdir -p dist/models dist/docs dist/sounds
cp /usr/share/doc/libspeexdsp1/copyright dist/docs/SpeexDSP-LICENSE.txt
cp -f models/* dist/models/
cp -f sounds/* dist/sounds/
cp -f README.md THIRD_PARTY_NOTICES.md IMPLEMENTED_MANIFEST.md dist/
cp -f docs/offline-and-monitor.md docs/recepcja-interkom.md docs/dodatkowe-funkcje.md dist/docs/
cp -f docs/Face_Access_Control_Funkcje_Planowane.docx docs/Face_Access_Control_Instrukcja_Uzytkownika.docx dist/docs/

if [[ "$(uname -s)" != "Linux" ]]; then
  echo 'Ten workflow buduje tylko Ubuntu/Linux. Build macOS jest wyłączony.' >&2
  exit 1
fi
PLATFORM=Ubuntu
(cd dist && zip -qr "FaceAccessControl-${PLATFORM}.zip" FaceAccessControl FaceAccessMonitor models sounds docs README.md THIRD_PARTY_NOTICES.md IMPLEMENTED_MANIFEST.md)
echo "Built dist/FaceAccessControl-${PLATFORM}.zip"
