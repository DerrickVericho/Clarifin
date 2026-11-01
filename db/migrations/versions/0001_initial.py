"""Create the fact store as it stood before Alembic.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create filing, role, fact and disclosure with PostgreSQL's default names."""
    op.create_table(
        "filing",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("source_sha256", sa.CHAR(64), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("ticker", sa.Text(), nullable=False),
        sa.Column("entity_name", sa.Text(), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=False),
        sa.Column("quarter", sa.SmallInteger(), nullable=False),
        sa.Column("entry_point", sa.CHAR(1), nullable=False),
        sa.Column("entity_main_industry", sa.Text(), nullable=False),
        sa.Column("sector", sa.Text(), nullable=False),
        sa.Column("subsector", sa.Text(), nullable=False),
        sa.Column("industry", sa.Text(), nullable=False),
        sa.Column("subindustry", sa.Text(), nullable=False),
        sa.Column("controlling_shareholder", sa.Text(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("conversion_rate", sa.Numeric(), nullable=True),
        sa.Column("level_of_rounding", sa.Text(), nullable=False),
        sa.Column("audit_status", sa.Text(), nullable=False),
        sa.Column("auditor_opinion", sa.Text(), nullable=True),
        sa.Column(
            "warnings",
            postgresql.JSONB(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.CheckConstraint("quarter BETWEEN 1 AND 4", name="filing_quarter_check"),
        sa.PrimaryKeyConstraint("id", name="filing_pkey"),
        sa.UniqueConstraint("source_sha256", name="filing_source_sha256_key"),
    )

    op.create_table(
        "role",
        sa.Column("filing_id", sa.BigInteger(), nullable=False),
        sa.Column("role_code", sa.Text(), nullable=False),
        sa.Column("role_title", sa.Text(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "statement IN ('balance_sheet', 'income_statement', 'equity', "
            "'cash_flow', 'notes', 'unknown')",
            name="role_statement_check",
        ),
        sa.ForeignKeyConstraint(
            ["filing_id"],
            ["filing.id"],
            name="role_filing_id_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("filing_id", "role_code", name="role_pkey"),
    )

    op.create_table(
        "fact",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("filing_id", sa.BigInteger(), nullable=False),
        sa.Column("role_code", sa.Text(), nullable=False),
        sa.Column("concept", sa.Text(), nullable=False),
        sa.Column(
            "members",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("is_instant", sa.Boolean(), nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("raw_scale", sa.Integer(), nullable=False),
        sa.Column(
            "raw_sign", sa.SmallInteger(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("value", sa.Numeric(), nullable=False),
        sa.CheckConstraint("raw_sign IN (1, -1)", name="fact_raw_sign_check"),
        # Computed in Python by read_numeric(); Postgres only verifies.
        sa.CheckConstraint(
            "value = raw_sign * replace(raw_text, ',', '')::numeric "
            "* 10::numeric ^ raw_scale",
            name="fact_check",
        ),
        sa.ForeignKeyConstraint(
            ["filing_id", "role_code"],
            ["role.filing_id", "role.role_code"],
            name="fact_filing_id_role_code_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="fact_pkey"),
    )

    op.create_table(
        "disclosure",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("filing_id", sa.BigInteger(), nullable=False),
        sa.Column("role_code", sa.Text(), nullable=False),
        sa.Column("concept", sa.Text(), nullable=False),
        sa.Column(
            "members",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("is_instant", sa.Boolean(), nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["filing_id", "role_code"],
            ["role.filing_id", "role.role_code"],
            name="disclosure_filing_id_role_code_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="disclosure_pkey"),
    )


def downgrade() -> None:
    """Drop the fact store."""
    op.drop_table("disclosure")
    op.drop_table("fact")
    op.drop_table("role")
    op.drop_table("filing")
