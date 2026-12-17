#!/usr/bin/env python3
"""My Brain — веб-интерфейс поиска (стандартная библиотека, без Flask).

Запуск:
    python3 main.py
Открыть:
    http://127.0.0.1:8765

Слушает только localhost. Наружу ничего не отдаёт. Пароль — по желанию,
в config.json -> web.password.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import html
import json
import mimetypes
import os
import secrets
import sys
import urllib.parse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from core import db, privacy, search  # noqa: E402  (импорт после правки sys.path)

LOGIN_BODY_LIMIT = 8192


def _to_int(value, default: int, maximum: int | None = None) -> int:
    """Безопасно превратить параметр URL в число (кривой вход не должен ронять сервер)."""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    if number < 0:
        return default
    return min(number, maximum) if maximum is not None else number


def config_path() -> str:
    return os.environ.get("MYBRAIN_CONFIG") or os.path.join(ROOT, "config.json")


def load_config() -> dict:
    path = config_path()
    cfg = {"db": os.path.join(ROOT, "data", "mybrain.db"),
           "web": {"host": "127.0.0.1", "port": 8765, "password": ""}}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            user = json.load(fh)
        cfg.update({k: v for k, v in user.items() if k != "web"})
        cfg["web"].update(user.get("web") or {})
    return cfg


def _resolve(value: str) -> str:
    path = os.path.expanduser(value)
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    return os.path.abspath(path)


CONFIG = load_config()
DB_PATH = _resolve(os.environ.get("MYBRAIN_DB") or CONFIG["db"])
# Маска: база, которая открывается по ЛЮБОМУ неверному паролю.
DECOY_DB = _resolve(CONFIG.get("decoy_db") or "data/notes.db")
PASSWORD = (CONFIG["web"].get("password") or "").strip()
MASK_ON = bool(PASSWORD)

# Секрет процесса: токены сессий живут до перезапуска сервера.
SESSION_SECRET = secrets.token_bytes(32)


def _same(given: str, expected: str) -> bool:
    """Сравнение паролей/токенов без утечки по времени.

    Сравниваем байты: compare_digest отказывается работать со строками,
    где есть не-ASCII (кириллический пароль иначе ронял бы сервер).
    """
    return hmac.compare_digest(str(given).encode("utf-8"), str(expected).encode("utf-8"))


def _session_token(which: str) -> str:
    return hmac.new(SESSION_SECRET, which.encode(), hashlib.sha256).hexdigest()


TOKENS = {"real": _session_token("real"), "decoy": _session_token("decoy")}


def ensure_mask() -> bool:
    """Создать маску, если её ещё нет (чтобы неверный пароль всегда что-то открывал)."""
    if os.path.exists(DECOY_DB):
        return False
    from core import decoy
    decoy.build(DECOY_DB, quiet=True)
    return True


class Handler(BaseHTTPRequestHandler):
    server_version = "MyBrain/0.1"

    # Что можно отдавать из ui/ (никаких других расширений и обхода путей).
    STATIC_TYPES = {
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".ico": "image/x-icon",
        ".webmanifest": "application/manifest+json; charset=utf-8",
    }

    # Запрос принимаем только на localhost: это защита от DNS-rebinding,
    # когда чужой сайт пытается достучаться до локального архива.
    LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

    # ---------------------------------------------------------------- утилиты
    def _send(self, code: int, body: bytes, ctype: str, extra: list[tuple] | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or []):
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200):
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _html(self, text: str, code: int = 200, extra=None):
        self._send(code, text.encode("utf-8"), "text/html; charset=utf-8", extra)

    def _static(self, route: str):
        """Отдать файл из ui/ по белому списку расширений."""
        name = route[len("/ui/"):]
        ext = os.path.splitext(name)[1].lower()
        if (not name or "/" in name or "\\" in name or name.startswith(".")
                or ext not in self.STATIC_TYPES):
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        self._file(os.path.join("ui", name), self.STATIC_TYPES[ext])

    def _file(self, rel: str, ctype: str):
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        with open(path, "rb") as fh:
            self._send(200, fh.read(), ctype)

    def _session(self) -> str | None:
        """Какой архив открыт в этой сессии: 'real', 'decoy' или None."""
        cookie = SimpleCookie(self.headers.get("Cookie") or "")
        morsel = cookie.get("mb")
        if not morsel:
            return None
        for which, token in TOKENS.items():
            if _same(morsel.value, token):
                return which
        return None

    def _authed(self) -> bool:
        if not MASK_ON:
            return True
        return self._session() is not None

    def _db_path(self) -> str:
        """При маске настоящая база не открывается вообще."""
        return DECOY_DB if self._session() == "decoy" else DB_PATH

    def connect(self):
        return db.connect(self._db_path())

    # ------------------------------------------------------------------ роуты
    def _route(self):
        """Разобрать путь и параметры.

        HTTP-строка приходит в latin-1, поэтому «сырая» кириллица в URL
        (curl без процентного кодирования) иначе превратилась бы в мусор.
        """
        raw = self.path
        try:
            raw = raw.encode("latin-1").decode("utf-8")
        except (UnicodeDecodeError, UnicodeEncodeError):
            pass
        parsed = urllib.parse.urlparse(raw)
        return parsed.path, urllib.parse.parse_qs(parsed.query)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):                     # IPv6: [::1]:8765
            host = host[1:host.find("]")] if "]" in host else host
        else:
            host = host.rsplit(":", 1)[0]
        return host in self.LOCAL_HOSTS

    def do_GET(self):
        if not self._host_ok():
            self._send(403, b"only localhost", "text/plain; charset=utf-8")
            return
        route, query = self._route()

        if route == "/login":
            self._html(self._login_page())
            return
        if route.startswith("/ui/"):
            self._static(route)
            return
        if not self._authed():
            self._html(self._login_page("Нужен пароль"), code=401)
            return
        if route in ("/", "/index.html"):
            self._file("ui/index.html", "text/html; charset=utf-8")
            return
        if route == "/manifest.webmanifest":
            self._file("ui/manifest.webmanifest",
                       "application/manifest+json; charset=utf-8")
            return
        if route == "/api/search":
            self.api_search(query)
            return
        if route == "/api/doc":
            self.api_doc(query)
            return
        if route == "/api/file":
            self.api_file(query)
            return
        if route == "/api/stats":
            conn = self.connect()
            try:
                self._json(db.stats(conn, DB_PATH))
            finally:
                conn.close()
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if not self._host_ok():
            self._send(403, b"only localhost", "text/plain; charset=utf-8")
            return
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(length, LOGIN_BODY_LIMIT)).decode("utf-8", "replace")
        if parsed.path == "/login":
            form = urllib.parse.parse_qs(body)
            given = (form.get("password") or [""])[0]
            # Без пароля маски нет. С паролем: верный открывает настоящий архив,
            # любой другой — маску, и внешне это выглядит как обычный вход.
            if not MASK_ON or _same(given, PASSWORD):
                which = "real"
            else:
                which = "decoy"
                ensure_mask()
            cookie = f"mb={TOKENS[which]}; Path=/; HttpOnly; SameSite=Strict"
            self._send(303, b"", "text/plain", [("Location", "/"), ("Set-Cookie", cookie)])
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    # ------------------------------------------------------------------- API
    def api_search(self, query: dict):
        text = (query.get("q") or [""])[0]
        limit = _to_int((query.get("limit") or ["30"])[0] or 30, 30, maximum=200)
        source = (query.get("source") or [""])[0] or None
        kind = (query.get("kind") or [""])[0] or None
        conn = self.connect()
        try:
            rows = search.search(conn, text, limit=limit, source=source, kind=kind)
            for row in rows:
                if row.get("snippet"):
                    row["snippet"] = html.unescape(row["snippet"])
            self._json({"query": text, "count": len(rows), "results": rows})
        finally:
            conn.close()

    def api_doc(self, query: dict):
        raw = (query.get("id") or [""])[0]
        if not str(raw).strip().isdigit():
            self._json({"error": "параметр id должен быть числом"}, code=400)
            return
        doc_id = int(raw)
        conn = self.connect()
        try:
            doc = search.get_document(conn, doc_id)
            if not doc:
                self._json({"error": "не найдено"}, code=404)
                return
            self._json(doc)
        finally:
            conn.close()

    def api_file(self, query: dict):
        """Отдать файл из архива (превью фото, проигрывание видео).

        Отдаём только то, что уже проиндексировано: путь берём из базы по id,
        поэтому произвольное чтение файлов через API невозможно.
        """
        raw = (query.get("id") or [""])[0]
        if not str(raw).strip().isdigit():
            self._send(400, b"id must be a number", "text/plain; charset=utf-8")
            return
        conn = self.connect()
        try:
            row = conn.execute("SELECT path, title, kind FROM documents WHERE id=?",
                               (int(raw),)).fetchone()
        finally:
            conn.close()
        if not row or not row["path"]:
            self._send(404, b"no file for this document", "text/plain; charset=utf-8")
            return
        path = row["path"]
        if not os.path.isfile(path):
            # Телефон отключён или файл удалён — интерфейс покажет заглушку.
            self._send(404, b"file is not available now", "text/plain; charset=utf-8")
            return

        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        size = os.path.getsize(path)
        start, end = 0, size - 1
        status = 200
        range_header = self.headers.get("Range") or ""
        if range_header.startswith("bytes="):
            spec = range_header[len("bytes="):].split(",")[0].strip()
            first, _, last = spec.partition("-")
            try:
                if first:
                    start = int(first)
                    end = int(last) if last else size - 1
                elif last:                      # суффиксная форма: bytes=-500
                    start = max(0, size - int(last))
                if start > end or start >= size:
                    raise ValueError
                end = min(end, size - 1)
                status = 206
            except ValueError:
                self._send(416, b"bad range", "text/plain; charset=utf-8")
                return

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "private, max-age=300")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(256 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (OSError, BrokenPipeError):
            pass

    def _login_page(self, error: str = "") -> str:
        # При включённой маске подсказок об ошибке нет: любой ввод «принимается».
        note = "" if MASK_ON else (f'<p class="error">{html.escape(error)}</p>' if error else "")
        return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>My Brain — вход</title><link rel="stylesheet" href="/ui/style.css"></head>
<body class="login"><main><h1>My Brain</h1>{note}
<form method="post" action="/login">
<input type="password" name="password" placeholder="Пароль" autofocus>
<button type="submit">Войти</button></form>
<p class="hint">Локальный доступ. Данные не покидают этот компьютер.</p>
</main></body></html>"""

    def log_message(self, fmt, *args):  # тише в консоли
        if os.environ.get("MYBRAIN_VERBOSE"):
            super().log_message(fmt, *args)


def set_password(password: str | None = None) -> int:
    """Задать пароль веб-интерфейса (без аргумента — сгенерировать).

    Вместе с паролем включается маска: любой неверный пароль будет открывать
    безобидный архив, а настоящий — только верный.
    """
    path = config_path()
    cfg = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    value = password or secrets.token_urlsafe(12)
    cfg.setdefault("web", {})["password"] = value
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    os.chmod(path, 0o600)
    print(f"Пароль записан в {path}:")
    print(f"    {value}")
    print("Показывается один раз — сохрани в менеджере паролей.")
    created = ensure_mask()
    print("Маска " + ("создана" if created else "уже есть") + f": {DECOY_DB}")
    print("Теперь любой неверный пароль открывает её, а верный — настоящий архив.")
    print("Снять пароль (и маску): убрать строку web.password в config.json")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="My Brain — локальный поиск по личному архиву")
    parser.add_argument("--set-password", nargs="?", const="", metavar="ПАРОЛЬ",
                        help="задать пароль веб-интерфейса (без значения — сгенерировать)")
    parser.add_argument("--port", type=int, help="порт (по умолчанию из config.json)")
    args = parser.parse_args(argv)

    if args.set_password is not None:
        return set_password(args.set_password or None)

    host = CONFIG["web"].get("host", "127.0.0.1")
    # Личный архив не должен оказаться в сети по невнимательности.
    if host not in privacy.LOOPBACK_HOSTS and not CONFIG["web"].get("allow_lan"):
        print(f"Отказ: host={host!r} — архив слушает только localhost.")
        print('Если осознанно нужна локальная сеть, добавь в config.json "web": '
              '{"allow_lan": true}')
        return 2

    port = args.port or int(CONFIG["web"].get("port", 8765))
    conn = db.init(DB_PATH)
    total = db.stats(conn, DB_PATH)["total"]
    conn.close()
    if MASK_ON:
        ensure_mask()
        # При маске не светим ни число документов, ни пути: консоль/журнал тоже читают.
        print(f"My Brain: сервер запущен на http://{host}:{port}")
        if os.environ.get("MYBRAIN_VERBOSE"):
            print(f"  (verbose) настоящий архив: {DB_PATH}, {total} документов")
            print(f"  (verbose) маска: {DECOY_DB}")
    else:
        print(f"My Brain: база {DB_PATH} ({total} документов)")
        print(f"Открой http://{host}:{port}")
        print("Пароля нет — маска выключена. Задать: python3 main.py --set-password")
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        print(f"Не удалось занять {host}:{port} — {exc}")
        print("Возможно, сервер уже запущен. Проверить: ss -ltnp | grep " + str(port))
        print(f"Или запусти на другом порту: python3 main.py --port {port + 1}")
        return 3
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
