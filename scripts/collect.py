#!/usr/bin/env python3
"""My Brain — сбор информации в локальную базу.

Примеры:
    python3 scripts/collect.py init
    python3 scripts/collect.py files --roots ~/Документы ~/Загрузки
    python3 scripts/collect.py browser --days 120
    python3 scripts/collect.py tg --export ~/Загрузки/Telegram\\ Desktop/DataExport
    python3 scripts/collect.py phone
    python3 scripts/collect.py all
    python3 scripts/collect.py stats
    python3 scripts/collect.py search "запрос"

Зависимостей нет — только стандартная библиотека Python 3.10+.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import db, search  # noqa: E402  (импорт после правки sys.path)
from core.sources import browser as src_browser  # noqa: E402
from core.sources import files as src_files  # noqa: E402
from core.sources import phone as src_phone  # noqa: E402
from core.sources import telegram as src_telegram  # noqa: E402

DEFAULT_CONFIG = {
    "db": os.path.join(ROOT, "data", "mybrain.db"),
    "max_file_mb": 4,
    "max_files": 200_000,
    "index_media": False,
    "browser_days": 90,
    "browser_limit": 5000,
    "roots": None,
    "telegram_exports": [],
    "phone": {"dest": os.path.join(ROOT, "data", "phone")},
    "web": {"host": "127.0.0.1", "port": 8765, "password": ""},
}


def load_config(path: str | None) -> dict:
    """Прочитать config.json (если есть) поверх значений по умолчанию."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    candidate = path or os.path.join(ROOT, "config.json")
    if not os.path.isfile(candidate):
        return cfg
    try:
        with open(candidate, "r", encoding="utf-8") as fh:
            user_cfg = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"Не удалось прочитать настройки {candidate}: {exc}\n"
            f"Проверь, что это корректный JSON (образец: config.example.json)."
        )
    if not isinstance(user_cfg, dict):
        raise SystemExit(f"Настройки {candidate} должны быть объектом JSON.")
    for key, value in user_cfg.items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(value)
        else:
            cfg[key] = value
    return cfg


def db_path(cfg: dict, override: str | None) -> str:
    """Путь к базе: ключ --db, переменная MYBRAIN_DB или config.json.

    Относительный путь считается от корня проекта, а не от текущего каталога.
    """
    path = os.path.expanduser(override or os.environ.get("MYBRAIN_DB") or cfg["db"])
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    return os.path.abspath(path)


def sink_of(args):
    """Куда писать внутренние сообщения источников.

    В тихом режиме (автосбор) — никуда: в логи не должны попадать пути,
    имена файлов и прочее личное.
    """
    return (lambda *a, **k: None) if getattr(args, "quiet", False) else print


def detail(args, text: str) -> None:
    """Служебная строка: в тихом режиме не печатается."""
    if not getattr(args, "quiet", False):
        print(text)


def decoy_path(cfg: dict, args) -> str:
    """Путь к базе-маске (безобидный архив для неверного пароля)."""
    rel = os.path.expanduser(getattr(args, "decoy_db", None)
                             or cfg.get("decoy_db") or "data/notes.db")
    if not os.path.isabs(rel):
        rel = os.path.join(ROOT, rel)
    return os.path.abspath(rel)


def human(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def print_counts(name: str, res: dict) -> None:
    parts = []
    if isinstance(res, dict):
        for key in ("new", "updated", "same", "skipped", "errors", "messages", "files",
                    "mounts", "profiles"):
            if key in res and isinstance(res[key], (int, float)):
                parts.append(f"{key}={res[key]}")
        for key, value in res.items():
            if isinstance(value, dict):
                sub = ", ".join(f"{k}={v}" for k, v in value.items() if isinstance(v, int))
                if sub:
                    parts.append(f"{key}({sub})")
    print(f"{name}: " + (", ".join(parts) if parts else "нет данных"))


def cmd_init(args, cfg) -> int:
    path = db_path(cfg, args.db)
    conn = db.init(path)
    fts = conn.execute("SELECT value FROM meta WHERE key='fts5'").fetchone()[0]
    print(f"База готова: {path}")
    print(f"FTS5 (поиск по словам): {'да' if fts == '1' else 'НЕТ — будет поиск по подстроке'}")
    conn.close()
    return 0


def cmd_files(args, cfg) -> int:
    conn = db.init(db_path(cfg, args.db))
    roots = args.roots or cfg.get("roots")
    if roots:
        cfg = dict(cfg, roots=roots)
    started = time.time()
    detail(args, "Источник: файлы ПК")
    res = src_files.collect(conn, cfg, force=args.force,
                            log=sink_of(args), quiet=args.quiet)
    print_counts("Итог", res)
    if args.prune:
        print("Чистка: убираю записи об удалённых файлах")
        db.prune_missing(conn, "files")
    print(f"Время: {time.time() - started:.1f} с")
    conn.close()
    return 0


def cmd_browser(args, cfg) -> int:
    conn = db.init(db_path(cfg, args.db))
    detail(args, "Источник: история браузера")
    res = src_browser.collect(conn, cfg, days=args.days, limit=args.limit,
                              log=sink_of(args), quiet=args.quiet)
    print_counts("Firefox", res.get("firefox", {}))
    print_counts("Chromium-семейство", res.get("chromium", {}))
    conn.close()
    return 0


def cmd_telegram(args, cfg) -> int:
    conn = db.init(db_path(cfg, args.db))
    targets = [args.export] if args.export else list(cfg.get("telegram_exports") or [])
    if not targets:
        print("Укажи путь к экспорту: --export <папка или result.json>")
        print("Либо добавь его в config.json -> telegram_exports")
        return 2
    total = {"new": 0, "updated": 0, "same": 0, "messages": 0, "files": 0}
    for target in targets:
        detail(args, f"Источник: Telegram — {os.path.expanduser(target)}")
        res = src_telegram.collect(conn, cfg, target, limit=args.limit,
                                   log=sink_of(args), quiet=args.quiet)
        for key in total:
            total[key] += res.get(key, 0)
    print_counts("Итог", total)
    conn.close()
    return 0


def cmd_phone(args, cfg) -> int:
    conn = db.init(db_path(cfg, args.db))
    detail(args, "Источник: телефон")
    target = args.mount
    if args.adb:
        dest = cfg.get("phone", {}).get("dest", "data/phone")
        try:
            target = src_phone.adb_pull(dest=dest)
        except RuntimeError as exc:
            print(f"  {exc}")
            conn.close()
            return 2
        print(f"  скачано в {target}")
    res = src_phone.collect(conn, cfg, mount=target, force=args.force,
                            log=sink_of(args), quiet=args.quiet)
    print_counts("Итог", res)
    conn.close()
    return 0


def cmd_prune(args, cfg) -> int:
    conn = db.init(db_path(cfg, args.db))
    print("Чистка: убираю из базы медиа мессенджеров и кэши")
    removed = src_phone.prune_forbidden(conn, "phone")
    print_counts("Итог", {"removed": removed})
    conn.close()
    return 0


def _run_browser(conn, cfg, args) -> None:
    res = src_browser.collect(conn, cfg, log=sink_of(args), quiet=args.quiet)
    print_counts("Firefox", res.get("firefox", {}))
    print_counts("Chromium", res.get("chromium", {}))


def _run_telegram(conn, cfg, args) -> None:
    targets = cfg.get("telegram_exports") or []
    if not targets:
        print("  (не настроены — см. ИНСТРУКЦИЯ.md, раздел Telegram)")
        return
    for target in targets:
        print_counts("Итог", src_telegram.collect(conn, cfg, target,
                                                  log=sink_of(args), quiet=args.quiet))


def cmd_all(args, cfg) -> int:
    """Полный прогон: падение одного источника не мешает остальным."""
    conn = db.init(db_path(cfg, args.db))
    started = time.time()
    failures: list[str] = []

    def run(title: str, func) -> None:
        detail(args, title)
        try:
            func()
        except Exception as exc:  # noqa: BLE001 — один источник не должен ломать прогон
            failures.append(f"{title.strip('= ')}: {exc}")
            print(f"  ОШИБКА: {exc}")

    run("=== 1/4 Файлы ПК ===", lambda: print_counts(
        "Итог", src_files.collect(conn, cfg, force=args.force,
                                  log=sink_of(args), quiet=args.quiet)))
    run("=== 2/4 История браузера ===", lambda: _run_browser(conn, cfg, args))
    run("=== 3/4 Телефон ===", lambda: print_counts(
        "Итог", src_phone.collect(conn, cfg, log=sink_of(args), quiet=args.quiet)))
    run("=== 4/4 Telegram-экспорты из config.json ===", lambda: _run_telegram(conn, cfg, args))

    print(f"\nВсего за прогон: {time.time() - started:.1f} с")
    print(json.dumps(db.stats(conn, db_path(cfg, args.db)), ensure_ascii=False, indent=2))
    if failures:
        print("Не всё прошло гладко:")
        for line in failures:
            print(f"  - {line}")
    conn.close()
    return 1 if failures else 0


def cmd_watch(args, cfg) -> int:
    """Автосбор: собирать по кругу без участия человека."""
    interval = max(60, int(args.interval))
    only_once = bool(getattr(args, "once", False))
    print(f"My Brain: автосбор каждые {interval} с" + (" (один цикл)" if only_once else
          " — Ctrl+C чтобы остановить"))
    cycle = 0
    try:
        while True:
            cycle += 1
            started = time.time()
            print(f"[{time.strftime('%H:%M:%S')}] цикл {cycle}")
            cmd_all(args, cfg)
            print(f"[{time.strftime('%H:%M:%S')}] цикл {cycle} закончен "
                  f"за {time.time() - started:.1f} с")
            if only_once:
                return 0
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nАвтосбор остановлен.")
        return 0


def cmd_doctor(args, cfg) -> int:
    """Самопроверка: не компрометирует ли архив пользователя."""
    from core import privacy
    path = db_path(cfg, args.db)
    if args.fix:
        changed = privacy.fix(path, cfg, ROOT)
        print("Исправление прав:")
        for line in changed or ["  нечего исправлять — уже в порядке"]:
            print(f"  {line}")
        print()
    findings = privacy.audit(path, cfg, ROOT)
    marks = {privacy.OK: "  ОК  ", privacy.WARN: " ВНИМ ", privacy.FAIL: "ПРОВАЛ"}
    fails = warns = 0
    for item in findings:
        print(f"[{marks[item['level']]}] {item['title']}")
        if item["detail"]:
            print(f"          {item['detail']}")
        fails += item["level"] == privacy.FAIL
        warns += item["level"] == privacy.WARN
    print(f"\nПроблем: {fails}, предупреждений: {warns}")
    if fails:
        print("Смотри строки «ПРОВАЛ» выше; часть лечится ключом --fix.")
    else:
        print("Критичных проблем нет: архив не компрометирует пользователя.")
    return 1 if fails else 0


def _config_path(args) -> str:
    return getattr(args, "config", None) or os.path.join(ROOT, "config.json")


def _remember_never_index(args, patterns: list[str]) -> list[str]:
    """Дописать подстроки в config.json -> never_index (чтобы не вернулись)."""
    path = _config_path(args)
    cfg = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    known = list(cfg.get("never_index") or [])
    added = [p for p in patterns if p not in known]
    if added:
        cfg["never_index"] = known + added
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return added


def cmd_decoy(args, cfg) -> int:
    """Создать или пересобрать маску — то, что открывается по неверному паролю."""
    from core import decoy
    path = decoy_path(cfg, args)
    if os.path.exists(path) and not args.rebuild:
        counts = _mask_counts(path)
        print(f"Маска уже есть: {path} ({counts} записей)")
        print("Пересобрать заново: collect.py decoy --rebuild")
        return 0
    decoy.build(path, quiet=args.quiet)
    print(f"Маска: {path}")
    print("Открывается любым НЕВЕРНЫМ паролем; верный пароль открывает настоящий архив.")
    return 0


def _mask_counts(path: str) -> int:
    try:
        conn = db.connect(path)
        total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        conn.close()
        return total
    except Exception:  # noqa: BLE001 — база-маска могла быть повреждена
        return 0


def cmd_purge(args, cfg) -> int:
    """Убрать из архива то, чего в нём быть не должно (переписка, выгрузки чатов)."""
    if not args.pattern:
        print("Укажи, что убрать: --pattern <подстрока> (можно несколько раз)")
        print("Например:  --pattern deepseek-exports --add")
        return 2
    path = db_path(cfg, args.db)
    conn = db.init(path)
    removed_docs = removed_bytes = 0
    for pattern in args.pattern:
        rows = conn.execute(
            "SELECT id, path, length(content) AS n FROM documents "
            "WHERE path LIKE ? OR uri LIKE ?",
            (f"%{pattern}%", f"%{pattern}%")).fetchall()
        doc_bytes = sum(r["n"] or 0 for r in rows)
        if rows and not args.dry_run:
            ids = [(r["id"],) for r in rows]
            for start in range(0, len(ids), 500):
                conn.executemany("DELETE FROM documents WHERE id=?", ids[start:start + 500])
        removed_docs += len(rows)
        removed_bytes += doc_bytes
        print(f"  {pattern}: {len(rows)} документов, {doc_bytes / 1048576:.1f} МБ текста")
    if args.dry_run:
        print(f"\nСухой прогон: удалилось бы {removed_docs} документов.")
        conn.close()
        return 0

    conn.commit()
    # VACUUM переписывает файл заново: текст удалённых записей не остаётся
    # в свободных страницах базы (на SSD это не гарантия, но лучше, чем ничего).
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("VACUUM")
    conn.close()
    print(f"\nУдалено документов: {removed_docs}")
    if args.add:
        added = _remember_never_index(args, args.pattern)
        if added:
            print("Добавлено в config.json -> never_index: " + ", ".join(added))
        else:
            print("Эти правила уже были в never_index.")
    else:
        print("Подсказка: с ключом --add подстроки запомнятся и больше не вернутся.")
    return 0


def _overwrite(path: str) -> None:
    """Затереть содержимое файла перед удалением (лучшее, что можно сделать)."""
    try:
        size = os.path.getsize(path)
        with open(path, "r+b") as fh:
            chunk = b"\0" * (1024 * 1024)
            written = 0
            while written < size:
                fh.write(chunk[: min(len(chunk), size - written)])
                written += len(chunk)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        pass


def _is_mask(name: str, mask_name: str) -> bool:
    """Это файл маски (или её WAL/SHM)?"""
    return bool(mask_name) and (name == mask_name or name.startswith(mask_name + "-"))


def _wipe_path(path: str, mask_name: str, keep_mask: bool) -> tuple[int, int]:
    """Удалить файл или каталог. Возвращает (файлов, байт)."""
    files = size = 0
    if os.path.isdir(path):
        for name in sorted(os.listdir(path)):
            if keep_mask and _is_mask(name, mask_name):
                continue
            f, s = _wipe_path(os.path.join(path, name), mask_name, keep_mask)
            files += f
            size += s
        try:
            os.rmdir(path)
        except OSError:
            pass
        return files, size
    if keep_mask and _is_mask(os.path.basename(path), mask_name):
        return 0, 0
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    _overwrite(path)
    try:
        os.unlink(path)
        files = 1
    except OSError:
        size = 0
    return files, size


def cmd_wipe(args, cfg) -> int:
    """Стереть собранный архив. Исходные файлы не трогаются."""
    path = db_path(cfg, args.db)
    data_dir = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(data_dir):
        print("Собирать было нечего: каталога с архивом нет.")
        return 0

    mask_name = os.path.basename(decoy_path(cfg, args))
    keep_mask = not args.all
    names = sorted(os.listdir(data_dir))
    doomed = [n for n in names if not (keep_mask and _is_mask(n, mask_name))]
    total = 0
    for name in doomed:
        full = os.path.join(data_dir, name)
        if os.path.isdir(full):
            for dirpath, _d, files in os.walk(full):
                total += sum(os.path.getsize(os.path.join(dirpath, f)) for f in files
                             if not (keep_mask and _is_mask(f, mask_name)))
        else:
            total += os.path.getsize(full)

    print(f"Будет удалено из {data_dir}:")
    for name in doomed:
        print(f"  {name}")
    if keep_mask:
        left = [n for n in names if _is_mask(n, mask_name)]
        print("Останется (маска): " + (", ".join(left) if left else "ничего"))
    print(f"Всего: {total / 1048576:.1f} МБ")
    print("Исходные файлы (документы, фото, история) не трогаются — "
          "удаляется только собранная копия.")

    if args.dry_run:
        print("\nСухой прогон: ничего не удалено.")
        return 0
    if not args.yes:
        answer = input("Введи WIPE для подтверждения: ").strip()
        if answer != "WIPE":
            print("Отменено.")
            return 1

    files = size = 0
    for name in doomed:
        f, s = _wipe_path(os.path.join(data_dir, name), mask_name, keep_mask)
        files += f
        size += s
    os.makedirs(data_dir, exist_ok=True)
    try:
        os.chmod(data_dir, 0o700)
    except OSError:
        pass
    print(f"\nУдалено файлов: {files} ({size / 1048576:.1f} МБ).")
    print("На SSD затирание не даёт гарантии — надёжно только шифрование диска.")
    return 0


def cmd_stats(args, cfg) -> int:
    path = db_path(cfg, args.db)
    conn = db.init(path)
    data = db.stats(conn, path)
    data["db_bytes_human"] = f"{data['db_bytes'] / 1024 / 1024:.1f} МБ"
    print(json.dumps(data, ensure_ascii=False, indent=2))
    conn.close()
    return 0


def cmd_search(args, cfg) -> int:
    conn = db.init(db_path(cfg, args.db))
    rows = search.search(conn, " ".join(args.query), limit=args.limit,
                         source=args.source, kind=args.kind)
    if not rows:
        print("Ничего не найдено.")
        conn.close()
        return 1
    for i, row in enumerate(rows, 1):
        snippet = (row.get("snippet") or "").replace("\n", " ")[:220]
        print(f"\n{i}. {row.get('title') or '(без названия)'}  [{row['source']}/{row['kind']}]")
        if row.get("created_at"):
            print(f"   дата: {row['created_at']}")
        if row.get("path"):
            print(f"   путь: {row['path']}")
        if snippet:
            print(f"   … {snippet}")
    print(f"\nНайдено: {len(rows)}")
    conn.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    # default=SUPPRESS: иначе подкоманда затирает --db/--config, указанные до неё.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=argparse.SUPPRESS,
                        help="путь к базе (по умолчанию data/mybrain.db)")
    common.add_argument("--config", default=argparse.SUPPRESS,
                        help="путь к config.json")
    common.add_argument("--quiet", action="store_true", default=argparse.SUPPRESS,
                        help="не печатать пути и прогресс (режим автосбора)")

    parser = argparse.ArgumentParser(
        description="My Brain — локальный сбор личной информации (без облака и без GitHub)",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", parents=[common], help="создать базу")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("files", parents=[common], help="проиндексировать файлы ПК")
    p.add_argument("--roots", nargs="*", help="каталоги для обхода")
    p.add_argument("--force", action="store_true", help="перечитать всё, игнорируя кэш mtime")
    p.add_argument("--prune", action="store_true",
                   help="удалить из базы записи об уже удалённых файлах")
    p.set_defaults(func=cmd_files)

    p = sub.add_parser("browser", parents=[common], help="проиндексировать историю браузеров")
    p.add_argument("--days", type=int, help="за сколько дней (по умолчанию 90)")
    p.add_argument("--limit", type=int, help="максимум записей на профиль")
    p.set_defaults(func=cmd_browser)

    p = sub.add_parser("tg", parents=[common], aliases=["telegram"], help="экспорт Telegram")
    p.add_argument("--export", help="папка экспорта или result.json")
    p.add_argument("--limit", type=int, default=0, help="максимум сообщений на чат (0 = все)")
    p.set_defaults(func=cmd_telegram)

    p = sub.add_parser("phone", parents=[common], help="проиндексировать телефон")
    p.add_argument("--mount", help="точка монтирования (по умолчанию ищется сама)")
    p.add_argument("--adb", action="store_true", help="сначала скачать папки через adb pull")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_phone)

    p = sub.add_parser("all", parents=[common], help="файлы + браузер + телефон + Telegram")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_all)

    p = sub.add_parser("prune", parents=[common],
                       help="убрать из базы медиа мессенджеров и кэши телефона")
    p.set_defaults(func=cmd_prune)

    p = sub.add_parser("watch", parents=[common], help="автосбор по кругу (для systemd/терминала)")
    p.add_argument("--interval", type=int, default=900, help="пауза между циклами, с")
    p.add_argument("--once", action="store_true", help="сделать один цикл и выйти")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("decoy", parents=[common],
                       help="создать/пересобрать маску (безобидный архив)")
    p.add_argument("--rebuild", action="store_true", help="пересобрать заново")
    p.add_argument("--decoy-db", help="путь к базе-маске")
    p.set_defaults(func=cmd_decoy)

    p = sub.add_parser("purge", parents=[common],
                       help="убрать из архива лишнее (переписку, выгрузки чатов)")
    p.add_argument("--pattern", action="append",
                   help="подстрока пути/uri (можно несколько раз)")
    p.add_argument("--add", action="store_true",
                   help="запомнить подстроки в config.json -> never_index")
    p.add_argument("--dry-run", action="store_true", help="только показать")
    p.set_defaults(func=cmd_purge)

    p = sub.add_parser("wipe", parents=[common],
                       help="стереть собранный архив (маску по умолчанию оставляет)")
    p.add_argument("--yes", action="store_true", help="без запроса подтверждения")
    p.add_argument("--all", action="store_true", help="удалить и маску тоже")
    p.add_argument("--dry-run", action="store_true", help="только показать")
    p.add_argument("--decoy-db", help="путь к базе-маске (её сохраняем)")
    p.set_defaults(func=cmd_wipe)

    p = sub.add_parser("doctor", parents=[common],
                       help="самопроверка приватности (права, секреты, сеть, git)")
    p.add_argument("--fix", action="store_true", help="исправить права доступа")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("stats", parents=[common], help="что уже собрано")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("search", parents=[common], help="поиск по базе")
    p.add_argument("query", nargs="+", help="поисковый запрос")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--source", help="files | browser | telegram | phone")
    p.add_argument("--kind", help="text | message | history | photo | video")
    p.set_defaults(func=cmd_search)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    # Значения могли быть указаны и до подкоманды, и после неё.
    args.db = getattr(args, "db", None)
    args.config = getattr(args, "config", None)
    args.quiet = getattr(args, "quiet", False)
    cfg = load_config(args.config)
    try:
        return args.func(args, cfg)
    except KeyboardInterrupt:
        print("\nПрервано пользователем.")
        return 130
    except BrokenPipeError:
        # Вывод перенаправили в head/grep -q: канал закрылся, работа уже сохранена.
        try:
            sys.stdout.close()
        except OSError:
            pass
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
