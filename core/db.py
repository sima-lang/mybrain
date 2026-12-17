"""SQLite + FTS5: схема, подключение и запись документов.

Только стандартная библиотека Python. Никаких зависимостей.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone

BASE_DDL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS documents (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    source     TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'text',
    path       TEXT,
    uri        TEXT NOT NULL,
    title      TEXT,
    author     TEXT,
    created_at TEXT,
    indexed_at TEXT,
    size       INTEGER,
    mtime      REAL,
    sha1       TEXT,
    meta       TEXT,
    content    TEXT,
    UNIQUE (source, uri)
);

CREATE INDEX IF NOT EXISTS idx_documents_source  ON documents(source);
CREATE INDEX IF NOT EXISTS idx_documents_created ON documents(created_at);
CREATE INDEX IF NOT EXISTS idx_documents_path    ON documents(path);
"""

FTS_DDL = """
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    content,
    title,
    author,
    path,
    content='documents',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, content, title, author, path)
    VALUES (new.id, new.content, new.title, new.author, new.path);
END;

CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, content, title, author, path)
    VALUES ('delete', old.id, old.content, old.title, old.author, old.path);
END;

CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, content, title, author, path)
    VALUES ('delete', old.id, old.content, old.title, old.author, old.path);
    INSERT INTO documents_fts(rowid, content, title, author, path)
    VALUES (new.id, new.content, new.title, new.author, new.path);
END;
"""

DROP_FTS = """
DROP TRIGGER IF EXISTS documents_ai;
DROP TRIGGER IF EXISTS documents_ad;
DROP TRIGGER IF EXISTS documents_au;
DROP TABLE IF EXISTS documents_fts;
"""

SCHEMA_VERSION = "2"  # 1 -> без пути в поиске, 2 -> путь тоже ищется

FIELDS = (
    "source", "kind", "path", "uri", "title", "author",
    "created_at", "indexed_at", "size", "mtime", "sha1", "meta", "content",
)


def utcnow() -> str:
    """Текущее время в ISO-8601 (UTC)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _harden(path: str, mode: int) -> None:
    """Выставить права, никого не пугая, если не получилось (чужой ФС, read-only)."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def connect(db_path: str) -> sqlite3.Connection:
    """Открыть (и при необходимости создать папку) базу.

    Личный архив: каталог 0700, база 0600 — иначе на общей машине её
    прочитает любой пользователь системы.
    """
    parent = os.path.dirname(os.path.abspath(db_path))
    created_dir = bool(parent) and not os.path.isdir(parent)
    if parent:
        os.makedirs(parent, exist_ok=True)
        if created_dir:
            _harden(parent, 0o700)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    _harden(db_path, 0o600)
    for suffix in ("-wal", "-shm"):
        if os.path.exists(db_path + suffix):
            _harden(db_path + suffix, 0o600)
    return conn


def fts5_available(conn: sqlite3.Connection) -> bool:
    """Есть ли в этой сборке SQLite поддержка FTS5."""
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.__fts_probe USING fts5(x)")
        conn.execute("DROP TABLE temp.__fts_probe")
        return True
    except sqlite3.Error:
        return False


def init(db_path: str) -> sqlite3.Connection:
    """Создать схему и вернуть соединение. Идемпотентно, со миграцией поиска."""
    conn = connect(db_path)
    conn.executescript(BASE_DDL)
    if fts5_available(conn):
        row = conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        old_version = row[0] if row else None
        if old_version and old_version != SCHEMA_VERSION:
            # Схема поиска изменилась (например, добавился путь) — пересобираем индекс.
            conn.executescript(DROP_FTS)
        conn.executescript(FTS_DDL)
        if old_version and old_version != SCHEMA_VERSION:
            conn.execute("INSERT INTO documents_fts(documents_fts) VALUES('rebuild')")
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('fts5', '1')")
    else:
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('fts5', '0')")
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('schema', ?)",
                 (SCHEMA_VERSION,))
    conn.commit()
    _harden(db_path, 0o600)
    for suffix in ("-wal", "-shm"):
        if os.path.exists(db_path + suffix):
            _harden(db_path + suffix, 0o600)
    return conn


def get_state(conn: sqlite3.Connection, source: str, uri: str) -> sqlite3.Row | None:
    """Что уже лежит в базе по этому источнику+uri (для инкрементального сбора)."""
    return conn.execute(
        "SELECT id, kind, sha1, mtime, size, indexed_at FROM documents "
        "WHERE source=? AND uri=?",
        (source, uri),
    ).fetchone()


def upsert(conn: sqlite3.Connection, doc: dict) -> str:
    """Записать документ. Возвращает 'new', 'updated' или 'same'."""
    doc = dict(doc)
    doc["uri"] = str(doc["uri"])
    if isinstance(doc.get("meta"), (dict, list)):
        doc["meta"] = json.dumps(doc["meta"], ensure_ascii=False)
    doc.setdefault("kind", "text")
    doc["indexed_at"] = utcnow()
    # Отпечаток содержимого: без него записи без явного sha1 (история браузера,
    # сообщения Telegram) считались бы изменившимися при каждом сборе.
    if not doc.get("sha1") and doc.get("content"):
        doc["sha1"] = hashlib.sha1(
            str(doc["content"]).encode("utf-8", "replace")
        ).hexdigest()
    for key in FIELDS:
        doc.setdefault(key, None)

    row = conn.execute(
        "SELECT id, sha1 FROM documents WHERE source=? AND uri=?",
        (doc["source"], doc["uri"]),
    ).fetchone()

    if row is not None:
        same = doc.get("sha1") is not None and row["sha1"] == doc["sha1"]
        if same:
            conn.execute(
                "UPDATE documents SET indexed_at=? WHERE id=?",
                (doc["indexed_at"], row["id"]),
            )
            return "same"
        assignments = ", ".join(f"{f}=?" for f in FIELDS if f != "source")
        values = [doc[f] for f in FIELDS if f != "source"]
        values.append(row["id"])
        conn.execute(f"UPDATE documents SET {assignments} WHERE id=?", values)
        return "updated"

    placeholders = ", ".join("?" for _ in FIELDS)
    conn.execute(
        f"INSERT INTO documents ({', '.join(FIELDS)}) VALUES ({placeholders})",
        [doc[f] for f in FIELDS],
    )
    return "new"


def prune_missing(conn: sqlite3.Connection, source: str, log=print) -> int:
    """Удалить из базы записи, чьи файлы больше не существуют (только для файловых источников)."""
    rows = conn.execute(
        "SELECT id, path FROM documents WHERE source=? AND path IS NOT NULL", (source,)
    ).fetchall()
    dead = [r["id"] for r in rows if not os.path.exists(r["path"])]
    for chunk_start in range(0, len(dead), 500):
        chunk = dead[chunk_start:chunk_start + 500]
        conn.executemany("DELETE FROM documents WHERE id=?", [(i,) for i in chunk])
    if dead:
        log(f"  удалено устаревших записей: {len(dead)}")
    return len(dead)


def stats(conn: sqlite3.Connection, db_path: str = "") -> dict:
    """Сводка по базе."""
    out: dict = {
        "total": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
        "by_source": {
            r["source"]: r["n"]
            for r in conn.execute(
                "SELECT source, COUNT(*) AS n FROM documents GROUP BY source ORDER BY n DESC"
            )
        },
        "by_kind": {
            r["kind"]: r["n"]
            for r in conn.execute(
                "SELECT kind, COUNT(*) AS n FROM documents GROUP BY kind ORDER BY n DESC"
            )
        },
        "last_indexed": conn.execute(
            "SELECT MAX(indexed_at) FROM documents"
        ).fetchone()[0],
        "fts5": (conn.execute(
            "SELECT value FROM meta WHERE key='fts5'"
        ).fetchone() or ["?"])[0],
        "db_bytes": os.path.getsize(db_path) if db_path and os.path.exists(db_path) else 0,
    }
    return out
