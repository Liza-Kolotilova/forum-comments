import pytest

from forum_comments import (
    AccessDenied,
    CommentsService,
    NotFound,
    ValidationError,
    has_permission,
)

USERS = {"ivan": 1, "maria": 2, "teach": 3, "mod": 4}


def lookup(name):
    return USERS.get(name)


def actor(name, role="student"):
    return {"id": USERS[name], "username": name, "role": role}


@pytest.fixture
def svc():
    ticks = iter(range(1000, 100000))
    s = CommentsService(":memory:", user_lookup=lookup, clock=lambda: next(ticks))
    yield s
    s.close()


@pytest.fixture
def people():
    return {
        "ivan": actor("ivan"),
        "maria": actor("maria"),
        "teach": actor("teach", "teacher"),
        "mod": actor("mod", "moderator"),
    }


# ---- добавление и дерево комментариев ----
def test_add_comment_and_read_back(svc, people):
    cid = svc.add_comment(people["ivan"], 10, "Первый комментарий")
    roots = svc.get_comments(10)
    assert [c["id"] for c in roots] == [cid]
    assert roots[0]["text"] == "Первый комментарий"
    assert roots[0]["author_name"] == "ivan"


@pytest.mark.parametrize("text", ["", "   ", None, 123, "x" * 2001])
def test_invalid_text_rejected(svc, people, text):
    with pytest.raises(ValidationError):
        svc.add_comment(people["ivan"], 10, text)


def test_replies_build_a_tree(svc, people):
    root = svc.add_comment(people["ivan"], 10, "Вопрос")
    reply = svc.add_comment(people["maria"], 10, "Ответ", parent_id=root)
    svc.add_comment(people["ivan"], 10, "Спасибо", parent_id=reply)
    tree = svc.get_comments(10)
    assert len(tree) == 1
    assert tree[0]["children"][0]["id"] == reply
    assert tree[0]["children"][0]["children"][0]["text"] == "Спасибо"


def test_reply_to_other_topic_comment_rejected(svc, people):
    root = svc.add_comment(people["ivan"], 10, "Вопрос")
    with pytest.raises(ValidationError):
        svc.add_comment(people["maria"], 11, "Ответ", parent_id=root)


def test_reply_to_missing_or_deleted_comment_rejected(svc, people):
    with pytest.raises(NotFound):
        svc.add_comment(people["maria"], 10, "Ответ", parent_id=999)
    root = svc.add_comment(people["ivan"], 10, "Вопрос")
    svc.delete_comment(people["ivan"], root)
    with pytest.raises(ValidationError):
        svc.add_comment(people["maria"], 10, "Ответ", parent_id=root)


def test_invalid_actor_rejected(svc):
    with pytest.raises(ValidationError):
        svc.add_comment({"id": 1}, 10, "Текст")
    with pytest.raises(ValidationError):
        svc.add_comment({"id": 1, "username": "x", "role": "king"}, 10, "Текст")


def test_count_ignores_deleted(svc, people):
    a = svc.add_comment(people["ivan"], 10, "Раз")
    svc.add_comment(people["ivan"], 10, "Два")
    svc.delete_comment(people["ivan"], a)
    assert svc.count_comments(10) == 1


# ---- уведомления ----
def test_topic_owner_is_notified_but_not_about_own_comment(svc, people):
    svc.add_comment(people["maria"], 10, "Комментарий", topic_owner_id=1, topic_title="Тема")
    note = svc.list_notifications(people["ivan"])[0]
    assert note["kind"] == "comment"
    assert "Тема" in note["message"]
    svc.add_comment(people["ivan"], 10, "Сам себе", topic_owner_id=1)
    assert svc.unread_count(people["ivan"]) == 1


def test_reply_notifies_parent_author_once(svc, people):
    root = svc.add_comment(people["ivan"], 10, "Вопрос", topic_owner_id=1)
    svc.add_comment(people["maria"], 10, "Ответ", topic_owner_id=1, parent_id=root)
    notes = svc.list_notifications(people["ivan"])
    assert [n["kind"] for n in notes] == [
        "reply"
    ]  # автор темы и родителя — один человек, письмо одно


def test_mention_notifies_user(svc, people):
    svc.add_comment(people["ivan"], 10, "Привет, @maria, посмотри", topic_title="Flask")
    notes = svc.list_notifications(people["maria"])
    assert [n["kind"] for n in notes] == ["mention"]
    assert "ivan" in notes[0]["message"]


def test_self_unknown_and_repeated_mentions_ignored(svc, people):
    svc.add_comment(people["ivan"], 10, "@ivan @nobody @maria @maria")
    assert svc.unread_count(people["ivan"]) == 0
    assert svc.unread_count(people["maria"]) == 1


def test_mentions_do_nothing_without_lookup(people):
    s = CommentsService(":memory:")
    s.add_comment(people["ivan"], 10, "Привет, @maria")
    assert s.unread_count(people["maria"]) == 0


def test_subscribers_are_notified_until_they_unsubscribe(svc, people):
    svc.subscribe(people["teach"], 10)
    assert svc.is_subscribed(people["teach"], 10)
    svc.add_comment(people["ivan"], 10, "Раз")
    assert svc.unread_count(people["teach"]) == 1
    svc.unsubscribe(people["teach"], 10)
    svc.add_comment(people["ivan"], 10, "Два")
    assert svc.unread_count(people["teach"]) == 1
    svc.subscribe(people["ivan"], 10)
    svc.add_comment(people["ivan"], 10, "Три")
    assert svc.unread_count(people["ivan"]) == 0  # автора не уведомляем


def test_mark_read_and_mark_all_read(svc, people):
    svc.add_comment(people["maria"], 10, "Раз", topic_owner_id=1)
    svc.add_comment(people["maria"], 10, "Два", topic_owner_id=1)
    first = svc.list_notifications(people["ivan"])[-1]
    svc.mark_read(people["ivan"], first["id"])
    assert svc.unread_count(people["ivan"]) == 1
    assert len(svc.list_notifications(people["ivan"], unread_only=True)) == 1
    assert svc.mark_all_read(people["ivan"]) == 1
    assert svc.unread_count(people["ivan"]) == 0


def test_cannot_mark_foreign_or_missing_notification(svc, people):
    svc.add_comment(people["maria"], 10, "Раз", topic_owner_id=1)
    note = svc.list_notifications(people["ivan"])[0]
    with pytest.raises(AccessDenied):
        svc.mark_read(people["maria"], note["id"])
    with pytest.raises(NotFound):
        svc.mark_read(people["ivan"], 999)


# ---- редактирование и удаление ----
def test_author_edits_own_comment(svc, people):
    cid = svc.add_comment(people["ivan"], 10, "Старый текст")
    updated = svc.edit_comment(people["ivan"], cid, "Новый текст")
    assert updated["text"] == "Новый текст"
    assert updated["edited"] is True


def test_cannot_edit_foreign_or_deleted_comment(svc, people):
    cid = svc.add_comment(people["ivan"], 10, "Текст")
    with pytest.raises(AccessDenied):
        svc.edit_comment(people["maria"], cid, "Взлом")
    with pytest.raises(AccessDenied):
        svc.edit_comment(people["mod"], cid, "Модератор тоже не правит чужое")
    svc.delete_comment(people["ivan"], cid)
    with pytest.raises(ValidationError):
        svc.edit_comment(people["ivan"], cid, "Поздно")


def test_author_and_staff_delete_but_students_cannot(svc, people):
    mine = svc.add_comment(people["ivan"], 10, "Моё")
    svc.delete_comment(people["ivan"], mine)
    other = svc.add_comment(people["ivan"], 10, "Чужое")
    with pytest.raises(AccessDenied):
        svc.delete_comment(people["maria"], other)
    svc.delete_comment(people["teach"], other)
    assert all(c["deleted"] for c in svc.get_comments(10))


def test_deleted_comment_hides_text_and_removes_notifications(svc, people):
    cid = svc.add_comment(people["maria"], 10, "Спорное", topic_owner_id=1)
    assert svc.unread_count(people["ivan"]) == 1
    svc.delete_comment(people["mod"], cid)
    assert svc.get_comments(10)[0]["text"] == ""
    assert svc.unread_count(people["ivan"]) == 0


def test_delete_missing_comment(svc, people):
    with pytest.raises(NotFound):
        svc.delete_comment(people["mod"], 999)


def test_permission_matrix():
    assert has_permission("student", "comment:write")
    assert not has_permission("student", "comment:delete_any")
    assert has_permission("teacher", "comment:delete_any")
    assert has_permission("moderator", "comment:delete_any")
