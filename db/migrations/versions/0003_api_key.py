"""Add the api_key table that authenticates machine callers.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create api_key holding only SHA-256 digests of issued secrets."""
    op.create_table(
        "api_key",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("key_sha256", sa.CHAR(64), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("role IN ('admin', 'uploader')", name="api_key_role_check"),
        sa.CheckConstraint(
            "key_sha256 ~ '^[0-9a-f]{64}$'", name="api_key_key_sha256_check"
        ),
        sa.PrimaryKeyConstraint("id", name="api_key_pkey"),
        sa.UniqueConstraint("name", name="api_key_name_key"),
        sa.UniqueConstraint("key_sha256", name="api_key_key_sha256_key"),
    )


def downgrade() -> None:
    """Drop api_key and every issued key with it."""
    op.drop_table("api_key")
