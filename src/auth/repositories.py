"""Asynchronous SQLAlchemy repository for the api_key table."""

from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.records import AccessRole
from shared.models.api_key import ApiKey


class ApiKeyRepository:
    """Run api_key queries through sessions owned by the key service."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Keep the session factory used by the key service."""
        self.sessions = sessions

    async def find_active_by_hash(
        self, session: AsyncSession, key_sha256: str
    ) -> ApiKey | None:
        """Fetch the unrevoked key whose secret hashes to this digest."""
        statement = select(ApiKey).where(
            ApiKey.key_sha256 == key_sha256, ApiKey.revoked_at.is_(None)
        )
        return await session.scalar(statement)

    async def insert_key(
        self, session: AsyncSession, name: str, key_sha256: str, role: AccessRole
    ) -> None:
        """Store a new key by its digest."""
        session.add(ApiKey(name=name, key_sha256=key_sha256, role=role.value))
        await session.flush()

    async def revoke_key(self, session: AsyncSession, name: str) -> bool:
        """Mark the named active key revoked and report whether one was."""
        statement = (
            update(ApiKey)
            .where(ApiKey.name == name, ApiKey.revoked_at.is_(None))
            .values(revoked_at=func.now())
            .returning(ApiKey.id)
        )
        return await session.scalar(statement) is not None

    async def list_keys(self, session: AsyncSession) -> Sequence[ApiKey]:
        """List every key, active and revoked, oldest first."""
        statement = select(ApiKey).order_by(ApiKey.created_at, ApiKey.id)
        return (await session.scalars(statement)).all()
