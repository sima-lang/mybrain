"""Источник «история браузера»: Firefox (places.sqlite) и Chromium-семейство (History).

Файлы баз копируются во временный каталог: браузер держит их залоченными,
а трогать рабочий профиль нельзя.
"""
from __future__ import annotations

import glob
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone

from ..db import upsert

FIREFOX_GLOBS = [
    "~/.mozilla/firefox/*/places.sqlite",
    "~/snap/firefox/common/.mozilla/firefox/*/places.sqlite",
    "~/.var/app/org.mozilla.firefox/.mozilla/firefox/*/places.sqlite",
    "~/Library/Application Support/Firefox/Profiles/*/places.sqlite",
    "~/AppData/Roaming/Mozilla/Firefox/Profiles/*/places.sqlite",
]

CHROMIUM_GLOBS = [
    "~/.config/google-chrome/*/History",
    "~/.config/chromium/*/History",
    "~/.config/BraveSoftware/Brave-Browser/*/History",
    "~/.config/microsoft-edge/*/History",
    "~/.config/yandex-browser/*/History",
    "~/snap/chromium/common/chromium/*/History",
    "~/.var/app/com.google.Chrome/config/google-chrome/*/History",
    "~/Library/Application Support/Google/Chrome/*/History",
    "~/AppData/Local/Google/Chrome/User Data/*/History",
    "~/AppData/Local/Microsoft/Edge/User Data/*/History",
    "~/AppData/Local/Yandex/YandexBrowser/User Data/*/History",
]

CHROMIUM_EPOCH_OFFSET = 11_644_473_600  # секунд между 1601-01-01 и 1970-01-01


def _copy_locked(src: str) -> str | None:
    """Скопировать залоченную браузерную базу во временный файл."""
    tmp_dir = tempfile.mkdtemp(prefix="mybrain-browser-")
    dst = os.path.join(tmp_dir, os.path.basename(src))
    try:
        shutil.copy2(src, dst)
        return dst
    except OSError:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return None


def _iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat(timespec="seconds")


def _firefox_profile_name(path: str) -> str:
    return os.path.basename(os.path.dirname(path))


def _chromium_profile_name(path: str) -> str:
    return os.path.basename(os.path.dirname(path))


def collect_firefox(conn, days: int, limit: int, log=print, quiet: bool = False) -> dict:
    """Проиндексировать историю Firefox."""
    counts = {"profiles": 0, "new": 0, "updated": 0, "same": 0}
    since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1_000_000)

    for pattern in FIREFOX_GLOBS:
        for src in glob.glob(os.path.expanduser(pattern)):
            tmp = _copy_locked(src)
            if not tmp:
                continue
            counts["profiles"] += 1
            profile = _firefox_profile_name(src)
            try:
                con = sqlite3.connect(tmp)
                con.row_factory = sqlite3.Row
                rows = con.execute(
                    "SELECT p.url AS url, p.title AS title, p.visit_count AS visits, "
                    "       MAX(h.visit_date) AS last_visit "
                    "FROM moz_places p JOIN moz_historyvisits h ON h.place_id = p.id "
                    "WHERE h.visit_date > ? AND p.url LIKE 'http%' "
                    "GROUP BY p.url ORDER BY last_visit DESC LIMIT ?",
                    (since, limit),
                ).fetchall()
                con.close()
            except sqlite3.Error as exc:
                if not quiet:
                    log(f"  Firefox {profile}: ошибка чтения ({exc})")
                continue
            finally:
                shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)

            for row in rows:
                ts = datetime.fromtimestamp(row["last_visit"] / 1_000_000, tz=timezone.utc)
                status = upsert(conn, {
                    "source": "browser",
                    "kind": "history",
                    "path": None,
                    "uri": f"browser:firefox:{row['url']}",
                    "title": row["title"] or row["url"],
                    "author": profile,
                    "created_at": _iso(ts),
                    "size": None,
                    "mtime": None,
                    "sha1": None,
                    "meta": {"browser": "firefox", "profile": profile,
                             "url": row["url"], "visits": row["visits"]},
                    "content": f"{row['title'] or ''}\n{row['url']}",
                })
                counts[status] = counts.get(status, 0) + 1
            conn.commit()
            if not quiet:
                log(f"  Firefox {profile}: записей {len(rows)}")
    return counts


def collect_chromium(conn, days: int, limit: int, log=print, quiet: bool = False) -> dict:
    """Проиндексировать историю Chrome/Chromium/Brave/Edge/Yandex."""
    counts = {"profiles": 0, "new": 0, "updated": 0, "same": 0}
    since = int((datetime.now(timezone.utc).timestamp() + CHROMIUM_EPOCH_OFFSET
                 - days * 86_400) * 1_000_000)

    for pattern in CHROMIUM_GLOBS:
        for src in glob.glob(os.path.expanduser(pattern)):
            tmp = _copy_locked(src)
            if not tmp:
                continue
            counts["profiles"] += 1
            profile = _chromium_profile_name(src)
            browser = os.path.basename(os.path.dirname(os.path.dirname(src))) or "chromium"
            try:
                con = sqlite3.connect(tmp)
                con.row_factory = sqlite3.Row
                rows = con.execute(
                    "SELECT url, title, visit_count, last_visit_time FROM urls "
                    "WHERE last_visit_time > ? ORDER BY last_visit_time DESC LIMIT ?",
                    (since, limit),
                ).fetchall()
                con.close()
            except sqlite3.Error as exc:
                if not quiet:
                    log(f"  Chromium {profile}: ошибка чтения ({exc})")
                continue
            finally:
                shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)

            for row in rows:
                ts = datetime.fromtimestamp(
                    row["last_visit_time"] / 1_000_000 - CHROMIUM_EPOCH_OFFSET, tz=timezone.utc
                )
                status = upsert(conn, {
                    "source": "browser",
                    "kind": "history",
                    "path": None,
                    "uri": f"browser:{browser}:{row['url']}",
                    "title": row["title"] or row["url"],
                    "author": profile,
                    "created_at": _iso(ts),
                    "size": None,
                    "mtime": None,
                    "sha1": None,
                    "meta": {"browser": browser, "profile": profile,
                             "url": row["url"], "visits": row["visit_count"]},
                    "content": f"{row['title'] or ''}\n{row['url']}",
                })
                counts[status] = counts.get(status, 0) + 1
            conn.commit()
            if not quiet:
                log(f"  {browser} {profile}: записей {len(rows)}")
    return counts


def collect(conn, cfg: dict, days: int | None = None, limit: int | None = None,
            log=print, quiet: bool = False) -> dict:
    """Проиндексировать все найденные браузеры."""
    days = days or int(cfg.get("browser_days", 90))
    limit = limit or int(cfg.get("browser_limit", 5000))
    out = {}
    out["firefox"] = collect_firefox(conn, days, limit, log=log, quiet=quiet)
    out["chromium"] = collect_chromium(conn, days, limit, log=log, quiet=quiet)
    return out
