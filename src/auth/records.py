"""Who a request comes from and what that caller may do."""

from dataclasses import dataclass
from enum import StrEnum


class AccessRole(StrEnum):
    """Permission level held by an authenticated caller."""

    ADMIN = "admin"
    UPLOADER = "uploader"
    USER = "user"


@dataclass(frozen=True)
class Principal:
    """The authenticated caller of one request, named without its secret."""

    name: str
    role: AccessRole
