"""Индексатор: общий конвейер «источник -> документ -> база»."""
from __future__ import annotations

import os
import time

from . import db
from .extract import extract


class Counter:
    """Счётчики прогона."""

    def __init__(self) -> None:
        self.new = 0
        self.updated = 0
        self.same = 0
        self.skipped = 0
        self.errors = 0

    def add(self, status: str) -> None:
        if status == "new":
            self.new += 1
        elif status == "updated":
            self.updated += 1
        elif status == "same":
            self.same += 1

    def as_dict(self) -> dict:
        return {
            "new": self.new, "updated": self.updated, "same": self.same,
            "skipped": self.skipped, "errors": self.errors,
        }


def index_file(conn, path: str, source: str, cfg: dict, counter: Counter,
               force: bool = False, limit_mb: float | None = None,
               log=print, quiet: bool = False) -> bool:
    """Проиндексировать один файл. True — если записан/обновлён."""
    try:
        st = os.stat(path)
    except OSError:
        counter.skipped += 1
        return False

    if limit_mb is None:
        limit_mb = float(cfg.get("max_file_mb", 4))

    uri = f"file:{path}"
    if not force:
        state = db.get_state(conn, source, uri)
        if state and state["mtime"] == st.st_mtime and state["size"] == st.st_size:
            # Файл не менялся. Исключение: раньше он не влезал в лимит размера,
            # а теперь влезает — тогда перечитываем, чтобы не остался «binary».
            too_big_before = state["kind"] == "binary" and st.st_size > limit_mb * 1024 * 1024
            if not too_big_before:
                counter.same += 1
                return False

    doc = extract(path, source=source, max_file_mb=limit_mb)
    if doc is None:
        counter.skipped += 1
        return False

    try:
        status = db.upsert(conn, doc)
    except Exception as exc:  # noqa: BLE001 — сбор не должен падать из-за одного файла
        counter.errors += 1
        if not quiet:
            log(f"  ошибка записи {path}: {exc}")
        return False
    counter.add(status)
    return status != "same"


def index_tree(conn, root: str, source: str, cfg: dict, counter: Counter,
               force: bool = False, log=print, quiet: bool = False) -> None:
    """Обойти дерево каталогов и проиндексировать всё подходящее.

    Коммит делается каждые 500 файлов, раз в 5 секунд и обязательно в конце —
    даже если обход прерван лимитом или ошибкой. Иначе уже собранное теряется.
    """
    exclude_dirs = set(cfg.get("exclude_dirs", []))
    exclude_names = cfg.get("exclude_name_globs", [])
    exclude_paths = [
        os.path.abspath(os.path.expanduser(p))
        for p in cfg.get("exclude_paths", []) if p
    ]
    # «Никогда не индексировать»: подстроки в полном пути. Так в архив не попадают
    # выгрузки чатов, сессии ассистентов и прочие места, где лежит переписка.
    never_index = [str(s).lower() for s in cfg.get("never_index", []) if s]
    max_files = int(cfg.get("max_files", 200_000))
    limit_mb = float(cfg.get("max_file_mb", 4))
    seen = 0
    started = time.time()
    last_commit = time.time()

    try:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            # Свои же данные (база, логи, копии с телефона) не индексируем.
            if any(dirpath == p or dirpath.startswith(p + os.sep) for p in exclude_paths):
                dirnames[:] = []
                continue
            low_dir = dirpath.lower()
            if never_index and any(s in low_dir for s in never_index):
                dirnames[:] = []
                continue
            dirnames[:] = [
                d for d in dirnames
                if d not in exclude_dirs and not _matches_any(d, exclude_names)
            ]
            for name in filenames:
                if _matches_any(name, exclude_names):
                    counter.skipped += 1
                    continue
                if never_index and any(s in name.lower() for s in never_index):
                    counter.skipped += 1
                    continue
                seen += 1
                if seen > max_files:
                    if not quiet:
                        log(f"  достигнут лимит max_files={max_files}, остановка обхода")
                    return
                index_file(conn, os.path.join(dirpath, name), source, cfg,
                           counter, force=force, limit_mb=limit_mb, log=log, quiet=quiet)
                if seen % 500 == 0 or time.time() - last_commit > 5:
                    conn.commit()
                    last_commit = time.time()
                if not quiet and seen % 500 == 0:
                    rate = seen / max(time.time() - started, 0.001)
                    log(f"  ... {seen} файлов, {rate:.0f} файл/с, новых {counter.new}")
    finally:
        conn.commit()


def _matches_any(name: str, patterns: list[str]) -> bool:
    """Простое сопоставление имени с шаблонами вида '*backup*' (без fnmatch-зависимостей)."""
    low = name.lower()
    for pattern in patterns:
        p = pattern.lower().strip("*")
        if p and p in low:
            return True
    return False
