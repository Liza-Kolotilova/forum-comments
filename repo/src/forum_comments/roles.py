"""Роли и права на действия с комментариями."""

from enum import Enum


class Role(str, Enum):
    STUDENT = "student"
    TEACHER = "teacher"
    MODERATOR = "moderator"


class Permission(str, Enum):
    COMMENT_WRITE = "comment:write"
    COMMENT_EDIT_OWN = "comment:edit_own"
    COMMENT_DELETE_OWN = "comment:delete_own"
    COMMENT_DELETE_ANY = "comment:delete_any"


# Матрица «роль -> набор прав». Меняйте здесь, если нужны другие правила.
ROLE_PERMISSIONS = {
    Role.STUDENT: {
        Permission.COMMENT_WRITE,
        Permission.COMMENT_EDIT_OWN,
        Permission.COMMENT_DELETE_OWN,
    },
    Role.TEACHER: {
        Permission.COMMENT_WRITE,
        Permission.COMMENT_EDIT_OWN,
        Permission.COMMENT_DELETE_OWN,
        Permission.COMMENT_DELETE_ANY,
    },
    Role.MODERATOR: set(Permission),
}


def has_permission(role, permission):
    """True, если у роли есть право."""
    return Permission(permission) in ROLE_PERMISSIONS[Role(role)]
