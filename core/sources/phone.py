"""Источник «телефон»: Android по MTP (gvfs) или через adb.

Телефон подключается кабелем, в нём включается «Передача файлов (MTP)».
Скрипт находит точку монтирования сам и индексирует фото, видео, документы,
скачанные файлы и медиа мессенджеров.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess

from ..indexer import Counter, index_tree
from .files import effective_cfg

# Куда смотреть при поиске смонтированного телефона.
MOUNT_GLOBS = [
    "/run/user/*/gvfs/mtp*",
    "/run/user/*/gvfs/gphoto2*",
    "/media/*/*",
    "/run/media/*/*",
    "/Volumes/*",
]

# Что забираем с телефона (Android-пути).
PHONE_SUBDIRS = [
    "DCIM", "Pictures", "Movies", "Download", "Documents", "Music", "Recordings",
    "Alarms", "Notifications", "Podcasts", "Audiobooks", "Ringtones",
    "Telegram", "WhatsApp",
    "Android/media/org.telegram.messenger",
    "Android/media/com.whatsapp",
    "Android/media/com.vk.im",
    "Android/media/com.max.messenger",
]

# Медиа мессенджеров и кэши: по умолчанию НЕ собираем (личная переписка).
FORBIDDEN_PHONE_DIRS = (
    "Android",                 # вся служебная зона приложений
    "Telegram", "WhatsApp", "MAX", "VK", "QwenChat",
    "org.telegram.messenger", "com.whatsapp", "com.vk.im", "com.max.messenger",
    ".thumbnails", ".gs_fs0", ".trashed", ".trash",  # кэши и корзины
)

MESSENGER_SUBDIRS = {
    "Telegram", "WhatsApp",
    "Android/media/org.telegram.messenger",
    "Android/media/com.whatsapp",
    "Android/media/com.vk.im",
    "Android/media/com.max.messenger",
}

# Каталоги, которые не обходим, пока мессенджеры не разрешены явно.
MESSENGER_DIR_NAMES = list(FORBIDDEN_PHONE_DIRS)


# Скриншоты и файлы, чьё имя выдаёт мессенджер (прошивка подписывает их именем приложения).
PHONE_SKIP_GLOBS = [
    "*telegram*", "*whatsapp*", "*viber*", "*signal*", "*threema*",
    "*_vk.*", "*_max.*", "*vkvideo*", "*vkvideo*", "*qwenchat*",
]


def prune_forbidden(conn, source: str = "phone", log=print) -> int:
    """Удалить из базы записи телефона из мессенджеров, чатов и кэшей."""
    rows = conn.execute(
        "SELECT id, path, title FROM documents WHERE source=? AND path IS NOT NULL", (source,)
    ).fetchall()
    dead = []
    for r in rows:
        path = r["path"] or ""
        title = (r["title"] or "").lower()
        if any(f"/{name}/" in path for name in FORBIDDEN_PHONE_DIRS):
            dead.append(r["id"])
            continue
        if any(g.strip("*") in title for g in PHONE_SKIP_GLOBS):
            dead.append(r["id"])
    for start in range(0, len(dead), 500):
        chunk = dead[start:start + 500]
        conn.executemany("DELETE FROM documents WHERE id=?", [(i,) for i in chunk])
    conn.commit()
    if dead:
        log(f"  удалено записей из мессенджеров/кэшей: {len(dead)}")
    return len(dead)



def _resolve_subdirs(cfg: dict, explicit: list[str] | None) -> list[str]:
    """Список папок телефона с учётом настроек и запрета на мессенджеры."""
    phone_cfg = cfg.get("phone") or {}
    subdirs = explicit or phone_cfg.get("subdirs") or PHONE_SUBDIRS
    if not phone_cfg.get("include_messengers", False):
        subdirs = [s for s in subdirs if s not in MESSENGER_SUBDIRS]
    return subdirs


# Признаки того, что это именно телефон, а не флешка.
PHONE_MARKERS = ("DCIM", "Android")


def detect_mounts() -> list[str]:
    """Найти смонтированные телефоны/накопители."""
    candidates: list[str] = []
    for pattern in MOUNT_GLOBS:
        for path in glob.glob(pattern):
            if not os.path.isdir(path):
                continue
            names = set(os.listdir(path)) if os.access(path, os.R_OK) else set()
            if any(marker in names for marker in PHONE_MARKERS) or "/gvfs/" in path:
                candidates.append(path)
    return sorted(set(candidates))


def adb_devices() -> list[str]:
    """Список подключённых adb-устройств (если adb установлен)."""
    if not shutil.which("adb"):
        return []
    try:
        out = subprocess.run(["adb", "devices"], capture_output=True, text=True,
                             timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    devices = []
    for line in out.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    return devices


def adb_pull(subdirs: list[str] | None = None, dest: str = "data/phone",
             log=print) -> str:
    """Скачать папки с телефона через adb в локальный каталог."""
    subdirs = subdirs or PHONE_SUBDIRS
    devices = adb_devices()
    if not devices:
        raise RuntimeError(
            "adb не видит устройство. Включи на телефоне «Отладка по USB» "
            "и подтверди запрос на компьютере, затем проверь: adb devices"
        )
    dest = os.path.abspath(os.path.expanduser(dest))
    os.makedirs(dest, exist_ok=True)
    for sub in subdirs:
        log(f"  adb pull /sdcard/{sub} -> {dest}/{sub}")
        try:
            subprocess.run(
                ["adb", "pull", f"/sdcard/{sub}", os.path.join(dest, sub)],
                capture_output=True, text=True, timeout=60 * 60, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"  не удалось скачать {sub}: {exc}")
    return dest


def _bases(point: str) -> list[str]:
    """Где реально лежат папки телефона.

    У MTP-монтирования часто есть промежуточный уровень («Внутреннее хранилище»),
    поэтому проверяем и сам корень, и его дочерние каталоги.
    """
    candidates = [point]
    try:
        candidates += [os.path.join(point, c) for c in sorted(os.listdir(point))]
    except OSError:
        pass
    interesting = set(PHONE_SUBDIRS) | MESSENGER_SUBDIRS | {"DCIM", "Android"}
    bases = []
    for cand in candidates:
        try:
            names = set(os.listdir(cand))
        except OSError:
            continue
        if names & interesting:
            bases.append(cand)
    return bases or [point]


def collect(conn, cfg: dict, mount: str | None = None, subdirs: list[str] | None = None,
            force: bool = False, log=print, quiet: bool = False) -> dict:
    """Проиндексировать содержимое телефона (метаданные медиа + тексты)."""
    mounts = [mount] if mount else detect_mounts()
    if not mounts:
        if not quiet:
            log("  телефон не найден: подключи кабель, выбери на телефоне «Передача файлов»")
        return {"new": 0, "updated": 0, "same": 0, "skipped": 0, "errors": 0, "mounts": 0}

    work = effective_cfg(cfg, index_media=True)
    work["exclude_name_globs"] = [g for g in work["exclude_name_globs"] if g not in
                                 ("*.jpg", "*.jpeg", "*.png", "*.mp4", "*.mkv")]
    if not (cfg.get("phone") or {}).get("include_messengers", False):
        # Даже при полном обходе корня не заходим в мессенджеры,
        # а файлы с именем мессенджера (скриншоты чатов) не берём вовсе.
        work["exclude_dirs"] = list(dict.fromkeys(
            list(work.get("exclude_dirs", [])) + MESSENGER_DIR_NAMES))
        work["exclude_name_globs"] = list(work["exclude_name_globs"]) + PHONE_SKIP_GLOBS
    subdirs = _resolve_subdirs(cfg, subdirs)
    total = Counter()

    for point in mounts:
        if not quiet:
            log(f"  телефон: {point}")
        for base in _bases(point):
            found_any = False
            for sub in subdirs:
                path = os.path.join(base, *sub.split("/"))
                if os.path.isdir(path):
                    found_any = True
                    if not quiet:
                        log(f"    обход: {sub}")
                    index_tree(conn, path, "phone", work, total, force=force,
                               log=log, quiet=quiet)
            # Совсем ничего не нашли — идём по базе целиком (мессенджеры исключены).
            if not found_any and os.path.isdir(base):
                index_tree(conn, base, "phone", work, total, force=force,
                           log=log, quiet=quiet)
    result = total.as_dict()
    result["mounts"] = len(mounts)
    return result
