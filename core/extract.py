"""Извлечение текста из файлов: расширение -> содержимое.

Текстовые файлы читаются в базу. Фото/видео/аудио индексируются как метаданные
(имя, размер, дата, папка) — сами файлы не копируются и не читаются.
"""
from __future__ import annotations

import hashlib
import html
import os
import re
from datetime import datetime, timezone

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".jsonl", ".csv", ".tsv",
    ".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".htm", ".css", ".scss",
    ".sh", ".bash", ".zsh", ".bat", ".ps1", ".ini", ".cfg", ".conf", ".toml",
    ".yaml", ".yml", ".xml", ".sql", ".srt", ".vtt", ".tex", ".gd", ".gdscript",
    ".env.example", ".gitignore", ".lua", ".rb", ".go", ".rs", ".java", ".kt",
    ".c", ".h", ".cpp", ".hpp", ".cs", ".php", ".pl", ".r", ".m", ".swift",
}

PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".heif",
              ".tiff", ".raw", ".cr2", ".nef", ".svg"}
VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".3gp", ".m4v", ".wmv", ".flv"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".opus", ".m4a", ".flac", ".aac", ".amr", ".oga"}
ARCHIVE_EXTS = {".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar", ".apk", ".deb"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods"}

# То, что индексируется как «файл», но без чтения содержимого.
METADATA_EXTS = PHOTO_EXTS | VIDEO_EXTS | AUDIO_EXTS | ARCHIVE_EXTS | DOC_EXTS

SKIP_EXTS = {".db", ".sqlite", ".sqlite3", ".pyc", ".pyo", ".so", ".o", ".a", ".dll",
             ".exe", ".bin", ".iso", ".img", ".vmdk", ".class", ".jar", ".wasm",
             ".ttf", ".otf", ".woff", ".woff2", ".ico", ".icns", ".part", ".crdownload"}

# Никогда не индексируем секреты и ключи.
SECRET_NAMES = {
    ".env", ".env.local", ".env.production", ".credentials.yaml", "credentials.json",
    "credentials.yaml", "auth.json", ".doppler.yaml", ".netrc", ".pgpass",
    "id_rsa", "id_ed25519", "id_ecdsa", "known_hosts", "secrets.json", "secrets.yaml",
    "token.json", "cookies.sqlite", "logins.json", "key4.db", "signons.sqlite",
}
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".age")

# Слова-маркеры в имени файла. Сравниваются с ЦЕЛЫМИ частями имени
# (tokenizer.py — это код, а не токен; token.json — токен).
# Для файлов с кодом (auth.py, tokens.py) это правило не применяется:
# там «auth» и «token» — часть программы, а не секрет.
SECRET_WORDS = {
    "secret", "secrets", "credential", "credentials", "password", "passwd",
    "token", "tokens", "apikey", "keyfile", "privatekey",
}
CODE_EXTS = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".java", ".kt", ".go",
    ".rs", ".rb", ".php", ".cs", ".c", ".h", ".cpp", ".hpp", ".swift", ".lua",
    ".sh", ".bash", ".zsh", ".ps1", ".bat", ".sql", ".gd", ".gdscript", ".vue",
}
WORD_SPLIT_RE = re.compile(r"[^0-9a-zа-яё]+")


def is_secret(path: str) -> bool:
    """Похоже ли имя файла на секрет (такие файлы пропускаем)."""
    name = os.path.basename(path).lower()
    if name in SECRET_NAMES:
        return True
    if name.endswith(SECRET_SUFFIXES):
        return True
    if name.startswith(".env"):
        return True
    if os.path.splitext(name)[1] in CODE_EXTS:
        return False     # это исходный код, а не хранилище секретов
    stem = os.path.splitext(name)[0]
    words = {w for w in WORD_SPLIT_RE.split(stem) if w}
    return bool(words & SECRET_WORDS)


def kind_of(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in PHOTO_EXTS:
        return "photo"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in ARCHIVE_EXTS:
        return "archive"
    if ext in DOC_EXTS:
        return "document"
    return "text"


def read_text(path: str, max_bytes: int = 4 * 1024 * 1024) -> str | None:
    """Прочитать текстовый файл с перебором кодировок. None — если не текст."""
    try:
        if os.path.getsize(path) > max_bytes:
            return None
        with open(path, "rb") as fh:
            raw = fh.read(max_bytes)
    except (OSError, ValueError):
        return None

    if not raw:
        return ""
    if b"\x00" in raw[:4096]:  # бинарник
        return None

    ext = os.path.splitext(path)[1].lower()
    for encoding in ("utf-8", "utf-8-sig", "cp1251", "koi8-r", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None

    if ext in (".html", ".htm"):
        text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html.unescape(text)
    if ext in (".json", ".jsonl"):
        text = text.replace("\\n", "\n").replace("\\u00a0", " ")
    return re.sub(r"[ \t\u00a0]{2,}", " ", text).strip()


def sha1_of(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def _meta_sha1(path: str, st: os.stat_result) -> str:
    """Отпечаток для записей без содержимого: путь + размер + дата изменения.

    Нужен, чтобы повторный сбор не считал такие файлы изменившимися.
    """
    return sha1_of(f"{path}|{st.st_size}|{int(st.st_mtime)}")


def iso_from_mtime(mtime: float) -> str:
    return datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat(timespec="seconds")


def extract(path: str, source: str = "files", max_file_mb: float = 4.0) -> dict | None:
    """Сделать из файла запись документа. None — если файл пропускаем."""
    try:
        st = os.stat(path)
    except OSError:
        return None

    ext = os.path.splitext(path)[1].lower()
    if ext in SKIP_EXTS:
        return None
    if is_secret(path):
        return None
    if ext not in TEXT_EXTS and ext not in METADATA_EXTS and ext != "":
        return None

    base = {
        "source": source,
        "kind": kind_of(path),
        "path": path,
        "uri": f"file:{path}",
        "title": os.path.basename(path),
        "author": None,
        "created_at": iso_from_mtime(st.st_mtime),
        "size": st.st_size,
        "mtime": st.st_mtime,
        "meta": {"dir": os.path.dirname(path), "ext": ext},
    }

    if ext in TEXT_EXTS or ext == "":
        limit = int(max_file_mb * 1024 * 1024)
        if st.st_size > limit:
            # Большой текстовый файл: остаётся текстом, но без содержимого.
            base["content"] = ""
            base["sha1"] = _meta_sha1(path, st)
            base["meta"]["too_big"] = True
            base["meta"]["size_mb"] = round(st.st_size / 1024 / 1024, 2)
            return base
        text = read_text(path, limit)
        if text is None:
            # Не текстовый: храним только метаданные.
            base["kind"] = "binary"
            base["content"] = ""
            base["sha1"] = _meta_sha1(path, st)
            return base
        base["content"] = text
        base["sha1"] = sha1_of(text)
        return base

    # Фото/видео/аудио/архивы/документы: только метаданные, содержимое не читаем.
    base["content"] = ""
    base["sha1"] = _meta_sha1(path, st)
    return base
