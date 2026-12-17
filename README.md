# My Brain

Локальный агрегатор личной информации: собирает в одну базу то, что размазано по
ПК, браузеру, Telegram и телефону, и даёт по этому поиск.

**Всё остаётся на этом компьютере.** Никакого облака, никаких аккаунтов, никаких
отправок на GitHub. Пароль и биометрия — только локально.

## Быстрый старт

```bash
cd <путь-к-mybrain>

python3 scripts/collect.py init            # создать базу
python3 scripts/collect.py files           # файлы ПК (~/Документы, ~/Загрузки, ~/Рабочий стол)
python3 scripts/collect.py browser         # история Firefox/Chrome
python3 scripts/collect.py phone           # телефон (нужен подключённый по USB)
python3 scripts/collect.py tg --export <папка экспорта Telegram>
python3 scripts/collect.py stats           # что собралось
python3 scripts/report.py                  # человекочитаемый отчёт: фото, папки, годы, сайты

python3 scripts/collect.py search "закон Ома"   # поиск из консоли
python3 main.py                                # поиск в браузере: http://127.0.0.1:8765

bash scripts/install_autostart.sh              # чтобы собиралось само (таймер на 20 мин)
bash scripts/install_panic_shortcut.sh         # «особый жест» Ctrl+Alt+Shift+W — очистка архива
python3 scripts/collect.py doctor              # самопроверка: права, секреты, сеть, git
```

Всё сразу:

```bash
python3 scripts/collect.py all
```

Подробно про телефон, Telegram и MAX/ВК — в [ИНСТРУКЦИЯ.md](ИНСТРУКЦИЯ.md).

## Что внутри

```
mybrain/
├── main.py                 # веб-интерфейс поиска (только localhost)
├── scripts/
│   ├── collect.py          # сбор: files | browser | tg | phone | all | prune | stats | search | watch | doctor
│   ├── report.py           # отчёт «что собрано»
│   ├── brain_collect.sh    # тихий автосбор для таймера (лог без путей)
│   ├── install_autostart.sh# поставить systemd-таймер
│   ├── install_android_shell.sh # ярлык, автозапуск и команда mb на телефоне
│   ├── highlight_test.js   # тесты подсветки ключевых слов
│   └── smoke_test.sh       # самопроверка на временных данных
├── systemd/                # шаблоны юнита и таймера автосбора
├── core/
│   ├── db.py               # SQLite + FTS5: схема, запись, права 600
│   ├── extract.py          # текст из файлов, пропуск секретов и бинарников
│   ├── indexer.py          # обход каталогов и инкрементальная индексация
│   ├── privacy.py          # аудит: права, секреты, сеть, git
│   ├── search.py           # FTS5 + откат на LIKE
│   └── sources/            # files.py, browser.py, telegram.py, phone.py
├── ui/                     # index.html + style.css + highlight.js (подсветка слов)
├── config.json             # настройки (в git не попадает)
└── data/                   # база и скачанное с телефона (в git не попадает)
```

## Что попадает в базу

| Источник | Что индексируется |
|---|---|
| `files` | текстовые файлы (txt, md, json, py, csv, log, html, …) до 4 МБ |
| `files` + `index_media: true` | ещё и фото/видео/аудио — **только метаданные**, без чтения содержимого |
| `browser` | заголовок + URL из истории Firefox и Chromium-семейства |
| `telegram` | сообщения из экспорта Telegram Desktop (`result.json`) |
| `phone` | DCIM, Pictures, Movies, Download, Documents, Telegram, WhatsApp — тексты читаются, медиа как метаданные |

Интерфейс поиска: вкладки **Всё · Фото · Видео · Документы · История**. Фото
показываются сеткой с настоящими превью, видео проигрывается прямо в окне,
тексты открываются с подсветкой слов. Файлы отдаются только те, что уже
проиндексированы (по id из базы), и сервер принимает запросы лишь с localhost.

**Первый вход — регистрация.** При первом открытии приложение просит создать пароль.
Он хранится **хешем** (`pbkdf2_sha256`, 200 000 итераций, случайная соль) — открытого
текста на диске нет. Дальше спрашивается пароль при каждом входе, кнопка «Выйти»
закрывает сессию на сервере. Забыл — `python3 main.py --set-password`.

**Маска.** После регистрации любой НЕВЕРНЫЙ пароль открывает безобидный
архив-подмену (`data/notes.db`), а верный — настоящий. Внешне разницы нет: ни
сообщений об ошибке, ни другого интерфейса.

**С телефона мессенджеры не собираются вообще** (`include_messengers: false` по
умолчанию): пропускаются `Android/`, `Telegram`, `WhatsApp`, `Pictures/MAX`,
`Pictures/VK`, `QwenChat`, кэши `.thumbnails`/`.gs_fs0`, корзины и скриншоты, в имени
которых стоит название мессенджера. Уже собранное убирается командой
`python3 scripts/collect.py prune`.

**Не индексируется никогда:** `.env`, `*.pem`, `*.key`, `id_rsa`, `credentials*`,
`.credentials.yaml`, `auth.json`, файлы с `secret`/`token`/`password` в имени,
а также системные каталоги (`node_modules`, `.venv`, `build`, `snap`, `.ssh`, `.gnupg`).

## Приватность

- База и скачанные файлы лежат в `data/` и закрыты в `.gitignore`.
- Веб-интерфейс слушает `127.0.0.1` — снаружи недоступен.
- Пароль — `web.password` в `config.json` (пусто = без пароля).
- Проект **локальный**: коммитов и пушей на GitHub нет.

## Требования

Python 3.10+ (проверено на 3.12.6), SQLite с FTS5 (в системе есть), `adb` — только
для режима `phone --adb`. Никаких `pip install` не нужно.
