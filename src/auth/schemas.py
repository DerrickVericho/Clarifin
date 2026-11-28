"""HTTP response bodies of the auth endpoints."""

from pydantic import BaseModel

from auth.records import AccessRole


class SignedInUser(BaseModel):
    """The person behind the session cookie."""

    email: str
    role: AccessRole
    picture: str | None
