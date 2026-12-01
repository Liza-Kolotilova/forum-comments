"""Исключения модуля."""


class ForumError(Exception):
    """Базовое исключение модуля."""


class ValidationError(ForumError):
    """Некорректные входные данные."""


class AccessDenied(ForumError):
    """Недостаточно прав."""


class NotFound(ForumError):
    """Комментарий или уведомление не найдено."""
