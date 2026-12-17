"""Пароль владельца архива: хранение хешем и проверка.

Открытый пароль на диске не держим: в config.json лежит строка вида
`pbkdf2_sha256$200000$<соль>$<хеш>`. Подбор затруднён числом итераций,
сравнение — постоянное по времени.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

ALGO = "pbkdf2_sha256"
ITERATIONS = 200_000
MIN_LENGTH = 6
RECOMMENDED_LENGTH = 10


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    """Сделать строку для хранения пароля."""
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "{}${}${}${}".format(
        ALGO, iterations,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(derived).decode("ascii"),
    )


def is_hash(value: str) -> bool:
    return bool(value) and value.startswith(ALGO + "$")


def verify(password: str, stored: str) -> bool:
    """Совпадает ли пароль с сохранённым хешем."""
    try:
        algo, iterations, salt_b64, hash_b64 = stored.split("$")
        if algo != ALGO:
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                      salt, int(iterations))
        return hmac.compare_digest(derived, expected)
    except (ValueError, TypeError):
        return False


def check_strength(password: str) -> str | None:
    """Вернуть текст проблемы или None, если пароль приемлем."""
    if len(password) < MIN_LENGTH:
        return f"Слишком короткий пароль: нужно минимум {MIN_LENGTH} символов."
    if password.strip() != password:
        return "Пароль не должен начинаться или заканчиваться пробелом."
    if len(set(password)) < 4:
        return "Слишком простой пароль: используй разные символы."
    return None
