"""Asynchronous SQLAlchemy repositories for the api_key, app_user and user_session tables."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.records import AccessRole
from shared.models.api_key import ApiKey
from shared.models.user import AppUser, UserSession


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


class UserRepository:
    """Run app_user queries through sessions owned by the user service."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Keep the session factory used by the user service."""
        self.sessions = sessions

    async def find_by_email(self, session: AsyncSession, email: str) -> AppUser | None:
        """Fetch the user with this lowercase email, locked until the transaction ends."""
        statement = select(AppUser).where(AppUser.email == email).with_for_update()
        return await session.scalar(statement)

    async def find_by_sub(
        self, session: AsyncSession, google_sub: str
    ) -> AppUser | None:
        """Fetch the user already linked to this Google account, locked likewise."""
        statement = (
            select(AppUser).where(AppUser.google_sub == google_sub).with_for_update()
        )
        return await session.scalar(statement)

    async def insert_user(
        self,
        session: AsyncSession,
        email: str,
        role: AccessRole,
        google_sub: str | None = None,
    ) -> AppUser:
        """Store a user, linked to a Google account when its sub is already known."""
        user = AppUser(email=email, role=role.value, google_sub=google_sub)
        session.add(user)
        await session.flush()
        return user

    async def list_users(self, session: AsyncSession) -> Sequence[AppUser]:
        """List every user, enabled and disabled, oldest first."""
        statement = select(AppUser).order_by(AppUser.created_at, AppUser.id)
        return (await session.scalars(statement)).all()


class UserSessionRepository:
    """Run user_session queries inside the session service's transactions."""

    async def insert_session(
        self,
        session: AsyncSession,
        user_id: int,
        token_sha256: str,
        lifetime: timedelta,
        client_ip: IPv4Address | IPv6Address | None,
        user_agent: str | None,
    ) -> None:
        """Record a login that expires a fixed lifetime from now."""
        session.add(
            UserSession(
                user_id=user_id,
                token_sha256=token_sha256,
                expires_at=datetime.now(UTC) + lifetime,
                client_ip=client_ip,
                user_agent=user_agent,
            )
        )
        await session.flush()

    async def revoke_session(self, session: AsyncSession, token_sha256: str) -> None:
        """Stamp one unrevoked login as ended now."""
        statement = (
            update(UserSession)
            .where(
                UserSession.token_sha256 == token_sha256,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
        )
        await session.execute(statement)

    async def revoke_active_for_user(
        self, session: AsyncSession, user_id: int
    ) -> Sequence[str]:
        """End every unexpired, unrevoked login of a user and return their digests."""
        statement = (
            update(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > func.now(),
            )
            .values(revoked_at=func.now())
            .returning(UserSession.token_sha256)
        )
        return (await session.scalars(statement)).all()
