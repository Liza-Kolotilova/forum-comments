
"""Сервис комментариев и уведомлений для учебного форума."""

import re
import sqlite3
import threading
import time

from .errors import AccessDenied, NotFound, ValidationError
from .roles import Permission, Role, has_permission

_SCHEMA = """
CREATE TABLE IF NOT EXISTS comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id    INTEGER NOT NULL,
    parent_id   INTEGER REFERENCES comments(id),
    author_id   INTEGER NOT NULL,
    author_name TEXT NOT NULL,
    text        TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    edited_at   INTEGER,
    deleted     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_comments_topic ON comments(topic_id);
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    kind       TEXT NOT NULL,
    topic_id   INTEGER NOT NULL,
    comment_id INTEGER NOT NULL REFERENCES comments(id),
    message    TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    is_read    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read);
CREATE TABLE IF NOT EXISTS subscriptions (
    user_id  INTEGER NOT NULL,
    topic_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, topic_id)
);
"""

_MENTION_RE = re.compile(r"@([A-Za-z0-9_.-]{3,32})")


class CommentsService:
    """Комментарии к темам форума и уведомления пользователям.

    :param db_path: путь к SQLite-файлу или ":memory:".
    :param user_lookup: функция «логин -> id пользователя или None». Нужна только для
        упоминаний @логин. Если не передана, упоминания не создают уведомлений.
    :param clock: функция текущего времени в секундах (для тестов можно подменить).
    """

    def __init__(self, db_path=":memory:", user_lookup=None, clock=time.time):
        self._lookup = user_lookup
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._db.commit()

    # ---------- комментарии ----------
    def add_comment(
        self,
        actor,
        topic_id,
        text,
        topic_owner_id=None,
        topic_title="",
        parent_id=None,
    ):
        """Добавляет комментарий и создаёт уведомления. Возвращает id комментария."""
        self._check_actor(actor)
        self._require(actor, Permission.COMMENT_WRITE)
        text = self._clean_text(text)

        if not isinstance(topic_id, int) or topic_id < 1:
            raise ValidationError("Некорректный номер темы")

        if parent_id is not None:
            parent = self._get(parent_id)
            if parent["deleted"]:
                raise ValidationError("Нельзя ответить на удалённый комментарий")
            if parent["topic_id"] != topic_id:
                raise ValidationError("Родительский комментарий относится к другой теме")

        title = topic_title or f"№{topic_id}"

        with self._lock:
            cur = self._db.execute(
                "INSERT INTO comments(topic_id, parent_id, author_id, author_name, text, "
                "created_at) "
                "VALUES (?,?,?,?,?,?)",
                (
                    topic_id,
                    parent_id,
                    actor["id"],
                    actor["username"],
                    text,
                    int(self._clock()),
                ),
            )
            comment_id = cur.lastrowid
            recipients = self._recipients(
                actor, topic_id, text, topic_owner_id, parent_id
            )

            for user_id, kind in recipients.items():
                self._db.execute(
                    "INSERT INTO notifications(user_id, kind, topic_id, comment_id, message, "
                    "created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (
                        user_id,
                        kind,
                        topic_id,
                        comment_id,
                        self._message(kind, actor["username"], title),
                        int(self._clock()),
                    ),
                )

            self._db.commit()

        return comment_id

    def get_comment(self, comment_id):
        row = self._get(comment_id)
        return self._public(row)

    def get_comments(self, topic_id):
        """Все комментарии темы в виде дерева: у каждого есть список children."""
        rows = self._db.execute(
            "SELECT * FROM comments WHERE topic_id = ? ORDER BY id",
            (topic_id,),
        ).fetchall()

        nodes = {
            r["id"]: dict(self._public(r), children=[])
            for r in rows
        }
        roots = []

        for r in rows:
            node = nodes[r["id"]]
            if r["parent_id"] in nodes:
                nodes[r["parent_id"]]["children"].append(node)
            else:
                roots.append(node)

        return roots

    def count_comments(self, topic_id):
        row = self._db.execute(
            "SELECT COUNT(*) AS n FROM comments WHERE topic_id = ? AND deleted = 0",
            (topic_id,),
        ).fetchone()
        return row["n"]

    def edit_comment(self, actor, comment_id, text):
        self._check_actor(actor)
        row = self._get(comment_id)

        if row["deleted"]:
            raise ValidationError("Нельзя редактировать удалённый комментарий")

        if row["author_id"] != actor["id"] or not has_permission(
            actor["role"], Permission.COMMENT_EDIT_OWN
        ):
            raise AccessDenied("Редактировать можно только свой комментарий")

        text = self._clean_text(text)

        with self._lock:
            self._db.execute(
                "UPDATE comments SET text = ?, edited_at = ? WHERE id = ?",
                (text, int(self._clock()), comment_id),
            )
            self._db.commit()

        return self.get_comment(comment_id)

    def delete_comment(self, actor, comment_id):
        self._check_actor(actor)
        row = self._get(comment_id)
        own = row["author_id"] == actor["id"]
        needed = Permission.COMMENT_DELETE_OWN if own else Permission.COMMENT_DELETE_ANY
        self._require(actor, needed)

        with self._lock:
            self._db.execute(
                "UPDATE comments SET deleted = 1, text = '' WHERE id = ?",
                (comment_id,),
            )
            self._db.execute(
                "DELETE FROM notifications WHERE comment_id = ?",
                (comment_id,),
            )
            self._db.commit()

    # ---------- подписки ----------
    def subscribe(self, actor, topic_id):
        self._check_actor(actor)

        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO subscriptions(user_id, topic_id) VALUES (?,?)",
                (actor["id"], topic_id),
            )
            self._db.commit()

    def unsubscribe(self, actor, topic_id):
        self._check_actor(actor)

        with self._lock:
            self._db.execute(
                "DELETE FROM subscriptions WHERE user_id = ? AND topic_id = ?",
                (actor["id"], topic_id),
            )
            self._db.commit()

    def is_subscribed(self, actor, topic_id):
        row = self._db.execute(
            "SELECT 1 FROM subscriptions WHERE user_id = ? AND topic_id = ?",
            (actor["id"], topic_id),
        ).fetchone()
        return row is not None

    # ---------- уведомления ----------
    def list_notifications(self, actor, unread_only=False, limit=50):
        self._check_actor(actor)
        sql = "SELECT * FROM notifications WHERE user_id = ?"

        if unread_only:
            sql += " AND is_read = 0"

        sql += " ORDER BY id DESC LIMIT ?"
        rows = self._db.execute(sql, (actor["id"], limit)).fetchall()

        return [dict(r, is_read=bool(r["is_read"])) for r in rows]

    def unread_count(self, actor):
        row = self._db.execute(
            "SELECT COUNT(*) AS n FROM notifications WHERE user_id = ? AND is_read = 0",
            (actor["id"],),
        ).fetchone()
        return row["n"]

    def mark_read(self, actor, notification_id):
        self._check_actor(actor)
        row = self._db.execute(
            "SELECT user_id FROM notifications WHERE id = ?",
            (notification_id,),
        ).fetchone()

        if row is None:
            raise NotFound("Уведомление не найдено")

        if row["user_id"] != actor["id"]:
            raise AccessDenied("Это уведомление другого пользователя")

        with self._lock:
            self._db.execute(
                "UPDATE notifications SET is_read = 1 WHERE id = ?",
                (notification_id,),
            )
            self._db.commit()

    def mark_all_read(self, actor):
        self._check_actor(actor)

        with self._lock:
            cur = self._db.execute(
                "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0",
                (actor["id"],),
            )
            self._db.commit()
            return cur.rowcount

    def close(self):
        self._db.close()

    # ---------- служебное ----------
    def _recipients(self, actor, topic_id, text, topic_owner_id, parent_id):
        """Кому отправить уведомление. Приоритет типов: ответ, упоминание, комментарий, подписка."""
        result = {}

        def add(user_id, kind):
            if user_id is not None and user_id != actor["id"] and user_id not in result:
                result[user_id] = kind

        if parent_id is not None:
            add(self._get(parent_id)["author_id"], "reply")

        if self._lookup is not None:
            for name in dict.fromkeys(_MENTION_RE.findall(text)):
                add(self._lookup(name), "mention")

        add(topic_owner_id, "comment")

        rows = self._db.execute(
            "SELECT user_id FROM subscriptions WHERE topic_id = ?",
            (topic_id,),
        ).fetchall()

        for r in rows:
            add(r["user_id"], "subscription")

        return result

    @staticmethod
    def _message(kind, name, title):
        if kind == "reply":
            return f"{name} ответил(а) на ваш комментарий в теме «{title}»"
        if kind == "mention":
            return f"{name} упомянул(а) вас в теме «{title}»"
        if kind == "comment":
            return f"{name} прокомментировал(а) вашу тему «{title}»"
        return f"Новый комментарий от {name} в теме «{title}», на которую вы подписаны"

    @staticmethod
    def _clean_text(text):
        text = (text or "").strip() if isinstance(text, str) else ""

        if not text:
            raise ValidationError("Комментарий не может быть пустым")

        if len(text) > 2000:
            raise ValidationError("Комментарий не длиннее 2000 символов")

        return text

    def _get(self, comment_id):
        row = self._db.execute(
            "SELECT * FROM comments WHERE id = ?",
            (comment_id,),
        ).fetchone()

        if row is None:
            raise NotFound("Комментарий не найден")

        return row

    @staticmethod
    def _public(row):
        return {
            "id": row["id"],
            "topic_id": row["topic_id"],
            "parent_id": row["parent_id"],
            "author_id": row["author_id"],
            "author_name": row["author_name"],
            "text": "" if row["deleted"] else row["text"],
            "created_at": row["created_at"],
            "edited": row["edited_at"] is not None,
            "deleted": bool(row["deleted"]),
        }

    @staticmethod
    def _check_actor(actor):
        try:
            Role(actor["role"])
            ok = isinstance(actor["id"], int) and bool(actor["username"])
        except (KeyError, TypeError, ValueError):
            ok = False

        if not ok:
            raise ValidationError(
                "Некорректный пользователь (нужны id, username, role)"
            )

    @staticmethod
    def _require(actor, permission):
        if not has_permission(actor["role"], permission):
            raise AccessDenied(f"Нет права {Permission(permission).value}")
