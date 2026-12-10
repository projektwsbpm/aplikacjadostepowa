#!/usr/bin/env bash
set -euo pipefail
if [[ "$(uname -s)" != "Linux" ]]; then echo 'Uruchom ten skrypt na Ubuntu/Linux.' >&2; exit 2; fi
exec "$(dirname "$0")/build.sh"
