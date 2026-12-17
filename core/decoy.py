"""Маска: правдоподобный безобидный архив.

Если в веб-интерфейс введён неверный пароль, открывается ЭТА база — обычные
заметки, конспекты, рецепты, история браузера. Настоящий архив при этом не
открывается вообще.

Важно понимать границу: маска защищает от «посмотрели через плечо / заставили
показать, что у тебя там». От того, кто читает диск, она не защищает — реальная
база лежит рядом файлом (об этом честно скажет `collect.py doctor`).
"""
from __future__ import annotations

import hashlib
import os
import random
from datetime import datetime, timedelta

from . import db

SEED = 20261217

NOTES = [
    ("Список книг на осень", "Хочу прочитать: Стругацкие «Пикник на обочине», "
     "Лем «Солярис», Дойч «Структура реальности». Начать с Лема."),
    ("Рецепт борща", "Свёкла, капуста, картофель, морковь, лук. Бульон варить 40 минут, "
     "свёклу тушить отдельно с томатом, в конце чеснок и зелень."),
    ("План тренировок на неделю", "Пн — бег 5 км, вт — руки, ср — отдых, чт — ноги, "
     "пт — плавание, сб — растяжка, вс — прогулка."),
    ("Что посмотреть", "«Дюна 2», «Оппенгеймер», документалки про космос. "
     "Сериалы отложить до выходных."),
    ("Идеи подарков", "Маме — набор для вышивания. Брату — наушники. "
     "Себе — хороший термос."),
    ("Список покупок", "Молоко, хлеб, сыр, оливковое масло, кофе в зёрнах, стиральный порошок, "
     "лампочка E27."),
    ("Расписание электричек", "На дачу: 7:20, 9:05, 12:40, 17:15. Обратно последняя в 20:10. "
     "Проверить перед поездкой на сайте."),
    ("Домашние дела", "Почистить ноутбук от пыли, разобрать полку с проводами, "
     "полить цветы, поменять фильтр для воды."),
    ("Рецепт сырников", "Творог 400 г, яйцо, мука 3 ложки, сахар. Обжарить по 2 минуты "
     "с каждой стороны, подавать со сметаной."),
    ("Заметка про велосипед", "Смазать цепь, подкачать колёса до 3.5 атм, "
     "проверить тормозные колодки. Записаться в мастерскую в субботу."),
]

NOTES_STUDY = [
    ("Конспект: квадратичная функция", "Вершина параболы x0 = -b/2a. Ось симметрии — "
     "вертикальная прямая через вершину. Ветви вверх при a > 0."),
    ("Конспект: закон Ома", "Сила тока на участке цепи прямо пропорциональна напряжению "
     "и обратно пропорциональна сопротивлению: I = U / R."),
    ("Шпаргалка по SQL", "SELECT ... FROM ... WHERE ... GROUP BY ... HAVING ... ORDER BY. "
     "JOIN бывает INNER, LEFT, RIGHT, FULL. Индексы ускоряют выборку."),
    ("Английский: неправильные глаголы", "go — went — gone, take — took — taken, "
     "write — wrote — written, speak — spoke — spoken."),
    ("История: даты", "1861 — отмена крепостного права. 1961 — полёт Гагарина. "
     "1980 — Олимпиада в Москве."),
    ("Конспект: массивы и списки", "Список — динамический массив. Вставка в середину O(n), "
     "в конец амортизированно O(1). Словарь даёт доступ за O(1) в среднем."),
    ("Конспект: git", "git status, git diff, git add, git commit, git log --oneline. "
     "Ветки: git switch -c имя. Слияние: git merge."),
    ("Задачи 121–123", "Найти вершину параболы, наметить ось симметрии, "
     "построить схематически график. Проверить значения при x = 2,5; -0,5; -3."),
]

BROWSER = [
    ("Погода на неделю", "https://pogoda.example/volgograd"),
    ("Рецепты выпечки — простые рецепты", "https://recipes.example/baking"),
    ("Документация Python — sqlite3", "https://docs.python.org/3/library/sqlite3.html"),
    ("Википедия: полезная статья", "https://ru.wikipedia.org/wiki/Статья"),
    ("Расписание фильмов в кинотеатрах", "https://kino.example/schedule"),
    ("Плейлист: спокойная музыка для работы", "https://music.example/playlist/calm"),
    ("Как ухаживать за комнатными растениями", "https://plants.example/care"),
    ("Курс валют на сегодня", "https://bank.example/rates"),
    ("Маршруты городского транспорта", "https://transport.example/routes"),
    ("Рецепт пиццы на тонком тесте", "https://recipes.example/pizza"),
    ("Документация по systemd — таймеры", "https://freedesktop.example/systemd/timer"),
    ("Астрономия: видимые созвездия в декабре", "https://sky.example/december"),
]

DOCS = [
    ("Инструкция к стиральной машине", "Перед первым запуском снять транспортировочные болты. "
     "Режим «Хлопок 60» — 2 часа 15 минут. Чистить фильтр раз в месяц."),
    ("Гарантийный талон на пылесос", "Срок гарантии 24 месяца с даты покупки. "
     "Сохранять чек. Сервисный центр: ул. Примерная, 15."),
    ("Расписание автобусов", "№12 — каждые 20 минут с 6:00 до 22:00. "
     "№34 — каждые 35 минут. В выходные интервал больше."),
    ("Памятка по экономии электричества", "Заменить лампы на светодиодные, "
     "выключать приборы из розетки, стирать при 30 градусах."),
]

MISC = [
    ("Список дел на неделю", "Позвонить в сервис, забрать посылку, "
     "записаться к стоматологу, оплатить интернет."),
    ("Меню на неделю", "Пн — суп, вт — паста, ср — рыба, чт — котлеты, "
     "пт — пицца, сб — плов, вс — что осталось."),
    ("Расходы за месяц", "Продукты, транспорт, интернет, аптека, книги. "
     "Итог записан в таблицу."),
    ("Список фильмов", "Посмотреть классику: «12 разгневанных мужчин», "
     "«Побег из Шоушенка», «Форрест Гамп»."),
]

PHOTO_NAMES = ["IMG_2024{0:04d}.jpg", "2024{0:02d}{1:02d}_{2:06d}.jpg",
               "IMG_2025{0:04d}.jpg", "2025{0:02d}{1:02d}_{2:06d}.jpg"]
PHOTO_DIRS = ["Изображения/Отпуск", "Изображения/Разное", "Изображения/Природа",
              "Документы/Сканы"]
VIDEO_NAMES = ["VID_2025010{0}.mp4", "VID_2025031{0}.mp4"]
AUDIO_NAMES = ["recording_{0:04d}.m4a", "voice_note_{0:03d}.opus"]


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _doc(source: str, kind: str, path: str, title: str, content: str,
         dt: datetime, size: int | None = None, meta: dict | None = None) -> dict:
    return {
        "source": source,
        "kind": kind,
        "path": path,
        "uri": f"file:{path}",
        "title": title,
        "author": None,
        "created_at": _iso(dt),
        "size": size if size is not None else len(content),
        "mtime": dt.timestamp(),
        "sha1": hashlib.sha1(content.encode("utf-8")).hexdigest(),
        "meta": meta or {},
        "content": content,
    }


def build(db_path: str, scale: float = 1.0, quiet: bool = False,
          home: str | None = None, city: str | None = None) -> dict:
    """Создать (или пересоздать) безобидный архив. Возвращает счётчики.

    home и city нужны для демонстрационных сборок: чтобы на скриншотах не было
    настоящего домашнего пути и города.
    """
    rng = random.Random(SEED)
    conn = db.init(db_path)
    conn.execute("DELETE FROM documents")
    conn.commit()

    home = home or os.path.expanduser("~")
    if city:
        for index, (title, url) in enumerate(BROWSER):
            if "город" in title or "olgograd" in url:
                BROWSER[index] = (title.replace("городе", city).replace("город", city),
                                  url.replace("volgograd", "gorod"))
    start = datetime(2024, 1, 15, 9, 0, 0)
    span_days = (datetime(2026, 12, 1) - start).days

    def when() -> datetime:
        return start + timedelta(days=rng.randint(0, span_days),
                                 minutes=rng.randint(0, 600))

    counts = {"notes": 0, "study": 0, "browser": 0, "docs": 0, "misc": 0,
              "photo": 0, "video": 0, "audio": 0}

    def add_notes(items, folder, kind="text", repeats=None):
        for i in range(int((repeats or len(items)) * scale)):
            title, body = items[i % len(items)]
            suffix = "" if i < len(items) else f" ({i // len(items) + 1})"
            dt = when()
            path = os.path.join(home, "Документы", folder, f"{title}{suffix}.md")
            db.upsert(conn, _doc("files", kind, path, title + suffix, body, dt,
                                 meta={"ext": ".md", "dir": os.path.dirname(path)}))

    add_notes(NOTES, "Заметки", repeats=60)
    counts["notes"] = int(60 * scale)
    add_notes(NOTES_STUDY, "Учёба", repeats=70)
    counts["study"] = int(70 * scale)
    add_notes(DOCS, "Документы", kind="document", repeats=40)
    counts["docs"] = int(40 * scale)
    add_notes(MISC, "Разное", repeats=45)
    counts["misc"] = int(45 * scale)

    for i in range(int(180 * scale)):
        title, url = BROWSER[i % len(BROWSER)]
        dt = when()
        extra = f" — {i // len(BROWSER) + 1}" if i >= len(BROWSER) else ""
        db.upsert(conn, {
            "source": "browser", "kind": "history", "path": None,
            "uri": f"browser:firefox:{url}{extra}",
            "title": title + extra, "author": "default",
            "created_at": _iso(dt), "size": None, "mtime": None, "sha1": None,
            "meta": {"browser": "firefox", "url": url, "visits": rng.randint(1, 9)},
            "content": f"{title}{extra}\n{url}",
        })
    counts["browser"] = int(180 * scale)

    for i in range(int(260 * scale)):
        dt = when()
        name = PHOTO_NAMES[i % len(PHOTO_NAMES)].format(rng.randint(1000, 9999),
                                                        rng.randint(1, 12),
                                                        rng.randint(1, 28),
                                                        rng.randint(100000, 999999))
        folder = PHOTO_DIRS[i % len(PHOTO_DIRS)]
        path = os.path.join(home, folder, name)
        size = rng.randint(700_000, 4_500_000)
        db.upsert(conn, _doc("files", "photo", path, name, "", dt, size=size,
                             meta={"ext": os.path.splitext(name)[1], "dir": os.path.dirname(path)}))
    counts["photo"] = int(260 * scale)

    for i in range(int(24 * scale)):
        dt = when()
        name = VIDEO_NAMES[i % len(VIDEO_NAMES)].format(rng.randint(0, 9))
        path = os.path.join(home, "Видео", name)
        db.upsert(conn, _doc("files", "video", path, name, "", dt,
                             size=rng.randint(20_000_000, 180_000_000),
                             meta={"ext": ".mp4", "dir": os.path.dirname(path)}))
    counts["video"] = int(24 * scale)

    for i in range(int(18 * scale)):
        dt = when()
        name = AUDIO_NAMES[i % len(AUDIO_NAMES)].format(rng.randint(1, 999))
        path = os.path.join(home, "Музыка", name)
        db.upsert(conn, _doc("files", "audio", path, name, "", dt,
                             size=rng.randint(300_000, 9_000_000),
                             meta={"ext": os.path.splitext(name)[1], "dir": os.path.dirname(path)}))
    counts["audio"] = int(18 * scale)

    conn.commit()
    conn.execute("VACUUM")
    total = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    conn.close()
    counts["total"] = total
    if not quiet:
        print(f"Маска создана: {db_path} — {total} безобидных записей")
    return counts


def ensure(db_path: str, quiet: bool = False) -> bool:
    """Создать маску, если её ещё нет."""
    if os.path.exists(db_path):
        return False
    build(db_path, quiet=quiet)
    return True


if __name__ == "__main__":
    import sys
    build(sys.argv[1] if len(sys.argv) > 1 else "data/notes.db")
