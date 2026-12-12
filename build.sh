#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ "${GITHUB_ACTIONS:-}" == "true" && "${RUNNER_OS:-}" == "Linux" ]]; then
  packages=(libegl1 libopengl0 libpulse0 libportaudio2 libspeexdsp1 unixodbc-dev zip
            libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1
            libxcb-render-util0 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0)
  missing=()
  for package in "${packages[@]}"; do
    if [[ "$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null)" != installed ]]; then
      missing+=("$package")
    fi
  done
  if (("${#missing[@]}" > 0)); then
    sudo apt-get update -qq
    sudo apt-get install -y "${missing[@]}"
  fi
fi

find_native_library() {
  local package="$1" soname="$2" library
  library="$(dpkg-query -L "$package" 2>/dev/null | awk -F / -v soname="$soname" '$NF == soname { print }')" || true
  if [[ ! -f "$library" ]]; then
    library="$(LC_ALL=C ldconfig -p | awk -v soname="$soname" '$1 == soname && !found { print $NF; found = 1 }')" || true
  fi
  if [[ ! -f "$library" ]]; then
    echo "Cannot locate $soname. Install the $package package." >&2
    return 1
  fi
  printf '%s\n' "$library"
}

SPEEX_LIBRARY="$(find_native_library libspeexdsp1 libspeexdsp.so.1)"
PORTAUDIO_LIBRARY="$(find_native_library libportaudio2 libportaudio.so.2)"

PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" -m pip install -r requirements.txt pyinstaller==6.12.0
"$PYTHON_BIN" download_models.py
rm -rf dist build

DATA_ARGS=(--add-data "sql:sql" --add-data "assets:assets" --add-data "sounds:sounds")
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name FaceAccessControl "${DATA_ARGS[@]}" --add-binary "$SPEEX_LIBRARY:." --add-binary "$PORTAUDIO_LIBRARY:." \
  --runtime-hook packaging/portaudio_runtime.py --collect-data cv2 --collect-all aiortc --collect-all sounddevice --hidden-import av main.py
dist/FaceAccessControl --intercom-smoke-test
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name FaceAccessMonitor "${DATA_ARGS[@]}" --collect-all aiortc --collect-all sounddevice --hidden-import av monitor.py

mkdir -p dist/models dist/docs dist/sounds
cp /usr/share/doc/libspeexdsp1/copyright dist/docs/SpeexDSP-LICENSE.txt
cp /usr/share/doc/libportaudio2/copyright dist/docs/PortAudio-LICENSE.txt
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
