#!/usr/bin/env bash
# Регрессионные проверки My Brain на временных данных.
# Ничего не трогает в реальных папках. Запуск: bash scripts/smoke_test.sh
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

DB="$TMP/mybrain.db"
CFG="$TMP/нет-такого-config.json"   # пустые настройки по умолчанию
FAILED=0

step() { printf '\n=== %s ===\n' "$1"; }
ok()   { echo "  ОК: $1"; }
bad()  { echo "  ПРОВАЛ: $1"; FAILED=1; }

collect() { python3 scripts/collect.py --db "$DB" --config "$CFG" "$@"; }

# --------------------------------------------------------------------------
step "1/16 Подготовка тестовых данных"
mkdir -p "$TMP/Документы/подпапка"
printf 'Закон Ома: сила тока равна напряжению, делённому на сопротивление.\n' \
  > "$TMP/Документы/физика.txt"
printf '{"note":"встреча в пятницу про видеокарту 3060"}\n' \
  > "$TMP/Документы/заметки.json"
printf 'Заметка во вложенной папке про Telegram-экспорт.\n' \
  > "$TMP/Документы/подпапка/вложенная.md"
printf 'def tokenizer(text):\n    return text.split()\n' \
  > "$TMP/Документы/tokenizer.py"             # код, НЕ секрет
printf 'API_KEY=super-secret-hunter2\n' > "$TMP/Документы/credentials.json"
printf 'TOKEN=hunter2\n' > "$TMP/Документы/token.json"     # секрет
printf 'Пароль: hunter2\n' > "$TMP/Документы/.env"          # секрет
printf '\x00\x01\x02\x03binary' > "$TMP/Документы/картинка.bin"
find "$TMP/Документы" -type f | sort

# --------------------------------------------------------------------------
step "2/16 init"
if collect init | grep -q "FTS5"; then
  ok "база создана"
else
  bad "init не сработал"
fi
# --db должен уводить базу во временный файл, а не в рабочую data/mybrain.db.
if [ -f "$DB" ]; then
  ok "--db указывает на временную базу"
else
  bad "--db проигнорирован (база создана не там)"
fi

# --------------------------------------------------------------------------
step "3/16 files: индексируются 4 текстовых файла, tokenizer.py не считается секретом"
OUT="$(collect files --roots "$TMP/Документы")"
echo "$OUT"
echo "$OUT" | grep -q "new=4" && ok "new=4 (физика, заметки, вложенная, tokenizer.py)" \
  || bad "ожидалось new=4"

# --------------------------------------------------------------------------
step "4/16 Повторный сбор ничего не переписывает (инкрементальность)"
OUT="$(collect files --roots "$TMP/Документы")"
echo "$OUT"
echo "$OUT" | grep -q "new=0" && echo "$OUT" | grep -q "same=4" \
  && ok "second run: new=0, same=4" || bad "повторный прогон переписывает файлы"

# --------------------------------------------------------------------------
step "5/16 Поиск по содержимому и по имени файла"
collect search "закон Ома" | grep -q "физика.txt" && ok "нашёлся физика.txt" \
  || bad "не нашёлся физика.txt"
collect search "видеокарту" | grep -q "заметки.json" && ok "нашёлся заметки.json" \
  || bad "не нашёлся заметки.json"
collect search "tokenizer" | grep -q "tokenizer.py" && ok "код tokenizer.py в базе" \
  || bad "tokenizer.py ошибочно пропущен"

# --------------------------------------------------------------------------
step "6/16 Секреты не попали в базу"
for secret in hunter2 super-secret; do
  if collect search "$secret" | grep -qi "найдено: [1-9]"; then
    bad "секрет «$secret» попал в базу"
  else
    ok "«$secret» в базе отсутствует"
  fi
done
if collect search "token.json" | grep -qi "найдено: [1-9]"; then
  bad "token.json попал в базу"
else
  ok "token.json не проиндексирован"
fi

# --------------------------------------------------------------------------
step "7/16 Лимит max_files не теряет уже собранное (регресс)"
# Отдельная папка только с обычными текстовыми файлами: если положить туда же
# секреты, лимит съедят они, и пустая база ничего не докажет.
mkdir -p "$TMP/limit-src"
for i in 1 2 3 4 5 6; do printf 'текстовый файл %s\n' "$i" > "$TMP/limit-src/f$i.txt"; done
DB2="$TMP/limit.db"
CFG2="$TMP/limit.json"
printf '{"max_files":3}\n' > "$CFG2"
python3 scripts/collect.py --config "$CFG2" --db "$DB2" init >/dev/null
# Вывод сохраняем в переменную: `| grep -q` закрывает канал и убивает процесс по SIGPIPE.
LIMIT_OUT="$(python3 scripts/collect.py --config "$CFG2" --db "$DB2" files \
  --roots "$TMP/limit-src" 2>&1)"
echo "$LIMIT_OUT"
echo "$LIMIT_OUT" | grep -q "лимит max_files" && ok "лимит сработал" || bad "лимит не сработал"
N="$(python3 -c "import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute('SELECT COUNT(*) FROM documents').fetchone()[0])" "$DB2")"
if [ "$N" -gt 0 ]; then
  ok "в базе сохранилось $N записей (не потерялись)"
else
  bad "при срабатывании max_files база пуста — коммит потерян"
fi

# --------------------------------------------------------------------------
step "8/16 Битый config.json даёт понятное сообщение, а не трейсбек"
printf '{ это не json' > "$TMP/bad.json"
OUT="$(python3 scripts/collect.py --config "$TMP/bad.json" --db "$TMP/x.db" stats 2>&1)"
if echo "$OUT" | grep -q "Не удалось прочитать настройки"; then
  ok "сообщение понятное"
else
  bad "нет понятного сообщения о битом конфиге"
fi
echo "$OUT" | grep -q "Traceback" && bad "показан трейсбек" || ok "трейсбека нет"

# --------------------------------------------------------------------------
step "9/16 Подсветка ключевых слов (логика ui/highlight.js)"
if command -v node >/dev/null 2>&1; then
  if node scripts/highlight_test.js > "$TMP/highlight.log" 2>&1; then
    ok "все проверки подсветки прошли"
  else
    bad "подсветка работает неправильно"
    cat "$TMP/highlight.log"
  fi
else
  echo "  (node не установлен — проверка подсветки пропущена)"
fi

# --------------------------------------------------------------------------
step "10/16 Тихий режим не печатает пути (режим автосбора)"
Q1="$(python3 scripts/collect.py --quiet --db "$DB" --config "$CFG" files \
  --roots "$TMP/Документы" 2>&1)"
Q2="$(python3 scripts/collect.py --db "$DB" --config "$CFG" files \
  --roots "$TMP/Документы" --quiet 2>&1)"
if echo "$Q1$Q2" | grep -q "$TMP"; then
  bad "в тихом режиме печатаются пути"
else
  ok "путей в выводе нет (ключ работает и до подкоманды, и после)"
fi

step "11/16 Права: архив закрыт от других пользователей"
MODE_DB="$(stat -c '%a' "$DB" 2>/dev/null)"
MODE_DIR="$(stat -c '%a' "$(dirname "$DB")" 2>/dev/null)"
[ "$MODE_DB" = "600" ] && ok "база 600" || bad "права базы: $MODE_DB (нужно 600)"
[ "$MODE_DIR" = "700" ] && ok "каталог 700" || bad "права каталога: $MODE_DIR (нужно 700)"

step "12/16 Самопроверка (doctor)"
DOUT="$(python3 scripts/collect.py --db "$DB" --config "$CFG" doctor 2>&1)"
if echo "$DOUT" | grep -q "Критичных проблем нет"; then
  ok "критичных проблем нет"
else
  bad "doctor нашёл проблемы"
  echo "$DOUT" | grep -B1 -A2 "ПРОВАЛ" | head -8
fi

step "13/16 Маска: неверный пароль открывает безобидный архив"
PORT=$(( 9100 + $$ % 400 ))
python3 -m core.decoy "$TMP/notes.db" >/dev/null 2>&1
cat > "$TMP/web.json" <<JSON
{ "db": "$DB", "decoy_db": "$TMP/notes.db",
  "web": { "host": "127.0.0.1", "port": $PORT, "password": "verniy-parol" } }
JSON
MYBRAIN_CONFIG="$TMP/web.json" python3 main.py > "$TMP/web.log" 2>&1 &
WEB_PID=$!
for _ in $(seq 1 40); do
  curl -s -o /dev/null "http://127.0.0.1:$PORT/login" && break
  sleep 0.3
done
login_cookie() {
  curl -s -i -X POST --data-urlencode "password=$1" "http://127.0.0.1:$PORT/login" \
    | grep -i '^set-cookie' | sed 's/.*mb=\([^;]*\).*/\1/' | tr -d '\r'
}
total_for() {
  curl -s -H "Cookie: mb=$1" "http://127.0.0.1:$PORT/api/stats" \
    | python3 -c "import json,sys; print(json.load(sys.stdin).get('total', -1))" 2>/dev/null
}
found_for() {
  curl -s -H "Cookie: mb=$1" --get --data-urlencode "q=$2" \
    "http://127.0.0.1:$PORT/api/search" \
    | python3 -c "import json,sys; print(json.load(sys.stdin).get('count', -1))" 2>/dev/null
}
NOAUTH="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/stats")"
[ "$NOAUTH" = "401" ] && ok "без входа доступа нет (401)" || bad "без входа код $NOAUTH"

C_WRONG="$(login_cookie 'неверный-пароль')"
C_RIGHT="$(login_cookie 'verniy-parol')"
DECOY_TOTAL="$(total_for "$C_WRONG")"
REAL_TOTAL="$(total_for "$C_RIGHT")"
# Маркер берём такой, которого в маске нет: «tokenizer» есть только
# в настоящем архиве (в маске свои безобидные заметки, включая закон Ома).
DECOY_SECRET="$(found_for "$C_WRONG" 'tokenizer')"
REAL_SECRET="$(found_for "$C_RIGHT" 'tokenizer')"

[ "${DECOY_TOTAL:-0}" -gt 100 ] && ok "неверный пароль открыл маску ($DECOY_TOTAL записей)" \
  || bad "маска не открылась (total=$DECOY_TOTAL)"
[ "$REAL_TOTAL" = "4" ] && ok "верный пароль открыл настоящий архив (4 записи)" \
  || bad "верный пароль дал total=$REAL_TOTAL (ожидалось 4)"
[ "$DECOY_SECRET" = "0" ] && ok "из маски настоящие данные не видны (совпадений 0)" \
  || bad "из маски видно настоящие данные (совпадений $DECOY_SECRET)"
[ "$REAL_SECRET" != "0" ] && ok "в настоящем архиве поиск работает ($REAL_SECRET)" \
  || bad "в настоящем архиве поиск не работает"
kill "$WEB_PID" 2>/dev/null
wait "$WEB_PID" 2>/dev/null

step "14/16 Особый жест: стирает архив, но оставляет маску"
mkdir -p "$TMP/panic/data"
cp "$TMP/notes.db" "$TMP/panic/data/notes.db"
printf 'секрет' > "$TMP/panic/data/mybrain.db"
cat > "$TMP/panic/config.json" <<JSON
{ "db": "$TMP/panic/data/mybrain.db", "decoy_db": "$TMP/panic/data/notes.db" }
JSON
MYBRAIN_CONFIG="$TMP/panic/config.json" PANIC_INSTANT=1 \
  bash scripts/panic_wipe.sh > "$TMP/panic/out.txt" 2>&1
[ ! -f "$TMP/panic/data/mybrain.db" ] && ok "собранный архив стёрт" \
  || bad "архив не стёрт"
[ -f "$TMP/panic/data/notes.db" ] && ok "маска осталась на месте" \
  || bad "маска исчезла"
grep -q "Автосбор остановлен" "$TMP/panic/out.txt" && ok "сообщает про остановку автосбора" \
  || bad "нет сообщения про автосбор (таймер в тестах не трогаем)"

step "15/16 Регистрация при первом входе и пароль хешем"
mkdir -p "$TMP/auth/Д"
printf 'секретный документ про видеокарту\n' > "$TMP/auth/Д/секрет.txt"
python3 scripts/collect.py --db "$TMP/auth/real.db" --config "$CFG" init >/dev/null
python3 scripts/collect.py --db "$TMP/auth/real.db" --config "$CFG" files \
  --roots "$TMP/auth/Д" >/dev/null
AUTH_PORT=$(( PORT + 1 ))
cat > "$TMP/auth/config.json" <<JSON
{ "db": "$TMP/auth/real.db", "decoy_db": "$TMP/auth/notes.db",
  "web": { "host": "127.0.0.1", "port": $AUTH_PORT } }
JSON
MYBRAIN_CONFIG="$TMP/auth/config.json" python3 main.py > "$TMP/auth/server.log" 2>&1 &
AUTH_PID=$!
for _ in $(seq 1 40); do
  curl -s -o /dev/null "http://127.0.0.1:$AUTH_PORT/login" && break
  sleep 0.3
done
AB="http://127.0.0.1:$AUTH_PORT"

code="$(curl -s -o /dev/null -w '%{http_code}' "$AB/")"
[ "$code" = "302" ] && ok "до регистрации — редирект на регистрацию" \
  || bad "до регистрации код $code (ждали 302)"
curl -s "$AB/register" | grep -q "Создать архив" && ok "страница регистрации отдаётся" \
  || bad "страница регистрации не открылась"

code="$(curl -s -o /dev/null -w '%{http_code}' -X POST -d 'password=123&confirm=123' "$AB/register")"
[ "$code" = "400" ] && ok "слабый пароль отклонён" || bad "слабый пароль принят ($code)"

C_REAL="$(curl -s -i -X POST --data-urlencode 'password=verniy-parol' \
  --data-urlencode 'confirm=verniy-parol' "$AB/register" \
  | grep -i '^set-cookie' | sed 's/.*mb=\([^;]*\).*/\1/' | tr -d '\r')"
[ -n "$C_REAL" ] && ok "регистрация создала сессию" || bad "нет cookie после регистрации"
ATOTAL="$(curl -s -H "Cookie: mb=$C_REAL" "$AB/api/stats" \
  | python3 -c "import json,sys; print(json.load(sys.stdin).get('total', -1))" 2>/dev/null)"
[ "$ATOTAL" = "1" ] && ok "после регистрации открылся настоящий архив" \
  || bad "после регистрации total=$ATOTAL"

if grep -q '"password_hash"' "$TMP/auth/config.json" \
   && [ "$(grep -c '"password"' "$TMP/auth/config.json")" = "0" ]; then
  ok "пароль сохранён хешем, открытого текста нет"
else
  bad "пароль хранится небезопасно"
fi

C_DECOY="$(curl -s -i -X POST --data-urlencode 'password=chto-popalo' "$AB/login" \
  | grep -i '^set-cookie' | sed 's/.*mb=\([^;]*\).*/\1/' | tr -d '\r')"
DTOTAL="$(curl -s -H "Cookie: mb=$C_DECOY" "$AB/api/stats" \
  | python3 -c "import json,sys; print(json.load(sys.stdin).get('total', -1))" 2>/dev/null)"
[ "${DTOTAL:-0}" -gt 100 ] && ok "неверный пароль открыл маску ($DTOTAL)" \
  || bad "после регистрации маска не открылась ($DTOTAL)"

# Выход выполняем С cookie: серверу нужно знать, какую сессию закрывать.
curl -s -X POST -H "Cookie: mb=$C_REAL" "$AB/logout" >/dev/null
code="$(curl -s -o /dev/null -w '%{http_code}' -H "Cookie: mb=$C_REAL" "$AB/api/stats")"
[ "$code" = "401" ] && ok "после выхода старая сессия не работает" \
  || bad "после выхода старая сессия ещё жива (код $code)"

kill "$AUTH_PID" 2>/dev/null
wait "$AUTH_PID" 2>/dev/null

step "16/16 Итоговая статистика"
collect stats

if [ "$FAILED" -eq 0 ]; then
  echo -e "\nВСЁ ХОРОШО: сбор, инкрементальность, поиск, защита от секретов и лимиты работают."
else
  echo -e "\nЕСТЬ ПРОВАЛЫ — смотри выше."
fi
exit "$FAILED"
