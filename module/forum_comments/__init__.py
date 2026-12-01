"""forum_comments - модуль комментариев и уведомлений для учебного форума."""

from .errors import AccessDenied, ForumError, NotFound, ValidationError
from .roles import ROLE_PERMISSIONS, Permission, Role, has_permission
from .service import CommentsService

__version__ = "0.1.0"

__all__ = [
    "CommentsService",
    "Role",
    "Permission",
    "ROLE_PERMISSIONS",
    "has_permission",
    "ForumError",
    "ValidationError",
    "AccessDenied",
    "NotFound",
]
