#!/usr/bin/env bash
# Тихий автоматический сбор в My Brain.
#
# Запускается таймером (см. scripts/install_autostart.sh) или вручную.
# В лог пишутся ТОЛЬКО счётчики: ни путей, ни имён файлов, ни содержимого —
# логи могут попасть в journal или в чужие глаза, поэтому личного в них нет.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1

LOG_DIR="data/logs"
mkdir -p "$LOG_DIR" 2>/dev/null
chmod 700 "$LOG_DIR" 2>/dev/null || true

LOG="$LOG_DIR/collect.log"
touch "$LOG" 2>/dev/null
chmod 600 "$LOG" 2>/dev/null || true

# Одновременно — только один сбор: ручной запуск не должен пересечься с таймером.
exec 9>"$LOG_DIR/collect.lock" 2>/dev/null || exit 1
chmod 600 "$LOG_DIR/collect.lock" 2>/dev/null || true
if command -v flock >/dev/null 2>&1; then
  if ! flock -n 9; then
    printf '%s пропуск: предыдущий сбор ещё идёт\n' "$(date '+%F %T')" >> "$LOG"
    exit 0
  fi
fi

PY="python3"
[ -x ".venv/bin/python" ] && PY=".venv/bin/python"

{
  printf '\n===== %s старт =====\n' "$(date '+%F %T')"
  "$PY" scripts/collect.py all --quiet
  code=$?
  printf '===== %s готово (код %s) =====\n' "$(date '+%F %T')" "$code"
} >> "$LOG" 2>&1

# Ротация: лог не должен расти бесконечно.
LINES="$(wc -l < "$LOG" 2>/dev/null || echo 0)"
if [ "${LINES:-0}" -gt 4000 ]; then
  tail -n 2000 "$LOG" > "$LOG.tmp" 2>/dev/null && mv "$LOG.tmp" "$LOG"
  chmod 600 "$LOG" 2>/dev/null || true
fi

exit 0
