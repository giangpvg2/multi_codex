#!/usr/bin/env bash
set -euo pipefail

script_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
multi_codex_python="${MULTI_CODEX_PYTHON:-python3}"
if ! command -v "$multi_codex_python" >/dev/null 2>&1; then
  echo 'Cần Python 3.11 trở lên. Cài Python rồi chạy lại install.sh.' >&2
  exit 1
fi
exec "$multi_codex_python" "$script_root/scripts/install.py" "$@"
