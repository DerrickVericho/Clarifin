"""Name the fact value check and index child rows by their role.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Rename `fact_check` and add the `(filing_id, role_code)` indexes from SCHEMA.md."""
    op.execute("ALTER TABLE fact RENAME CONSTRAINT fact_check TO fact_value_check")
    op.create_index("fact_filing_id_role_code_idx", "fact", ["filing_id", "role_code"])
    op.create_index(
        "disclosure_filing_id_role_code_idx",
        "disclosure",
        ["filing_id", "role_code"],
    )


def downgrade() -> None:
    """Drop the indexes and restore PostgreSQL's default check name."""
    op.drop_index("disclosure_filing_id_role_code_idx", table_name="disclosure")
    op.drop_index("fact_filing_id_role_code_idx", table_name="fact")
    op.execute("ALTER TABLE fact RENAME CONSTRAINT fact_value_check TO fact_check")
