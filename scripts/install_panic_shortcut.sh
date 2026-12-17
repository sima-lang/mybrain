#!/usr/bin/env bash
# Вешает «особый жест» — горячую клавишу для очистки собранного архива.
#
# Запуск:
#     bash scripts/install_panic_shortcut.sh                      # Ctrl+Alt+Shift+W
#     bash scripts/install_panic_shortcut.sh '<Control><Alt>Delete'
#
# Клавиша вызывает scripts/panic_wipe.sh: показывает отсчёт с кнопкой «Отмена»
# и по подтверждению удаляет собранный архив (исходные файлы и маска остаются).
set -euo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
CHORD="${1:-<Control><Alt><Shift>W}"
SCHEMA="org.gnome.settings-daemon.plugins.media-keys"
ENTRY="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/mybrain-panic/"

if ! command -v gsettings >/dev/null 2>&1; then
  echo "gsettings не найден (это не GNOME)."
  echo "Тогда очистка вручную:  bash $PROJECT/scripts/panic_wipe.sh"
  echo "Или совсем без окна:    PANIC_INSTANT=1 bash $PROJECT/scripts/panic_wipe.sh"
  exit 1
fi

chmod +x "$PROJECT/scripts/panic_wipe.sh"

# Добавляем наш путь в список пользовательских привязок, не затирая чужие.
NEW_LIST="$(python3 - "$ENTRY" <<'PY'
import ast, subprocess, sys

entry = sys.argv[1]
raw = subprocess.run(
    ["gsettings", "get", "org.gnome.settings-daemon.plugins.media-keys",
     "custom-keybindings"],
    capture_output=True, text=True, check=False).stdout.strip()
raw = raw.replace("@as ", "").strip() or "[]"
try:
    items = ast.literal_eval(raw)
except (ValueError, SyntaxError):
    items = []
if not isinstance(items, list):
    items = []
if entry not in items:
    items.append(entry)
print("[" + ", ".join("'%s'" % i for i in items) + "]")
PY
)"

gsettings set "$SCHEMA" custom-keybindings "$NEW_LIST"
gsettings set "$SCHEMA.custom-keybinding:$ENTRY" name "My Brain: очистка архива"
gsettings set "$SCHEMA.custom-keybinding:$ENTRY" command \
  "bash $PROJECT/scripts/panic_wipe.sh"
gsettings set "$SCHEMA.custom-keybinding:$ENTRY" binding "$CHORD"

echo "Особый жест назначен: $CHORD"
echo "Что делает: отсчёт 5 с с кнопкой «Отмена», затем удаляет собранный архив."
echo "  скрипт:   $PROJECT/scripts/panic_wipe.sh"
echo "  вручную:  bash $PROJECT/scripts/panic_wipe.sh"
echo "  мгновенно: PANIC_INSTANT=1 bash $PROJECT/scripts/panic_wipe.sh"
echo
echo "Проверить привязку:"
echo "  gsettings get $SCHEMA.custom-keybinding:$ENTRY binding"
echo "Убрать жест:"
echo "  gsettings reset $SCHEMA.custom-keybinding:$ENTRY binding"
echo "  gsettings reset-recursively $SCHEMA.custom-keybinding:$ENTRY"
