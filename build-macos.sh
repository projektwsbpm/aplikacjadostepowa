#!/usr/bin/env bash
set -euo pipefail
if [[ "$(uname -s)" != "Darwin" ]]; then echo 'Uruchom ten skrypt na macOS.' >&2; exit 2; fi
exec "$(dirname "$0")/build.sh"
