#!/usr/bin/env python3
"""My Brain — отчёт: что уже собрано.

Запуск:
    python3 scripts/report.py
    python3 scripts/report.py --top 15
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import db  # noqa: E402  (импорт после правки sys.path)  # noqa: E402


def q(conn, sql, params=()):
    return conn.execute(sql, params).fetchall()


def section(title: str) -> None:
    print(f"\n{'─' * 62}\n{title}\n{'─' * 62}")


def human(n) -> str:
    return f"{n:,}".replace(",", " ") if isinstance(n, int) else str(n)


def top_by(conn, expr: str, where: str = "1=1", limit: int = 10):
    return q(conn, f"SELECT {expr} AS key, COUNT(*) AS n FROM documents "
                   f"WHERE {where} GROUP BY key ORDER BY n DESC LIMIT ?", (limit,))


def folder_of(path: str | None, depth: int = 2) -> str:
    if not path:
        return "(без файла)"
    parts = path.split(os.sep)
    return os.sep.join(parts[:depth + 2]) or path


def phone_folder(path: str | None) -> str:
    """Папка на телефоне, без служебного префикса MTP-монтирования."""
    if not path:
        return "(без файла)"
    rel = None
    marker = "Внутреннее хранилище"
    if marker in path:
        rel = path.split(marker, 1)[1].lstrip(os.sep)
    else:
        parts = path.split(os.sep)
        for i, part in enumerate(parts):
            if part.startswith(("mtp:host=", "gphoto2:")):
                rel = os.sep.join(parts[i + 1:])
                break
    if rel is None:
        return folder_of(path)
    folder = os.path.dirname(rel)
    return "телефон:/" + (folder or "(корень)")


def folder_for(source: str, path: str | None) -> str:
    return phone_folder(path) if source == "phone" else folder_of(path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Отчёт My Brain")
    ap.add_argument("--db")
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args()

    cfg_path = os.path.join(ROOT, "config.json")
    db_rel = os.path.join(ROOT, "data", "mybrain.db")
    if os.path.isfile(cfg_path):
        with open(cfg_path, encoding="utf-8") as fh:
            db_rel = os.path.join(ROOT, json.load(fh).get("db", "data/mybrain.db"))
    path = os.path.abspath(os.path.expanduser(args.db or os.environ.get("MYBRAIN_DB") or db_rel))
    if not os.path.exists(path):
        print(f"Базы нет: {path}\nСначала: python3 scripts/collect.py init")
        return 1

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    top = args.top
    st = db.stats(conn, path)

    print("╔" + "═" * 60 + "╗")
    print("║  My Brain — что собрано" + " " * 36 + "║")
    print("╚" + "═" * 60 + "╝")
    print(f"База:        {path}")
    print(f"Размер:      {st['db_bytes'] / 1024 / 1024:.1f} МБ")
    print(f"Документов:  {human(st['total'])}")
    print(f"FTS5:        {'да' if st['fts5'] == '1' else 'нет (поиск по подстроке)'}")
    print(f"Обновлено:   {st['last_indexed'] or '—'}")
    print("По источникам: " + (" · ".join(f"{k}: {human(v)}"
                                          for k, v in st["by_source"].items()) or "пусто"))
    print("По типам:      " + (" · ".join(f"{k}: {human(v)}"
                                          for k, v in st["by_kind"].items()) or "пусто"))

    # ---------------------------------------------------------------- фото/видео
    media = q(conn, "SELECT COUNT(*) n, MIN(created_at) lo, MAX(created_at) hi "
                    "FROM documents WHERE kind IN ('photo','video')")[0]
    section(f"ФОТО и ВИДЕО — {human(media['n'])}")
    if media["n"]:
        print(f"Диапазон дат: {(media['lo'] or '—')[:10]} … {(media['hi'] or '—')[:10]}")
        print("По годам:  " + " · ".join(
            f"{r['key']}: {human(r['n'])}" for r in q(
                conn, "SELECT substr(created_at,1,4) key, COUNT(*) n FROM documents "
                      "WHERE kind IN ('photo','video') GROUP BY key ORDER BY key DESC LIMIT 8")))
        print("Расширения: " + " · ".join(
            f"{r['key'] or '—'}: {human(r['n'])}" for r in q(
                conn, "SELECT json_extract(meta,'$.ext') key, COUNT(*) n FROM documents "
                      "WHERE kind IN ('photo','video') GROUP BY key ORDER BY n DESC LIMIT 10")))
        print(f"\nТоп папок (по {top}):")
        rows = q(conn, "SELECT source, path FROM documents WHERE kind IN ('photo','video')")
        counter = Counter(folder_for(r["source"], r["path"]) for r in rows)
        for folder, n in counter.most_common(top):
            print(f"  {human(n):>7}  {folder}")
        by_source = q(conn, "SELECT source, COUNT(*) n FROM documents "
                            "WHERE kind IN ('photo','video') GROUP BY source ORDER BY n DESC")
        print("Источник медиа: " + " · ".join(f"{r['source']}: {human(r['n'])}" for r in by_source))

    # ------------------------------------------------------------------ тексты
    texts = q(conn, "SELECT COUNT(*) n FROM documents "
                    "WHERE kind IN ('text','document','binary')")[0]["n"]
    section(f"ТЕКСТЫ и ДОКУМЕНТЫ — {human(texts)}")
    if texts:
        print("Расширения: " + " · ".join(
            f"{r['key'] or '—'}: {human(r['n'])}" for r in q(
                conn, "SELECT json_extract(meta,'$.ext') key, COUNT(*) n FROM documents "
                      "WHERE kind IN ('text','document','binary') "
                      "GROUP BY key ORDER BY n DESC LIMIT 10")))
        print(f"\nТоп папок (по {top}):")
        rows = q(conn, "SELECT source, path FROM documents "
                       "WHERE kind IN ('text','document','binary')")
        counter = Counter(folder_for(r["source"], r["path"]) for r in rows)
        for folder, n in counter.most_common(top):
            print(f"  {human(n):>7}  {folder}")
        print("\nКрупнейшие документы:")
        for r in q(conn, "SELECT title, size, path FROM documents "
                         "WHERE kind IN ('text','document') AND size IS NOT NULL "
                         "ORDER BY size DESC LIMIT 5"):
            print(f"  {human(r['size']):>9}  {r['title']}  — {folder_of(r['path'])}")

    # ----------------------------------------------------------------- телефон
    phone = q(conn, "SELECT kind, COUNT(*) n FROM documents WHERE source='phone' "
                    "GROUP BY kind ORDER BY n DESC")
    section("ТЕЛЕФОН")
    if phone:
        print("По типам: " + " · ".join(f"{r['kind']}: {human(r['n'])}" for r in phone))
        lo, hi = q(conn, "SELECT MIN(created_at) lo, MAX(created_at) hi FROM documents "
                         "WHERE source='phone'")[0]
        print(f"Диапазон дат: {(lo or '—')[:10]} … {(hi or '—')[:10]}")
        print("По папкам:")
        rows = q(conn, "SELECT path FROM documents WHERE source='phone'")
        for folder, n in Counter(phone_folder(r["path"]) for r in rows).most_common(top):
            print(f"  {human(n):>7}  {folder}")
        print("\nПримеры (10):")
        for r in q(conn, "SELECT title, kind, created_at FROM documents WHERE source='phone' "
                         "ORDER BY RANDOM() LIMIT 10"):
            print(f"  [{r['kind']:<7}] {(r['created_at'] or '')[:10]}  {r['title']}")
    else:
        print("Ничего не собрано (телефон не был подключён или сбор не запускался).")

    # ---------------------------------------------------------------- браузер
    hist = q(conn, "SELECT COUNT(*) n FROM documents WHERE kind='history'")[0]["n"]
    section(f"ИСТОРИЯ БРАУЗЕРА — {human(hist)}")
    if hist:
        try:
            rows = q(conn, "SELECT json_extract(meta,'$.url') url FROM documents "
                           "WHERE kind='history'")
            hosts = Counter()
            for r in rows:
                url = r["url"] or ""
                host = url.split("//")[-1].split("/")[0] if "//" in url else url.split("/")[0]
                if host:
                    hosts[host] += 1
            print("Топ сайтов: " + " · ".join(
                f"{h}: {human(n)}" for h, n in hosts.most_common(top)))
        except sqlite3.Error:
            print("(не удалось разобрать URL)")

    print("\nПоиск: python3 scripts/collect.py search \"слово\"  "
          "или  python3 main.py  →  http://127.0.0.1:8765\n")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
