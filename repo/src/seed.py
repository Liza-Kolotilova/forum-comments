"""Создаёт демонстрационных пользователей и темы: python src/seed.py"""

import time

from werkzeug.security import generate_password_hash

from app import create_app

DEMO_USERS = [
    ("moderator", "moderator12345", "moderator"),
    ("teacher", "teacher12345", "teacher"),
    ("ivan", "student12345", "student"),
    ("maria", "student12345", "student"),
]

DEMO_TOPICS = [
    (
        "ivan",
        "Как оформить отчёт по практике?",
        "Подскажите, какие разделы нужны в отчёте и как оформлять приложения.",
    ),
    (
        "maria",
        "Вопрос по Flask и шаблонам Jinja2",
        "Не получается наследовать шаблон base.html. Что я делаю не так?",
    ),
]


def seed(app):
    db = app.extensions["db"]
    created = []
    for username, password, role in DEMO_USERS:
        if not db.one("SELECT 1 AS x FROM users WHERE username = ?", (username,)):
            db.run(
                "INSERT INTO users(username, password_hash, role) VALUES (?,?,?)",
                (username, generate_password_hash(password), role),
            )
            created.append(username)
    if not db.one("SELECT 1 AS x FROM topics"):
        for author, title, body in DEMO_TOPICS:
            user = db.one("SELECT id FROM users WHERE username = ?", (author,))
            db.run(
                "INSERT INTO topics(author_id, title, body, created_at) VALUES (?,?,?,?)",
                (user["id"], title, body, int(time.time())),
            )
        created.append("темы")
    return created


if __name__ == "__main__":
    done = seed(create_app())
    print("Создано:", ", ".join(done) if done else "ничего (данные уже есть)")
