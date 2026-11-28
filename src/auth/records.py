"""Who a request comes from and what that caller may do."""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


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
    picture: str | None = None


@dataclass(frozen=True)
class GoogleIdentity:
    """The claims of a verified Google ID token that sign-in decides on."""

    sub: str
    email: str
    email_verified: bool
    picture: str | None = None


class ActiveSession(BaseModel):
    """What Redis holds under `session:<token_sha256>` while a browser session is active."""

    model_config = ConfigDict(frozen=True)

    user_id: int
    email: str
    role: AccessRole
    picture: str | None = None
