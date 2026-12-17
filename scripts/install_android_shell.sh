#!/data/data/com.termux/files/usr/bin/bash
# Оболочка для Android: чтобы не жить в терминале.
#
# Что делает (запускать в Termux один раз):
#   1. команда `mb` с подкомандами: start | stop | status | update | open
#   2. ярлык для Termux:Widget (если аддон установлен) — иконка на главном экране
#   3. автозапуск при загрузке для Termux:Boot (если аддон установлен)
#   4. подсказка, как сделать ярлык-приложение для веб-интерфейса
#
# Запуск:  bash scripts/install_android_shell.sh
set -uo pipefail

DEST="$HOME/mybrain"
PORT="${MB_PORT:-8765}"

if [ ! -d "$DEST" ]; then
  echo "Нет каталога $DEST — сначала установи My Brain (см. README)."
  exit 1
fi

echo "=== 1. Команда mb ==="
cat > "$PREFIX/bin/mb" <<'MB_SCRIPT'
#!/data/data/com.termux/files/usr/bin/bash
# My Brain на телефоне: запуск сервера и открытие интерфейса.
PORT="${MB_PORT:-8765}"
DEST="$HOME/mybrain"
LOG="$HOME/mb-server.log"

cd "$DEST" 2>/dev/null || { echo "нет каталога $DEST"; exit 1; }

running() { pgrep -f "main.py --port" >/dev/null 2>&1; }

start() {
  if running; then
    echo "My Brain уже работает: http://127.0.0.1:$PORT"
  else
    # Не даём Android усыпить Termux, пока сервер нужен (если есть Termux:API).
    command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null
    nohup python main.py --port "$PORT" > "$LOG" 2>&1 &
    sleep 2
    if running; then
      echo "My Brain запущен: http://127.0.0.1:$PORT"
    else
      echo "Не удалось запустить. Последние строки лога:"
      tail -5 "$LOG"
      exit 1
    fi
  fi
  am start -a android.intent.action.VIEW -d "http://127.0.0.1:$PORT" >/dev/null 2>&1
}

stop() {
  pkill -f "main.py --port" 2>/dev/null
  command -v termux-wake-unlock >/dev/null 2>&1 && termux-wake-unlock 2>/dev/null
  echo "My Brain остановлен"
}

case "${1:-start}" in
  start|"") start ;;
  stop|off) stop ;;
  restart) stop; sleep 1; start ;;
  status)
    if running; then
      echo "работает: http://127.0.0.1:$PORT"
      python scripts/collect.py stats 2>/dev/null | head -6
    else
      echo "остановлен"
    fi ;;
  update)
    git pull --ff-only 2>&1 | tail -3
    stop; start ;;
  collect)
    python scripts/collect.py files --quiet 2>&1 | tail -2 ;;
  open)
    am start -a android.intent.action.VIEW -d "http://127.0.0.1:$PORT" >/dev/null 2>&1
    echo "открываю http://127.0.0.1:$PORT" ;;
  *)
    echo "использование: mb [start|stop|restart|status|update|collect|open]" ;;
esac
MB_SCRIPT
chmod +x "$PREFIX/bin/mb"
echo "  готово: $(command -v mb)"

echo "=== 2. Ярлык для Termux:Widget ==="
mkdir -p "$HOME/.shortcuts"
cat > "$HOME/.shortcuts/My Brain.sh" <<'WIDGET_SCRIPT'
#!/data/data/com.termux/files/usr/bin/bash
exec "$PREFIX/bin/mb" start
WIDGET_SCRIPT
cat > "$HOME/.shortcuts/My Brain — стоп.sh" <<'WIDGET_SCRIPT'
#!/data/data/com.termux/files/usr/bin/bash
exec "$PREFIX/bin/mb" stop
WIDGET_SCRIPT
chmod +x "$HOME/.shortcuts/"*.sh
echo "  скрипты ярлыков: $HOME/.shortcuts/"

echo "=== 3. Автозапуск при загрузке (Termux:Boot) ==="
mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/start-mybrain.sh" <<'BOOT_SCRIPT'
#!/data/data/com.termux/files/usr/bin/bash
# Запускается при загрузке телефона, если установлен Termux:Boot.
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null
sleep 20
"$PREFIX/bin/mb" start >/dev/null 2>&1
BOOT_SCRIPT
chmod +x "$HOME/.termux/boot/start-mybrain.sh"
echo "  готово: $HOME/.termux/boot/start-mybrain.sh"

cat <<'TXT'

=== Как пользоваться без терминала ===

1) Ярлык-приложение (работает всегда, ничего ставить не нужно):
   - открой My Brain в браузере (Firefox) на телефоне: http://127.0.0.1:8765
   - меню браузера (⋮) → «Добавить на главный экран»
   - на главном экране появится иконка My Brain; она открывает интерфейс
     без адресной строки, как обычное приложение.

2) Ярлык, который сам запускает сервер (нужен аддон Termux:Widget):
   - поставь Termux:Widget (F-Droid или Google Play, версия под твой Termux)
   - долгое нажатие на главном экране → Виджеты → Termux:Widget
   - выбери «My Brain» (запуск) и «My Brain — стоп»

3) Автозапуск после перезагрузки телефона (нужен аддон Termux:Boot):
   - поставь Termux:Boot, один раз открой его
   - скрипт уже лежит в ~/.termux/boot/start-mybrain.sh

Важно: аддоны Termux должны быть той же сборки, что и Termux
(F-Droid к F-Droid, Play к Play) — иначе они не увидят файлы Termux.
TXT
