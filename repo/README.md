# Учебный форум: комментарии и уведомления

![CI](https://github.com/ЛОГИН/forum-comments/actions/workflows/ci.yml/badge.svg)
![Coverage](https://img.shields.io/badge/coverage-95%25-brightgreen)
![Python](https://img.shields.io/badge/python-3.12-blue)

Учебная практика УП 02.02, тема 4: **модуль комментариев и уведомлений для учебного форума**.
В репозитории лежит сам модуль `forum_comments` и сайт на Flask и Jinja2, на котором он показан.

## Возможности

- комментарии к темам форума с ответами (дерево любой глубины);
- редактирование своих комментариев, удаление (автором, преподавателем и модератором);
- уведомления: ответ на ваш комментарий, комментарий к вашей теме, упоминание `@логин`,
  новый комментарий в теме, на которую вы подписаны;
- подписка на тему, счётчик непрочитанных, «отметить все прочитанными».

## Архитектура

```
Браузер  ->  Flask (src/app.py, шаблоны Jinja2)  ->  CommentsService (src/forum_comments)  ->  SQLite
```

```
.
├── .github/            # CI, шаблоны PR и Issue, CODEOWNERS
├── src/
│   ├── app.py          # маршруты Flask, пользователи и темы форума
│   ├── seed.py         # демо-пользователи и темы
│   ├── forum_comments/ # модуль (комментарии, уведомления, подписки, роли)
│   ├── templates/      # Jinja2
│   └── static/
├── tests/              # тесты модуля и сайта
├── docs/               # ER, UML, требования, QA, ретроспектива
├── CHANGELOG.md
└── requirements.txt
```

Схема данных и диаграммы: [ER](docs/er_diagram.drawio), [Use Case](docs/usecase_diagram.png),
[Sequence](docs/sequence_diagram.png), [нефункциональные требования](docs/nonfunctional_requirements.md).

## Как подключён модуль

Папка `forum_comments/` скопирована в `src/` рядом с `app.py`. Сайт хранит пользователей и темы
сам, а комментарии, уведомления и подписки ведёт модуль (в том же файле SQLite). В `app.py`
создаётся один сервис, и маршруты вызывают его методы:

```python
from forum_comments import CommentsService

forum = CommentsService(db_path="forum.db", user_lookup=find_user_id)

# комментарий (автор темы получит уведомление, упомянутые через @ тоже)
forum.add_comment(g.user, topic_id, text, topic_owner_id=topic["author_id"], topic_title=topic["title"])
forum.get_comments(topic_id)                     # дерево комментариев для шаблона
forum.unread_count(g.user)                       # красный счётчик в шапке
forum.list_notifications(g.user)                 # страница «Уведомления»
```

Права проверяет модуль: чужой комментарий нельзя изменить или удалить без нужной роли
(исключение `AccessDenied` превращается в страницу 403). Страница редактирования дополнительно
сама проверяет автора, чтобы сразу показать 403.

## Запуск

```bash
pip install -r requirements.txt
python src/seed.py      # демо-пользователи и темы, один раз
python src/app.py       # http://127.0.0.1:5000
```

| Роль        | Логин       | Пароль           |
|-------------|-------------|------------------|
| Модератор   | `moderator` | `moderator12345` |
| Преподаватель | `teacher` | `teacher12345`   |
| Студент     | `ivan`      | `student12345`   |
| Студент     | `maria`     | `student12345`   |

Это тестовые данные для демонстрации.

## Тесты и проверка стиля

```bash
pytest --cov=src          # 39 тестов, покрытие 95 %
flake8 src tests
black --check src tests
isort --check-only src tests
```

Перед коммитом: `pre-commit install`, после этого проверки запускаются автоматически.

## Скриншоты

| Темы | Обсуждение |
|------|------------|
| ![topics](docs/screenshots/topics.jpg) | ![topic](docs/screenshots/topic_comments.jpg) |

| Уведомления | Новая тема |
|-------------|------------|
| ![notifications](docs/screenshots/notifications.jpg) | ![new topic](docs/screenshots/topic_new.jpg) |

## Процесс

Ветка на задачу `feature/<номер issue>-короткое-имя`, PR по шаблону, ревью у второго участника,
слияние в `main` только после зелёного CI. Версии и изменения: [CHANGELOG](CHANGELOG.md).
