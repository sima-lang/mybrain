"""Самопроверка: не скомпрометирован ли пользователь своим же архивом.

Проверяет, что личные данные не доступны посторонним, не утекают в git,
не содержат секретов и что код никуда не ходит по сети.
"""
from __future__ import annotations

import ast
import os
import re
import sqlite3
import stat
import subprocess

from .extract import SECRET_SUFFIXES, is_secret
from .sources.phone import FORBIDDEN_PHONE_DIRS

OK = "ok"
WARN = "warn"
FAIL = "fail"

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

# Настоящий приватный ключ: заголовок + осмысленное тело в base64.
# Без требования к телу ловятся тестовые заглушки вида "-----BEGIN PRIVATE KEY-----\nstub".
PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z ]{0,20}PRIVATE KEY-----\s*"
    r"[A-Za-z0-9+/=\s]{64,}?"
    r"\s*-----END [A-Z ]{0,20}PRIVATE KEY-----"
)
OTHER_KEY_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{36}"
    r"|github_pat_[A-Za-z0-9_]{22,}"
    r"|sk-ant-[A-Za-z0-9\-_]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[baprs]-[0-9A-Za-z\-]{10,})"
)

# Значения из публичной документации: не секрет, а пример в чужом README.
KNOWN_EXAMPLE_KEYS = {
    "AKIAIOSFODNN7EXAMPLE",
    "AKIAVCODYLSA53PQK4ZA",
}

# Грубый предфильтр для SQL: по нему выбираем документы для точной проверки.
COARSE_MARKERS = ("BEGIN", "ghp_", "github_pat_", "sk-ant-", "AKIA", "xox")

# Сетевые вызовы ищем по AST: строки с этими словами (в том числе образцы
# шаблонов в этом файле) вызовами не являются.
SUSPICIOUS_MODULES = {
    "urllib.request", "requests", "httpx", "aiohttp", "socket", "http.client",
    "ftplib", "smtplib", "telnetlib", "paramiko", "boto3", "websocket",
}
SUSPICIOUS_CALLS = {"urlopen", "urlretrieve", "create_connection"}


def _mode(path: str) -> int:
    try:
        return stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        return -1


def _finding(level: str, title: str, detail: str = "", fixable: bool = False) -> dict:
    return {"level": level, "title": title, "detail": detail, "fixable": fixable}


def _py_files(root: str) -> list[str]:
    out = []
    for base in ("core", "scripts"):
        folder = os.path.join(root, base)
        for dirpath, _dirs, files in os.walk(folder):
            if "__pycache__" in dirpath:
                continue
            out += [os.path.join(dirpath, f) for f in files if f.endswith(".py")]
    for name in ("main.py",):
        path = os.path.join(root, name)
        if os.path.isfile(path):
            out.append(path)
    return out


def _dotted_name(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def find_keys(text: str) -> list[str]:
    """Какие ключи (если есть) встречаются в тексте.

    Сами значения наружу не отдаём — только вид («приватный ключ», «ghp_… (40 симв.)»),
    чтобы не напечатать секрет в терминал или журнал.
    """
    found = []
    if PRIVATE_KEY_RE.search(text or ""):
        found.append("приватный ключ")
    for match in OTHER_KEY_RE.finditer(text or ""):
        value = match.group(0)
        if value in KNOWN_EXAMPLE_KEYS:
            continue
        found.append(f"{value[:4]}… ({len(value)} симв.)")
    return found


def _network_calls(path: str) -> list[str]:
    """Вызовы, которые ходят в сеть (по разбору кода, а не по подстроке)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            tree = ast.parse(fh.read(), path)
    except (OSError, SyntaxError):
        return []
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted_name(node.func)
        if not name:
            continue
        if name in SUSPICIOUS_CALLS:
            hits.append(f"{name}:{node.lineno}")
            continue
        parts = name.split(".")
        for i in range(len(parts), 0, -1):
            if ".".join(parts[:i]) in SUSPICIOUS_MODULES:
                hits.append(f"{name}:{node.lineno}")
                break
    return hits


def audit(db_path: str, cfg: dict, root: str) -> list[dict]:
    """Собрать замечания. Ничего не меняет."""
    out: list[dict] = []
    data_dir = os.path.dirname(os.path.abspath(db_path))

    # --- 1. Права доступа -------------------------------------------------
    for path, want, what in ((data_dir, 0o700, "каталог базы"),
                             (db_path, 0o600, "файл базы"),
                             (os.path.join(root, "config.json"), 0o600, "config.json")):
        if not os.path.exists(path):
            continue
        mode = _mode(path)
        if mode < 0:
            continue
        if mode & 0o077:
            out.append(_finding(
                FAIL, f"Права: {what} доступен другим пользователям",
                f"{path} — {oct(mode)}, нужно {oct(want)}", fixable=True))
        else:
            out.append(_finding(OK, f"Права: {what} закрыт ({oct(mode)})"))

    logs_dir = os.path.join(data_dir, "logs")
    if os.path.isdir(logs_dir):
        mode = _mode(logs_dir)
        if mode & 0o077:
            out.append(_finding(FAIL, "Права: каталог логов доступен другим",
                                f"{logs_dir} — {oct(mode)}", fixable=True))
        else:
            out.append(_finding(OK, f"Права: каталог логов закрыт ({oct(mode)})"))

    # --- 2. Секреты в базе ------------------------------------------------
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT id, path, title FROM documents WHERE path IS NOT NULL").fetchall()
            bad_names = [r["id"] for r in rows
                         if r["path"] and (is_secret(r["path"])
                                           or r["path"].lower().endswith(SECRET_SUFFIXES))]
            if bad_names:
                out.append(_finding(FAIL, "В базе есть файлы, похожие на секреты",
                                    f"записей: {len(bad_names)}"))
            else:
                out.append(_finding(OK, "Секретов по именам файлов в базе нет"))

            # Точная проверка: сначала грубый отбор по SQL, затем настоящий шаблон
            # ключа. Так переписка про ключи и регулярки в чужом коде не считаются
            # утечкой, а реальный приватный ключ — считается.
            coarse = " OR ".join(["content LIKE ?"] * len(COARSE_MARKERS))
            params = [f"%{m}%" for m in COARSE_MARKERS]
            candidates = conn.execute(
                f"SELECT title, substr(content, 1, 200000) AS content FROM documents "
                f"WHERE content IS NOT NULL AND content <> '' AND ({coarse})",
                params).fetchall()
            found = []
            for row in candidates:
                for kind in find_keys(row["content"] or ""):
                    found.append(f"{row['title']} [{kind}]")
            if found:
                out.append(_finding(
                    WARN, "В текстах архива есть строки, похожие на настоящие ключи",
                    f"{len(found)} шт.: " + "; ".join(found[:4])
                    + " — файлы уже лежат у тебя на диске, но проверь, не стоит ли их убрать"))
            else:
                out.append(_finding(
                    OK, "Настоящих ключей в текстах нет",
                    f"проверено подозрительных документов: {len(candidates)}"))

            # --- 3. Мессенджеры -------------------------------------------
            phone_rows = conn.execute(
                "SELECT path FROM documents WHERE source='phone' AND path IS NOT NULL"
            ).fetchall()
            messengers = [r["path"] for r in phone_rows
                          if any(f"/{name}/" in r["path"] for name in FORBIDDEN_PHONE_DIRS)]
            if messengers:
                out.append(_finding(
                    FAIL, "С телефона попали мессенджеры/кэши",
                    f"записей: {len(messengers)} — убрать: collect.py prune"))
            else:
                out.append(_finding(OK, "Медиа мессенджеров в базе нет"))

            # --- 4. Висячие пути телефона (MTP живёт, пока воткнут кабель) --
            missing = sum(1 for r in phone_rows if not os.path.exists(r["path"]))
            if phone_rows and missing:
                out.append(_finding(
                    WARN, "Часть записей телефона ссылается на недоступные пути",
                    f"{missing} из {len(phone_rows)} — телефон отключён; "
                    f"чтобы файлы остались, нужен сбор с копированием (phone --adb)"))
            conn.close()
        except sqlite3.Error as exc:
            out.append(_finding(WARN, "База не читается", str(exc)))

    # --- 5. Веб-интерфейс -------------------------------------------------
    web = cfg.get("web") or {}
    host = web.get("host", "127.0.0.1")
    if host in LOOPBACK_HOSTS:
        out.append(_finding(OK, f"Веб-интерфейс слушает только localhost ({host})"))
    elif web.get("allow_lan"):
        out.append(_finding(WARN, "Веб-интерфейс открыт в локальную сеть (allow_lan)",
                            f"host={host} — архив доступен другим устройствам"))
    else:
        out.append(_finding(FAIL, "Веб-интерфейс настроен не на localhost",
                            f"host={host}"))
    if not (web.get("password") or "").strip():
        out.append(_finding(WARN, "У веб-интерфейса нет пароля",
                            "любой процесс на этой машине может читать архив; "
                            "задать: python3 main.py --set-password"))
        out.append(_finding(WARN, "Маска выключена",
                            "без пароля нет и подмены: неверный ввод не откроет "
                            "безобидный архив"))
    else:
        out.append(_finding(OK, "У веб-интерфейса задан пароль (маска включена)"))
        decoy_rel = cfg.get("decoy_db") or "data/notes.db"
        decoy = os.path.expanduser(decoy_rel)
        if not os.path.isabs(decoy):
            decoy = os.path.join(root, decoy)
        if not os.path.exists(decoy):
            out.append(_finding(FAIL, "Пароль задан, а маски нет",
                                f"создать: python3 scripts/collect.py decoy ({decoy})"))
        else:
            try:
                dconn = sqlite3.connect(decoy)
                mask_docs = dconn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
                leaked = dconn.execute(
                    "SELECT COUNT(*) FROM documents WHERE path LIKE '%deepseek-exports%' "
                    "OR path LIKE '%/.dsh/sessions%'").fetchone()[0]
                dconn.close()
            except sqlite3.Error:
                mask_docs, leaked = 0, 0
            if mask_docs < 100:
                out.append(_finding(WARN, "Маска подозрительно пустая",
                                    f"{mask_docs} записей — выглядит как заглушка, "
                                    f"пересобрать: collect.py decoy --rebuild"))
            else:
                out.append(_finding(OK, f"Маска правдоподобна ({mask_docs} записей)"))
            if leaked:
                out.append(_finding(FAIL, "В маске есть отсылки к настоящим источникам",
                                    f"{leaked} записей — пересобрать: collect.py decoy --rebuild"))

    # --- Шифрование диска и следы ассистента (важно независимо от маски) ---
    try:
        mount = subprocess.run(["findmnt", "-no", "SOURCE", "--target", root],
                               capture_output=True, text=True, timeout=10, check=False)
        source = mount.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        source = ""
    if source and "/dev/mapper/" not in source:
        out.append(_finding(
            WARN, "Диск не зашифрован",
            f"архив лежит открытым текстом на {source}; права файлов спасают "
            f"только от других пользователей системы. От изъятия диска — только "
            f"LUKS/fscrypt. Маска в этом случае отрицания не даёт"))

    sessions = os.path.expanduser("~/.dsh/sessions")
    if os.path.isdir(sessions):
        files = sum(len(f) for _d, _s, f in os.walk(sessions))
        if files:
            out.append(_finding(
                WARN, "Ассистент хранит полные расшифровки сессий",
                f"{sessions}: {files} файлов — там могут быть и пароли, "
                f"и обсуждение этой маски; чистить отдельно"))

    # --- 6. Сеть в коде ---------------------------------------------------
    hits = []
    for path in _py_files(root):
        rel = os.path.relpath(path, root)
        hits += [f"{rel}:{call}" for call in _network_calls(path)]
    if hits:
        out.append(_finding(FAIL, "В коде есть вызовы в сеть", ", ".join(hits[:5])))
    else:
        out.append(_finding(OK, "Сетевых вызовов в коде нет (сбор и поиск — только локально)"))

    # --- 7. Git -----------------------------------------------------------
    ignore_path = os.path.join(root, ".gitignore")
    if os.path.isfile(ignore_path):
        text = open(ignore_path, encoding="utf-8", errors="replace").read()
        missing_rules = [rule for rule in ("data/", "config.json", ".env")
                         if rule not in text]
        if missing_rules:
            out.append(_finding(FAIL, "В .gitignore нет правил",
                                ", ".join(missing_rules)))
        else:
            out.append(_finding(OK, ".gitignore закрывает data/, config.json, .env"))
    else:
        out.append(_finding(FAIL, "Нет .gitignore", "личные данные могут попасть в git"))

    try:
        repo = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"],
                              cwd=root, capture_output=True, text=True,
                              timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        # На телефоне в Termux git может быть не установлен — это не проблема.
        out.append(_finding(OK, "git недоступен — проверка репозитория пропущена"))
        return out

    if repo.returncode == 0 and repo.stdout.strip() == "true":
        try:
            tracked = subprocess.run(["git", "ls-files", "data", "config.json"],
                                     cwd=root, capture_output=True, text=True,
                                     timeout=20, check=False).stdout.split()
        except (OSError, subprocess.SubprocessError):
            tracked = []
        if tracked:
            out.append(_finding(FAIL, "Git отслеживает личные данные",
                                ", ".join(tracked[:5])))
        else:
            out.append(_finding(OK, "Git не отслеживает data/ и config.json"))
    else:
        out.append(_finding(OK, "Репозиторий git не инициализирован — утечь через git нечему"))

    return out


def fix(db_path: str, cfg: dict, root: str) -> list[str]:
    """Починить права. Возвращает список изменённого."""
    changed = []
    data_dir = os.path.dirname(os.path.abspath(db_path))
    targets = [
        (data_dir, 0o700),
        (os.path.join(data_dir, "logs"), 0o700),
        (db_path, 0o600),
        (db_path + "-wal", 0o600),
        (db_path + "-shm", 0o600),
        (os.path.join(root, "config.json"), 0o600),
    ]
    for path, mode in targets:
        if not os.path.exists(path):
            continue
        try:
            if _mode(path) != mode:
                os.chmod(path, mode)
                changed.append(f"{path} -> {oct(mode)}")
        except OSError as exc:
            changed.append(f"{path}: не удалось ({exc})")
    for name in os.listdir(data_dir) if os.path.isdir(data_dir) else []:
        if name.endswith(".txt") or name.endswith(".log"):
            path = os.path.join(data_dir, name)
            if os.path.isfile(path) and _mode(path) & 0o077:
                try:
                    os.chmod(path, 0o600)
                    changed.append(f"{path} -> 0o600")
                except OSError:
                    pass
    return changed
