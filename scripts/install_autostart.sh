#!/usr/bin/env bash
# Ставит пользовательский systemd-таймер: My Brain собирает информацию сам.
#
# Запуск:
#     bash scripts/install_autostart.sh          # каждые 20 минут
#     bash scripts/install_autostart.sh 60       # каждые 60 минут
#
# Ничего не публикует и не отправляет: только локальный таймер в твоём профиле.
set -euo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
INTERVAL="${1:-20}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

if ! command -v systemctl >/dev/null 2>&1; then
  echo "systemctl не найден — система без systemd."
  echo "Тогда запусти вручную:  python3 scripts/collect.py watch --interval $((INTERVAL * 60))"
  exit 1
fi

mkdir -p "$UNIT_DIR"
sed "s|__PROJECT__|$PROJECT|g" "$PROJECT/systemd/mybrain-collect.service" \
  > "$UNIT_DIR/mybrain-collect.service"
sed "s|__INTERVAL__|$INTERVAL|g" "$PROJECT/systemd/mybrain-collect.timer" \
  > "$UNIT_DIR/mybrain-collect.timer"

# Личное — только владельцу.
chmod 700 "$PROJECT/data" 2>/dev/null || true
chmod 700 "$PROJECT/data/logs" 2>/dev/null || true
chmod 600 "$PROJECT/config.json" 2>/dev/null || true
chmod +x "$PROJECT/scripts/brain_collect.sh"

systemctl --user daemon-reload
systemctl --user enable --now mybrain-collect.timer

echo "Готово: сбор каждые $INTERVAL мин (таймер в $UNIT_DIR)."
echo
systemctl --user list-timers mybrain-collect.timer --no-pager 2>/dev/null || true
echo
echo "Проверить прямо сейчас:  systemctl --user start mybrain-collect.service"
echo "Лог сбора:               $PROJECT/data/logs/collect.log"
echo "Остановить:              systemctl --user disable --now mybrain-collect.timer"
echo "Удалить:                 rm $UNIT_DIR/mybrain-collect.{service,timer} && systemctl --user daemon-reload"
