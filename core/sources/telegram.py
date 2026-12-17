"""Источник «Telegram»: экспорт чатов Telegram Desktop (result.json).

Как получить экспорт — см. ИНСТРУКЦИЯ.md, раздел «Telegram».
Поддерживается как один файл result.json, так и папка с экспортом (в т.ч. chats/*/result.json).
"""
from __future__ import annotations

import json
import os

from ..db import upsert


def _part_text(part) -> str:
    """Собрать текст из части сообщения Telegram (строка или объект)."""
    if isinstance(part, str):
        return part
    if isinstance(part, dict):
        for key in ("text", "href", "title", "name"):
            value = part.get(key)
            if isinstance(value, str):
                return value
            if isinstance(value, list):
                return "".join(_part_text(v) for v in value)
    return ""


def message_text(message: dict) -> str:
    """Текст сообщения: текстовая часть + подпись к медиа."""
    raw = message.get("text", "")
    if isinstance(raw, list):
        text = "".join(_part_text(p) for p in raw)
    else:
        text = str(raw)
    caption = message.get("caption")
    if caption:
        text = f"{text}\n{caption}" if text else str(caption)
    return text.strip()


def export_paths(target: str) -> list[str]:
    """Найти result.json по указанному пути (файл или папка)."""
    target = os.path.expanduser(target)
    if os.path.isfile(target):
        return [target]
    found: list[str] = []
    for dirpath, _dirnames, filenames in os.walk(target):
        if dirpath.count(os.sep) - target.rstrip(os.sep).count(os.sep) > 4:
            continue
        for name in filenames:
            if name.lower() in ("result.json", "messages.json"):
                found.append(os.path.join(dirpath, name))
    return sorted(found)


def collect_file(conn, path: str, limit: int = 0, log=print, quiet: bool = False) -> dict:
    """Проиндексировать один файл экспорта."""
    counts = {"messages": 0, "new": 0, "updated": 0, "same": 0, "skipped": 0}
    size_mb = os.path.getsize(path) / (1024 * 1024)
    if size_mb > 400 and not quiet:
        log(f"  {os.path.basename(path)}: {size_mb:.0f} МБ — большой экспорт, читаю целиком "
            f"(если не хватит памяти, разделите экспорт на части)")

    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError, MemoryError) as exc:
        if not quiet:
            log(f"  не удалось прочитать {path}: {exc}")
        counts["skipped"] += 1
        return counts

    chat_name = data.get("name") or os.path.splitext(os.path.basename(path))[0]
    chat_id = str(data.get("id") or os.path.basename(os.path.dirname(path)) or chat_name)
    messages = data.get("messages") or []

    for message in messages:
        if message.get("type") != "message":
            continue
        text = message_text(message)
        if not text:
            continue
        counts["messages"] += 1
        if limit and counts["messages"] > limit:
            break
        status = upsert(conn, {
            "source": "telegram",
            "kind": "message",
            "path": path,
            "uri": f"tg:{chat_id}:{message.get('id')}",
            "title": chat_name,
            "author": message.get("from"),
            "created_at": message.get("date"),
            "size": len(text),
            "mtime": None,
            "sha1": None,
            "meta": {
                "chat_id": chat_id,
                "chat_type": data.get("type"),
                "message_id": message.get("id"),
                "has_media": bool(message.get("media_type") or message.get("photo")),
                "media_type": message.get("media_type"),
                "reply_to": message.get("reply_to_message_id"),
            },
            "content": text,
        })
        counts[status] = counts.get(status, 0) + 1

    conn.commit()
    if not quiet:
        log(f"  «{chat_name}»: сообщений {counts['new'] + counts['updated'] + counts['same']} "
            f"(новых {counts['new']})")
    return counts


def collect(conn, cfg: dict, target: str, limit: int = 0,
            log=print, quiet: bool = False) -> dict:
    """Проиндексировать экспорт(ы) Telegram из указанного пути."""
    total = {"files": 0, "new": 0, "updated": 0, "same": 0, "messages": 0, "skipped": 0}
    paths = export_paths(target)
    if not paths:
        if not quiet:
            log(f"  result.json не найден в {target}")
        return total
    for path in paths:
        res = collect_file(conn, path, limit=limit, log=log, quiet=quiet)
        total["files"] += 1
        for key in ("new", "updated", "same", "messages", "skipped"):
            total[key] += res.get(key, 0)
    return total
