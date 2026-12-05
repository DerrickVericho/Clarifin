"""API keys, Google sign-up and sign-in, and browser sessions.

The server only ever stores the SHA-256 of a key or session token.
"""

import hashlib
import secrets
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv6Address, ip_address

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.errors import (
    ApiKeyNameTakenException,
    ApiKeyNotFoundException,
    AuthUnavailableException,
    InvalidApiKeyNameException,
    InvalidEmailException,
    LoginRejectedException,
    UnauthenticatedException,
    UserEmailTakenException,
    UserNotFoundException,
)
from auth.records import AccessRole, ActiveSession, GoogleIdentity, Principal
from auth.repositories import ApiKeyRepository, UserRepository, UserSessionRepository
from shared.config.db import is_database_unavailable
from shared.models.api_key import ApiKey
from shared.models.user import AppUser

SECRET_BYTES = 32
# Marks a leaked key as Clarifin's to a reader or a secret scanner. Keys issued before the
# prefix still authenticate, because lookup is by the digest of the whole string.
API_KEY_PREFIX = "clf_"
UNIQUE_VIOLATION = "23505"
SESSION_KEY_PREFIX = "session:"


class ApiKeyService:
    """Manage and check API keys using the configured database."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Keep the repository every key operation runs through."""
        self.repository = ApiKeyRepository(sessions)

    async def issue_key(self, name: str, role: AccessRole) -> str:
        """Store a new key and return its secret, which is never retrievable again."""
        if not name.strip():
            raise InvalidApiKeyNameException()

        secret = API_KEY_PREFIX + secrets.token_urlsafe(SECRET_BYTES)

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
        async with _unavailable_on_outage(), self.repository.sessions() as session:
            stored = await self.repository.find_active_by_hash(
                session, hash_secret(secret)
            )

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


class UserService:
    """Sign people up on their first Google login and manage their roles from a terminal."""

    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], redis: Redis
    ) -> None:
        """Keep the repositories and the Redis client that holds active sessions."""
        self.repository = UserRepository(sessions)
        self.session_records = UserSessionRepository()
        self.redis = redis

    async def add_user(self, email: str, role: AccessRole) -> str:
        """Register an email ahead of its first login and return it as stored."""
        normalized = email.strip().lower()
        if "@" not in normalized:
            raise InvalidEmailException()

        try:
            async with self.repository.sessions() as session, session.begin():
                await self.repository.insert_user(session, normalized, role)
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise UserEmailTakenException() from exc
            raise

        return normalized

    async def disable_user(self, email: str) -> int:
        """Stop a user from signing in, end their active sessions and count them."""
        async with (
            _unavailable_on_outage(),
            self.repository.sessions() as session,
            session.begin(),
        ):
            user = await self._find_user(session, email)
            ended = await self._end_active_sessions(session, user)
            user.disabled_at = datetime.now(UTC)

        return ended

    async def set_role(self, email: str, role: AccessRole) -> int:
        """Change a user's role and end their active sessions, which hold the old one."""
        async with (
            _unavailable_on_outage(),
            self.repository.sessions() as session,
            session.begin(),
        ):
            user = await self._find_user(session, email)
            ended = await self._end_active_sessions(session, user)
            user.role = role.value

        return ended

    async def list_users(self) -> Sequence[AppUser]:
        """List every user with their role and whether they are disabled."""
        async with self.repository.sessions() as session:
            return await self.repository.list_users(session)

    async def resolve_identity(self, identity: GoogleIdentity) -> AppUser:
        """Return the user for a Google account, signing it up as `user` on first login."""
        if not identity.email_verified:
            raise LoginRejectedException("email_unverified")

        try:
            async with (
                _unavailable_on_outage(),
                self.repository.sessions() as session,
                session.begin(),
            ):
                # A Google email can change hands; the account's sub never does.
                user = await self.repository.find_by_sub(session, identity.sub)
                if user is None:
                    user = await self._link_or_sign_up(session, identity)

                if user.disabled_at is not None:
                    raise LoginRejectedException("disabled")
        except IntegrityError as exc:
            # Two first logins of one new account raced; the other one won.
            if getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise LoginRejectedException("signup_conflict") from exc
            raise

        return user

    async def _link_or_sign_up(
        self, session: AsyncSession, identity: GoogleIdentity
    ) -> AppUser:
        """Link a pre-registered email to its Google account, or sign a new one up."""
        email = identity.email.lower()
        user = await self.repository.find_by_email(session, email)

        if user is None:
            return await self.repository.insert_user(
                session, email, AccessRole.USER, identity.sub
            )
        if user.google_sub is not None:
            raise LoginRejectedException("sub_mismatch")

        user.google_sub = identity.sub
        return user

    async def _find_user(self, session: AsyncSession, email: str) -> AppUser:
        """Fetch and lock the user with this email, or report that none exists."""
        user = await self.repository.find_by_email(session, email.strip().lower())
        if user is None:
            raise UserNotFoundException()

        return user

    async def _end_active_sessions(self, session: AsyncSession, user: AppUser) -> int:
        """Revoke a user's active sessions inside the caller's transaction; count them."""
        digests = await self.session_records.revoke_active_for_user(session, user.id)

        # Before commit: if Redis fails, nothing is marked revoked while it still
        # authenticates.
        if digests:
            await self.redis.delete(*(session_key(digest) for digest in digests))

        return len(digests)


class SessionService:
    """Start, check and end browser sessions: Redis says active, Postgres keeps history."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        redis: Redis,
        lifetime: timedelta,
    ) -> None:
        """Keep the stores and the fixed lifetime of every new session."""
        self.sessions = sessions
        self.repository = UserSessionRepository()
        self.redis = redis
        self.lifetime = lifetime

    async def start(
        self,
        user: AppUser,
        client_ip: str | None,
        user_agent: str | None,
        picture: str | None = None,
    ) -> str:
        """Record a login, mark it active and return the cookie token, shown only now."""
        token = secrets.token_urlsafe(SECRET_BYTES)
        digest = hash_secret(token)
        active = ActiveSession(
            user_id=user.id,
            email=user.email,
            role=AccessRole(user.role),
            picture=picture,
        )

        async with (
            _unavailable_on_outage(),
            self.sessions() as session,
            session.begin(),
        ):
            await self.repository.insert_session(
                session,
                user.id,
                digest,
                self.lifetime,
                _parse_ip(client_ip),
                user_agent,
            )
            await self.redis.set(
                session_key(digest), active.model_dump_json(), ex=self.lifetime
            )

        return token

    async def check(self, token: str) -> Principal:
        """Resolve a cookie token to its caller with one Redis read."""
        async with _unavailable_on_outage():
            stored = await self.redis.get(session_key(hash_secret(token)))

        if stored is None:
            raise UnauthenticatedException()

        active = ActiveSession.model_validate_json(stored)
        return Principal(name=active.email, role=active.role, picture=active.picture)

    async def end(self, token: str) -> None:
        """Deactivate a session and stamp its history row; ending twice is harmless."""
        digest = hash_secret(token)

        async with (
            _unavailable_on_outage(),
            self.sessions() as session,
            session.begin(),
        ):
            await self.repository.revoke_session(session, digest)
            await self.redis.delete(session_key(digest))


def session_key(token_sha256: str) -> str:
    """Return the Redis key under which an active session is stored."""
    return SESSION_KEY_PREFIX + token_sha256


def hash_secret(secret: str) -> str:
    """Return the lowercase hex SHA-256 under which a secret is stored."""
    return hashlib.sha256(secret.encode()).hexdigest()


def _parse_ip(host: str | None) -> IPv4Address | IPv6Address | None:
    """Read the peer address for the INET column, or nothing when it is not an IP."""
    try:
        return ip_address(host) if host else None
    except ValueError:
        return None


@asynccontextmanager
async def _unavailable_on_outage() -> AsyncIterator[None]:
    """Turn an unreachable database or Redis into 503 instead of a 500."""
    try:
        yield
    except RedisError as exc:
        raise AuthUnavailableException() from exc
    except Exception as exc:
        if is_database_unavailable(exc):
            raise AuthUnavailableException() from exc
        raise
