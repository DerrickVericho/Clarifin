"""Issue, check and revoke API keys; the server only ever sees their SHA-256."""

import hashlib
import secrets
from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.errors import (
    ApiKeyNameTakenException,
    ApiKeyNotFoundException,
    AuthUnavailableException,
    InvalidApiKeyNameException,
    UnauthenticatedException,
)
from auth.records import AccessRole, Principal
from auth.repositories import ApiKeyRepository
from shared.config.db import is_database_unavailable
from shared.models.api_key import ApiKey

SECRET_BYTES = 32
UNIQUE_VIOLATION = "23505"


class ApiKeyService:
    """Manage and check API keys using the configured database."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Keep the repository every key operation runs through."""
        self.repository = ApiKeyRepository(sessions)

    async def issue_key(self, name: str, role: AccessRole) -> str:
        """Store a new key and return its secret, which is never retrievable again."""
        if not name.strip():
            raise InvalidApiKeyNameException()

        secret = secrets.token_urlsafe(SECRET_BYTES)

        try:
            async with self.repository.sessions() as session, session.begin():
                await self.repository.insert_key(
                    session, name, hash_secret(secret), role
                )
        except IntegrityError as exc:
            # The secret is fresh randomness, so a unique violation means the name.
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise ApiKeyNameTakenException() from exc
            raise

        return secret

    async def authenticate(self, secret: str) -> Principal:
        """Resolve an API key secret to its caller, rejecting unknown and revoked keys."""
        try:
            async with self.repository.sessions() as session:
                stored = await self.repository.find_active_by_hash(
                    session, hash_secret(secret)
                )
        except Exception as exc:
            if is_database_unavailable(exc):
                raise AuthUnavailableException() from exc
            raise

        if stored is None:
            raise UnauthenticatedException()

        return Principal(name=stored.name, role=AccessRole(stored.role))

    async def revoke_key(self, name: str) -> None:
        """Revoke the named active key so it stops authenticating immediately."""
        async with self.repository.sessions() as session, session.begin():
            revoked = await self.repository.revoke_key(session, name)

        if not revoked:
            raise ApiKeyNotFoundException()

    async def list_keys(self) -> Sequence[ApiKey]:
        """List every key with its role and revocation time, never its secret."""
        async with self.repository.sessions() as session:
            return await self.repository.list_keys(session)


def hash_secret(secret: str) -> str:
    """Return the lowercase hex SHA-256 under which a secret is stored."""
    return hashlib.sha256(secret.encode()).hexdigest()
