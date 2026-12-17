"""Источник «файлы ПК»: обход домашних папок."""
from __future__ import annotations

import os

from ..indexer import Counter, index_tree

# Служебные каталоги: их обходить бессмысленно и дорого.
DEFAULT_EXCLUDE_DIRS = [
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache", ".npm", ".cargo",
    ".rustup", ".gradle", ".m2", ".tox", ".idea", ".vscode", "site-packages",
    "dist", "build", ".next", ".nuxt", ".godot", "target", "obj", "bin",
    "snap", ".local", ".var", ".steam", ".wine", "Python-3.12.6",
    ".dsh", ".doppler", ".gnupg", ".ssh", ".mozilla", ".config",
    "trash", "old_version", "не трогать",
]

# Мусор и бэкапы: имена, которые пропускаем.
DEFAULT_EXCLUDE_GLOBS = [
    "*backup*", "*_bak*", "*.bak", "*~", "*.tmp", "*.temp", "*.part", "*.crdownload",
    "*.pyc", "*.pyo", "*.so", "*.o", "*.a",
]

# Архивы и тяжёлые форматы: по умолчанию только пропускаем.
HEAVY_GLOBS = [
    "*.zip", "*.tar", "*.gz", "*.7z", "*.rar", "*.iso", "*.img", "*.vmdk", "*.dmg",
    "*.exe", "*.msi", "*.deb", "*.rpm", "*.apk",
]

# Медиа: по умолчанию только пропускаем (индексировать метаданные — index_media=true).
MEDIA_GLOBS = [
    "*.mp4", "*.mkv", "*.mov", "*.avi", "*.webm", "*.mp3", "*.wav", "*.flac", "*.ogg",
    "*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.bmp", "*.heic", "*.svg", "*.ico",
]

DEFAULT_ROOTS = ["~/Документы", "~/Загрузки", "~/Рабочий стол", "~/Desktop", "~/Documents"]

# Где обычно лежит личная переписка и выгрузки чатов. Такие места в архив
# не попадают: он и без них полезен, а риск утечки от них — максимальный.
DEFAULT_NEVER_INDEX = [
    "deepseek-exports",      # выгрузки чатов
    "/.dsh/sessions",        # расшифровки сессий ассистента
    "telegram desktop",      # папка экспорта Telegram
    "dataexport_",           # экспорт Telegram Desktop
    "whatsapp chat",         # экспорт WhatsApp
    "chat_export",
]


def effective_cfg(cfg: dict, index_media: bool | None = None) -> dict:
    """Собрать настройки обхода: исключения + при необходимости медиа/архивы."""
    cfg = dict(cfg)
    globs = list(cfg.get("exclude_name_globs") or DEFAULT_EXCLUDE_GLOBS)
    globs += HEAVY_GLOBS
    media = cfg.get("index_media", False) if index_media is None else index_media
    if not media:
        globs += MEDIA_GLOBS
    cfg["exclude_name_globs"] = globs
    cfg.setdefault("exclude_dirs", DEFAULT_EXCLUDE_DIRS)
    cfg["exclude_dirs"] = list(dict.fromkeys(list(cfg["exclude_dirs"]) + DEFAULT_EXCLUDE_DIRS))

    # Папку с собственной базой не индексируем: архив не должен собирать сам себя.
    exclude_paths = list(cfg.get("exclude_paths") or [])
    db_file = cfg.get("db") or ""
    if db_file:
        db_dir = os.path.dirname(os.path.abspath(os.path.expanduser(db_file)))
        if db_dir:
            exclude_paths.append(db_dir)
    cfg["exclude_paths"] = list(dict.fromkeys(exclude_paths))
    cfg["never_index"] = list(dict.fromkeys(
        [str(s) for s in (cfg.get("never_index") or [])] + DEFAULT_NEVER_INDEX))
    return cfg


def collect(conn, cfg: dict, roots: list[str] | None = None, force: bool = False,
            log=print, quiet: bool = False) -> dict:
    """Проиндексировать файлы ПК. Возвращает счётчики."""
    roots = roots or cfg.get("roots") or DEFAULT_ROOTS
    work = effective_cfg(cfg)
    counter = Counter()
    for root in roots:
        path = os.path.expanduser(root)
        if not os.path.isdir(path):
            if not quiet:
                log(f"  пропуск (нет каталога): {path}")
            continue
        if not quiet:
            log(f"  обход: {path}")
        index_tree(conn, path, "files", work, counter, force=force, log=log, quiet=quiet)
    return counter.as_dict()
