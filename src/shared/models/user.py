"""Mapped tables for people who sign in with Google and their login sessions."""

from datetime import datetime
from ipaddress import IPv4Address, IPv6Address

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from shared.models.api_key import ROLE_CHECK
from shared.models.base import Base


class AppUser(Base):
    """One person who signs in with Google, created on their first login or from the terminal."""

    __tablename__ = "app_user"
    __table_args__ = (
        CheckConstraint(ROLE_CHECK, name="app_user_role_check"),
        # One spelling per address, so the email lookup never misses on case.
        CheckConstraint("email = lower(email)", name="app_user_email_check"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    google_sub: Mapped[str | None] = mapped_column(Text, unique=True)
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """One login, kept as history; Redis alone says whether it is still active."""

    __tablename__ = "user_session"
    __table_args__ = (
        # Rejects a raw cookie token stored by mistake: only a lowercase hex digest fits.
        CheckConstraint(
            "token_sha256 ~ '^[0-9a-f]{64}$'", name="user_session_token_sha256_check"
        ),
        CheckConstraint(
            "expires_at > created_at", name="user_session_expires_at_check"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", name="user_session_user_id_fkey")
    )
    token_sha256: Mapped[str] = mapped_column(CHAR(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    client_ip: Mapped[IPv4Address | IPv6Address | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)
