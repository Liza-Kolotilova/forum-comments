"""Учебный форум: Flask + Jinja2, комментарии и уведомления построены на модуле forum_comments."""

import os
import re
import secrets
import sqlite3
import time
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from markupsafe import Markup, escape
from werkzeug.security import check_password_hash, generate_password_hash

from forum_comments import AccessDenied, CommentsService, ForumError, NotFound, Role

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

_HOST_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'student'
);
CREATE TABLE IF NOT EXISTS topics (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id  INTEGER NOT NULL REFERENCES users(id),
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
"""
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
_MENTION_RE = re.compile(r"@([A-Za-z0-9_.-]{3,32})")


class Database:
    """Таблицы самого сайта (пользователи и темы). Комментарии хранит модуль."""

    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript(_HOST_SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def one(self, sql, args=()):
        db = self.connect()
        try:
            row = db.execute(sql, args).fetchone()
        finally:
            db.close()
        return dict(row) if row else None

    def all(self, sql, args=()):
        db = self.connect()
        try:
            rows = db.execute(sql, args).fetchall()
        finally:
            db.close()
        return [dict(r) for r in rows]

    def run(self, sql, args=()):
        db = self.connect()
        try:
            cur = db.execute(sql, args)
            db.commit()
            return cur.lastrowid
        finally:
            db.close()


def create_app(db_path=None, secret_key=None):
    app = Flask(__name__)
    app.secret_key = secret_key or os.environ.get("FORUM_SECRET", "dev-secret-change-me")
    path = db_path or os.environ.get("FORUM_DB", os.path.join(BASE_DIR, "forum.db"))
    db = Database(path)
    # Один сервис модуля на всё приложение. Упоминания @логин ищем в таблице users.
    forum = CommentsService(
        db_path=path,
        user_lookup=lambda name: (
            db.one("SELECT id FROM users WHERE username = ?", (name,)) or {}
        ).get("id"),
    )
    app.extensions["db"] = db
    app.extensions["forum"] = forum

    # ---------- общее: пользователь, CSRF, шаблоны ----------
    @app.before_request
    def load_user():
        g.user = None
        if session.get("user_id"):
            g.user = db.one(
                "SELECT id, username, role FROM users WHERE id = ?", (session["user_id"],)
            )

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            token = session.get("csrf")
            if not token or request.form.get("csrf") != token:
                abort(400, "Неверный CSRF-токен")

    @app.context_processor
    def inject_globals():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        unread = forum.unread_count(g.user) if g.user else 0
        return {"csrf_token": session["csrf"], "user": g.user, "unread": unread}

    @app.template_filter("mentions")
    def mentions_filter(text):
        """Экранирует текст, переносы строк и подсвечивает @упоминания."""
        safe = str(escape(text)).replace("\n", "<br>")
        return Markup(_MENTION_RE.sub(r'<span class="mention">@\1</span>', safe))

    @app.template_filter("dt")
    def dt_filter(ts):
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts))

    def login_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapper

    # ---------- ошибки ----------
    @app.errorhandler(AccessDenied)
    def on_denied(err):
        return render_template("error.html", code=403, message=str(err)), 403

    @app.errorhandler(NotFound)
    def on_not_found(err):
        return render_template("error.html", code=404, message=str(err)), 404

    @app.errorhandler(400)
    def on_bad_request(err):
        return render_template("error.html", code=400, message=err.description), 400

    def get_topic(topic_id):
        topic = db.one(
            "SELECT t.*, u.username AS author FROM topics t JOIN users u ON u.id = t.author_id "
            "WHERE t.id = ?",
            (topic_id,),
        )
        if topic is None:
            raise NotFound("Тема не найдена")
        return topic

    # ---------- вход и регистрация ----------
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            if not _USERNAME_RE.match(username):
                flash("Логин: 3-32 символа (латиница, цифры, _ . -)", "error")
            elif len(password) < 8:
                flash("Пароль должен быть не короче 8 символов", "error")
            elif db.one("SELECT 1 AS x FROM users WHERE username = ?", (username,)):
                flash("Логин уже занят", "error")
            else:
                # Публично регистрируются только студенты.
                db.run(
                    "INSERT INTO users(username, password_hash, role) VALUES (?,?,?)",
                    (username, generate_password_hash(password), Role.STUDENT.value),
                )
                flash("Регистрация успешна. Теперь войдите.", "ok")
                return redirect(url_for("login"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            row = db.one(
                "SELECT id, password_hash FROM users WHERE username = ?",
                (request.form.get("username", "").strip(),),
            )
            if row and check_password_hash(row["password_hash"], request.form.get("password", "")):
                session["user_id"] = row["id"]
                return redirect(url_for("topics"))
            flash("Неверный логин или пароль", "error")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.pop("user_id", None)
        return redirect(url_for("login"))

    # ---------- темы ----------
    @app.get("/")
    def topics():
        rows = db.all(
            "SELECT t.id, t.title, t.created_at, u.username AS author FROM topics t "
            "JOIN users u ON u.id = t.author_id ORDER BY t.id DESC"
        )
        for row in rows:
            row["comments"] = forum.count_comments(row["id"])
        return render_template("topics.html", topics=rows)

    @app.route("/topics/new", methods=["GET", "POST"])
    @login_required
    def topic_new():
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            body = request.form.get("body", "").strip()
            if not title or not body:
                flash("Заполните заголовок и текст темы", "error")
            elif len(title) > 120:
                flash("Заголовок не длиннее 120 символов", "error")
            else:
                topic_id = db.run(
                    "INSERT INTO topics(author_id, title, body, created_at) VALUES (?,?,?,?)",
                    (g.user["id"], title, body, int(time.time())),
                )
                flash("Тема создана", "ok")
                return redirect(url_for("topic", topic_id=topic_id))
        return render_template("topic_new.html")

    @app.get("/topics/<int:topic_id>")
    def topic(topic_id):
        return render_template(
            "topic.html",
            topic=get_topic(topic_id),
            comments=forum.get_comments(topic_id),
            subscribed=forum.is_subscribed(g.user, topic_id) if g.user else False,
        )

    # ---------- комментарии ----------
    @app.post("/topics/<int:topic_id>/comments")
    @login_required
    def comment_add(topic_id):
        topic_row = get_topic(topic_id)
        parent = request.form.get("parent_id", "")
        try:
            forum.add_comment(
                g.user,
                topic_id,
                request.form.get("text", ""),
                topic_owner_id=topic_row["author_id"],
                topic_title=topic_row["title"],
                parent_id=int(parent) if parent.isdigit() else None,
            )
        except ForumError as err:
            if isinstance(err, (AccessDenied, NotFound)):
                raise
            flash(str(err), "error")
        else:
            flash("Комментарий добавлен", "ok")
        return redirect(url_for("topic", topic_id=topic_id))

    @app.route("/comments/<int:comment_id>/edit", methods=["GET", "POST"])
    @login_required
    def comment_edit(comment_id):
        comment = forum.get_comment(comment_id)
        if comment["author_id"] != g.user["id"]:
            raise AccessDenied("Редактировать можно только свой комментарий")
        if request.method == "POST":
            try:
                forum.edit_comment(g.user, comment_id, request.form.get("text", ""))
            except ForumError as err:
                if isinstance(err, (AccessDenied, NotFound)):
                    raise
                flash(str(err), "error")
            else:
                flash("Комментарий изменён", "ok")
                return redirect(url_for("topic", topic_id=comment["topic_id"]) + f"#c{comment_id}")
        return render_template("comment_edit.html", comment=comment)

    @app.post("/comments/<int:comment_id>/delete")
    @login_required
    def comment_delete(comment_id):
        comment = forum.get_comment(comment_id)
        forum.delete_comment(g.user, comment_id)
        flash("Комментарий удалён", "ok")
        return redirect(url_for("topic", topic_id=comment["topic_id"]))

    # ---------- подписка ----------
    @app.post("/topics/<int:topic_id>/subscribe")
    @login_required
    def subscribe(topic_id):
        get_topic(topic_id)
        forum.subscribe(g.user, topic_id)
        flash("Вы подписались на тему", "ok")
        return redirect(url_for("topic", topic_id=topic_id))

    @app.post("/topics/<int:topic_id>/unsubscribe")
    @login_required
    def unsubscribe(topic_id):
        forum.unsubscribe(g.user, topic_id)
        flash("Вы отписались от темы", "ok")
        return redirect(url_for("topic", topic_id=topic_id))

    # ---------- уведомления ----------
    @app.get("/notifications")
    @login_required
    def notifications():
        return render_template("notifications.html", items=forum.list_notifications(g.user))

    @app.post("/notifications/<int:notification_id>/open")
    @login_required
    def notification_open(notification_id):
        item = next(
            (n for n in forum.list_notifications(g.user, limit=1000) if n["id"] == notification_id),
            None,
        )
        forum.mark_read(g.user, notification_id)  # NotFound / AccessDenied обработаются выше
        return redirect(url_for("topic", topic_id=item["topic_id"]) + f"#c{item['comment_id']}")

    @app.post("/notifications/read-all")
    @login_required
    def notifications_read_all():
        count = forum.mark_all_read(g.user)
        flash(f"Прочитано уведомлений: {count}", "ok")
        return redirect(url_for("notifications"))

    return app


if __name__ == "__main__":
    create_app().run(debug=True)
