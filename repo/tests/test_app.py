import pytest

from app import create_app
from seed import seed


@pytest.fixture
def app(tmp_path):
    app = create_app(db_path=str(tmp_path / "forum.db"), secret_key="test")
    seed(app)
    return app


class Browser:
    """Обёртка над test client: сама подставляет CSRF-токен в POST."""

    def __init__(self, client):
        self.c = client

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, data=None, **kw):
        self.c.get("/login")  # создаёт csrf в сессии
        with self.c.session_transaction() as s:
            token = s["csrf"]
        return self.c.post(url, data={**(data or {}), "csrf": token}, **kw)

    def login(self, username, password="student12345"):
        return self.post("/login", {"username": username, "password": password})


def new_web(app, username=None, password="student12345"):
    web = Browser(app.test_client())
    if username:
        web.login(username, password)
    return web


# в seed: пользователи 1 moderator, 2 teacher, 3 ivan, 4 maria; темы 1 (ivan), 2 (maria)


def test_register_and_login(app):
    web = new_web(app)
    r = web.post("/register", {"username": "petr", "password": "password1"})
    assert r.status_code == 302
    web.login("petr", "password1")
    assert "petr" in web.get("/").get_data(as_text=True)


def test_wrong_password_and_short_password(app):
    web = new_web(app)
    assert "Неверный логин или пароль" in web.login("ivan", "bad").get_data(as_text=True)
    r = web.post("/register", {"username": "petr", "password": "123"})
    assert "не короче 8" in r.get_data(as_text=True)


def test_topics_page_is_public(app):
    page = new_web(app).get("/").get_data(as_text=True)
    assert "Как оформить отчёт по практике?" in page


def test_comment_requires_login_and_csrf(app):
    web = new_web(app)
    r = web.post("/topics/1/comments", {"text": "Привет"})
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    r = app.test_client().post("/login", data={"username": "ivan", "password": "student12345"})
    assert r.status_code == 400


def test_add_comment_and_see_it(app):
    web = new_web(app, "maria")
    web.post("/topics/1/comments", {"text": "Нужны введение и заключение"})
    page = web.get("/topics/1").get_data(as_text=True)
    assert "Нужны введение и заключение" in page


def test_comment_text_is_escaped(app):
    web = new_web(app, "maria")
    web.post("/topics/1/comments", {"text": "<script>alert(1)</script>"})
    page = web.get("/topics/1").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_topic_author_gets_notification_and_opens_it(app):
    maria, ivan = new_web(app, "maria"), new_web(app, "ivan")
    maria.post("/topics/1/comments", {"text": "Ответ по теме"})
    page = ivan.get("/notifications").get_data(as_text=True)
    assert "прокомментировал(а) вашу тему" in page
    r = ivan.post("/notifications/1/open")
    assert r.status_code == 302 and "/topics/1#c1" in r.headers["Location"]
    assert "Уведомления <span" not in ivan.get("/").get_data(as_text=True)  # счётчик исчез


def test_reply_and_mention_notifications(app):
    maria, ivan = new_web(app, "maria"), new_web(app, "ivan")
    maria.post("/topics/1/comments", {"text": "Привет, @teacher, посмотрите"})
    ivan.post("/topics/1/comments", {"text": "Согласен", "parent_id": "1"})
    teacher = new_web(app, "teacher", "teacher12345")
    assert "упомянул(а) вас" in teacher.get("/notifications").get_data(as_text=True)
    assert "ответил(а) на ваш комментарий" in maria.get("/notifications").get_data(as_text=True)


def test_subscription_flow(app):
    teacher, ivan = new_web(app, "teacher", "teacher12345"), new_web(app, "ivan")
    teacher.post("/topics/2/subscribe")
    ivan.post("/topics/2/comments", {"text": "Тоже интересно"})
    assert "на которую вы подписаны" in teacher.get("/notifications").get_data(as_text=True)


def test_student_cannot_edit_or_delete_foreign_comment(app):
    ivan, maria = new_web(app, "ivan"), new_web(app, "maria")
    ivan.post("/topics/1/comments", {"text": "Мой комментарий"})
    assert maria.get("/comments/1/edit").status_code == 403
    assert maria.post("/comments/1/delete").status_code == 403


def test_author_edits_and_moderator_deletes(app):
    ivan, mod = new_web(app, "ivan"), new_web(app, "moderator", "moderator12345")
    ivan.post("/topics/1/comments", {"text": "Старый текст"})
    ivan.post("/comments/1/edit", {"text": "Новый текст"})
    page = ivan.get("/topics/1").get_data(as_text=True)
    assert "Новый текст" in page and "изменён" in page
    assert mod.post("/comments/1/delete").status_code == 302
    assert "[комментарий удалён]" in mod.get("/topics/1").get_data(as_text=True)


def test_empty_comment_shows_error(app):
    web = new_web(app, "ivan")
    r = web.post("/topics/1/comments", {"text": "   "}, follow_redirects=True)
    assert "не может быть пустым" in r.get_data(as_text=True)


def test_create_topic(app):
    web = new_web(app, "ivan")
    r = web.post("/topics/new", {"title": "Новая тема", "body": "Текст темы"})
    assert r.status_code == 302 and "/topics/3" in r.headers["Location"]
    assert "Новая тема" in web.get("/").get_data(as_text=True)


def test_missing_topic_404(app):
    assert new_web(app).get("/topics/999").status_code == 404
