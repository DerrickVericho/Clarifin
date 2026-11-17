"""Add the user role, and app_user and user_session for people who sign in with Google.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ROLES_BEFORE = "role IN ('admin', 'uploader')"
ROLES_AFTER = "role IN ('admin', 'uploader', 'user')"


def upgrade() -> None:
    """Allow the user role, then create the sign-in allowlist and its login history."""
    op.drop_constraint("api_key_role_check", "api_key", type_="check")
    op.create_check_constraint("api_key_role_check", "api_key", ROLES_AFTER)

    op.create_table(
        "app_user",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("google_sub", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(ROLES_AFTER, name="app_user_role_check"),
        sa.CheckConstraint("email = lower(email)", name="app_user_email_check"),
        sa.PrimaryKeyConstraint("id", name="app_user_pkey"),
        sa.UniqueConstraint("email", name="app_user_email_key"),
        sa.UniqueConstraint("google_sub", name="app_user_google_sub_key"),
    )

    op.create_table(
        "user_session",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("token_sha256", sa.CHAR(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("client_ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "token_sha256 ~ '^[0-9a-f]{64}$'", name="user_session_token_sha256_check"
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name="user_session_expires_at_check"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name="user_session_user_id_fkey"
        ),
        sa.PrimaryKeyConstraint("id", name="user_session_pkey"),
        sa.UniqueConstraint("token_sha256", name="user_session_token_sha256_key"),
    )


def downgrade() -> None:
    """Drop the login history, the allowlist, then the user role (fails while a key holds it)."""
    op.drop_table("user_session")
    op.drop_table("app_user")

    op.drop_constraint("api_key_role_check", "api_key", type_="check")
    op.create_check_constraint("api_key_role_check", "api_key", ROLES_BEFORE)
