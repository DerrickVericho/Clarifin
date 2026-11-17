"""Mapped machine-credential table."""

from datetime import datetime

from sqlalchemy import CHAR, BigInteger, CheckConstraint, DateTime, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from shared.models.base import Base

# Mirrors auth.records.AccessRole; every credential table checks the same roles.
ROLE_CHECK = "role IN ('admin', 'uploader', 'user')"


class ApiKey(Base):
    """One machine credential, stored only as the SHA-256 of its secret."""

    __tablename__ = "api_key"
    __table_args__ = (
        CheckConstraint(ROLE_CHECK, name="api_key_role_check"),
        # Rejects a raw secret stored by mistake: only a lowercase hex digest fits.
        CheckConstraint(
            "key_sha256 ~ '^[0-9a-f]{64}$'", name="api_key_key_sha256_check"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    key_sha256: Mapped[str] = mapped_column(CHAR(64), unique=True)
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
