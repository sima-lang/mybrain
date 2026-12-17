#!/usr/bin/env bash
# «Особый жест»: быстрая очистка собранного архива.
#
# Что удаляется: база, копии с телефона, логи, отчёты — всё, что собрал My Brain.
# Что НЕ удаляется: исходные файлы (документы, фото, история) и маска.
# После жеста остаётся только маска — безобидный архив.
#
# Заодно останавливается автосбор: иначе через 20 минут архив начнёт наполняться
# заново, и от очистки не останется смысла.
#
# Режимы:
#   bash scripts/panic_wipe.sh                  # окно с отсчётом и кнопкой «Отмена»
#   PANIC_SECONDS=10 bash scripts/panic_wipe.sh # длиннее отсчёт
#   PANIC_INSTANT=1 bash scripts/panic_wipe.sh  # без окна, сразу
#   MYBRAIN_CONFIG=... PANIC_INSTANT=1 ...      # другой конфиг (для проверок)
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1

WAIT="${PANIC_SECONDS:-5}"

notify() {
  command -v notify-send >/dev/null 2>&1 && notify-send "My Brain" "$1" || true
}

# По умолчанию работаем с боевым config.json проекта. Переменные MYBRAIN_CONFIG /
# MYBRAIN_DB позволяют направить жест на другой архив (нужно для проверок).
WIPE_ARGS=(wipe --yes)
[ -n "${MYBRAIN_CONFIG:-}" ] && WIPE_ARGS=(--config "$MYBRAIN_CONFIG" "${WIPE_ARGS[@]}")
[ -n "${MYBRAIN_DB:-}" ] && WIPE_ARGS=(--db "$MYBRAIN_DB" "${WIPE_ARGS[@]}")

finish() {
  # Гасим автосбор, иначе архив начнёт собираться заново.
  # Если задан MYBRAIN_CONFIG, работаем с тестовым архивом и таймер не трогаем.
  if [ -z "${MYBRAIN_CONFIG:-}" ] && command -v systemctl >/dev/null 2>&1; then
    systemctl --user stop mybrain-collect.timer 2>/dev/null || true
  fi
  notify "Собранный архив удалён, автосбор остановлен"
  echo
  echo "Автосбор остановлен. Включить обратно:  systemctl --user start mybrain-collect.timer"
  echo "Собрать заново вручную:                 python3 scripts/collect.py all"
}

if [ "${PANIC_INSTANT:-0}" = "1" ]; then
  python3 scripts/collect.py "${WIPE_ARGS[@]}"
  finish
  exit 0
fi

if command -v zenity >/dev/null 2>&1; then
  # Истечение таймера = отмена: случайно стереть нельзя.
  if ! zenity --question --timeout="$WAIT" \
      --title="My Brain — очистка" \
      --ok-label="Стереть сейчас" --cancel-label="Отмена" \
      --text="Через $WAIT с будет удалён собранный архив (база, логи, копии с телефона).

Исходные файлы не трогаются — удаляется только собранная копия.
Маска остаётся на месте."; then
    notify "Очистка отменена"
    exit 0
  fi
elif command -v notify-send >/dev/null 2>&1; then
  notify "Очистка архива через $WAIT с…"
  sleep "$WAIT"
fi

python3 scripts/collect.py "${WIPE_ARGS[@]}"
finish
