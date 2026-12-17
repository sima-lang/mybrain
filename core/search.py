"""Поиск: FTS5 (по словам) с откатом на LIKE."""
from __future__ import annotations

import re
import sqlite3

WORD_RE = re.compile(r"[\w]+", re.UNICODE)


def tokens(query: str) -> list[str]:
    """Разбить запрос на слова (кириллица и латиница)."""
    return [t for t in WORD_RE.findall(query or "") if t]


def build_match(query: str, prefix: bool = True) -> str:
    """Собрать безопасный FTS5-запрос: каждое слово в кавычках, последнее — с *."""
    words = tokens(query)
    if not words:
        return ""
    parts = [f'"{w}"' for w in words[:-1]]
    parts.append(f'"{words[-1]}"*' if prefix else f'"{words[-1]}"')
    return " ".join(parts)


def _rows_to_dicts(rows) -> list[dict]:
    """Преобразовать строки SQL в словари (длинное содержимое не тащим в выдачу)."""
    out = []
    for row in rows:
        item = dict(row)
        content = item.get("content")
        if content and len(content) > 4000:
            item = {k: v for k, v in item.items() if k != "content"}
        if not (item.get("snippet") or "").strip():
            # Для фото/документов текста нет — показываем название и путь.
            parts = [item.get("title") or "", item.get("path") or ""]
            item["snippet"] = " — ".join(p for p in parts if p)
        out.append(item)
    return out


def latest(conn: sqlite3.Connection, limit: int = 30, source: str | None = None,
           kind: str | None = None) -> list[dict]:
    """Свежие записи без поискового запроса — для вкладок «Фото», «Видео» и т.п."""
    filters, params = [], []
    if source:
        filters.append("source = ?")
        params.append(source)
    if kind:
        filters.append("kind = ?")
        params.append(kind)
    where = (" WHERE " + " AND ".join(filters)) if filters else ""
    sql = ("SELECT id, source, kind, path, uri, title, author, created_at, size, "
           "NULL AS snippet, NULL AS score, NULL AS content FROM documents"
           f"{where} ORDER BY created_at DESC LIMIT ?")
    return _rows_to_dicts(conn.execute(sql, [*params, limit]).fetchall())


def search(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 20,
    source: str | None = None,
    kind: str | None = None,
    snippet_chars: int = 240,
) -> list[dict]:
    """Найти документы. Возвращает список словарей со сниппетом.

    Пустой запрос — не ошибка: показываем свежие записи (это вид по умолчанию).
    """
    if not tokens(query):
        return latest(conn, limit=limit, source=source, kind=kind)

    filters, params = [], []
    if source:
        filters.append("d.source = ?")
        params.append(source)
    if kind:
        filters.append("d.kind = ?")
        params.append(kind)
    where_extra = (" AND " + " AND ".join(filters)) if filters else ""

    match = build_match(query)
    fts_ok = (conn.execute("SELECT value FROM meta WHERE key='fts5'").fetchone() or ["1"])[0] == "1"

    if fts_ok and not filters:
        sql = (
            "SELECT d.id, d.source, d.kind, d.path, d.uri, d.title, d.author, "
            "d.created_at, d.size, "
            "snippet(documents_fts, 0, '⟦', '⟧', '…', 14) AS snippet, "
            "bm25(documents_fts) AS score "
            "FROM documents_fts JOIN documents d ON d.id = documents_fts.rowid "
            "WHERE documents_fts MATCH ? ORDER BY score LIMIT ?"
        )
        try:
            return _rows_to_dicts(conn.execute(sql, [match, limit]).fetchall())
        except sqlite3.OperationalError:
            pass  # кривой запрос — уходим в LIKE

    if fts_ok:
        sql = (
            "SELECT d.id, d.source, d.kind, d.path, d.uri, d.title, d.author, "
            "d.created_at, d.size, "
            "snippet(documents_fts, 0, '⟦', '⟧', '…', 14) AS snippet, "
            "bm25(documents_fts) AS score "
            "FROM documents_fts JOIN documents d ON d.id = documents_fts.rowid "
            f"WHERE documents_fts MATCH ?{where_extra} ORDER BY score LIMIT ?"
        )
        try:
            return _rows_to_dicts(conn.execute(sql, [match, *params, limit]).fetchall())
        except sqlite3.OperationalError:
            pass

    # Откат: поиск по подстроке.
    like = f"%{query.strip()}%"
    sql = (
        "SELECT id, source, kind, path, uri, title, author, created_at, size, "
        "substr(content, 1, ?) AS snippet, NULL AS score FROM documents "
        f"WHERE (content LIKE ? OR title LIKE ? OR path LIKE ?){where_extra.replace('d.', '')} "
        "ORDER BY id DESC LIMIT ?"
    )
    return _rows_to_dicts(
        conn.execute(sql, [snippet_chars, like, like, like, *params, limit]).fetchall()
    )


def get_document(conn: sqlite3.Connection, doc_id: int, max_chars: int = 200_000) -> dict | None:
    """Полный текст документа по id (для страницы просмотра)."""
    row = conn.execute(
        "SELECT id, source, kind, path, uri, title, author, created_at, size, meta, "
        "substr(content, 1, ?) AS content, length(content) AS full_length "
        "FROM documents WHERE id=?",
        (max_chars, doc_id),
    ).fetchone()
    if not row:
        return None
    doc = dict(row)
    doc["truncated"] = bool(doc.get("full_length") and doc["full_length"] > max_chars)
    return doc
