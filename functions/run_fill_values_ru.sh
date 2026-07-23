#!/usr/bin/env bash
# Запуск fill_values_ru.py.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"

exec "$PY" "$SCRIPT_DIR/fill_values_ru.py" "$@"
