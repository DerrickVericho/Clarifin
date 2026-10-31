"""Mapped financial-report database tables."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    ARRAY,
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy import (
    Numeric as SQLNumeric,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.models.base import Base


class Filing(Base):
    """One stored filing and the parent of its reported rows."""

    __tablename__ = "filing"
    __table_args__ = (
        CheckConstraint("quarter BETWEEN 1 AND 4", name="filing_quarter_check"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_sha256: Mapped[str] = mapped_column(CHAR(64), unique=True)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ticker: Mapped[str] = mapped_column(Text)
    entity_name: Mapped[str] = mapped_column(Text)
    fiscal_year: Mapped[int] = mapped_column(Integer)
    quarter: Mapped[int] = mapped_column(SmallInteger)
    entry_point: Mapped[str] = mapped_column(CHAR(1))
    entity_main_industry: Mapped[str] = mapped_column(Text)
    sector: Mapped[str] = mapped_column(Text)
    subsector: Mapped[str] = mapped_column(Text)
    industry: Mapped[str] = mapped_column(Text)
    subindustry: Mapped[str] = mapped_column(Text)
    controlling_shareholder: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(Text)
    conversion_rate: Mapped[Decimal | None] = mapped_column(SQLNumeric(asdecimal=True))
    level_of_rounding: Mapped[str] = mapped_column(Text)
    audit_status: Mapped[str] = mapped_column(Text)
    auditor_opinion: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'"))


class Role(Base):
    """One role identified by its filing and role code."""

    __tablename__ = "role"
    __table_args__ = (
        CheckConstraint(
            "statement IN ('balance_sheet', 'income_statement', 'equity', "
            "'cash_flow', 'notes', 'unknown')",
            name="role_statement_check",
        ),
    )

    filing_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("filing.id", ondelete="CASCADE"), primary_key=True
    )
    role_code: Mapped[str] = mapped_column(Text, primary_key=True)
    role_title: Mapped[str] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(Text)


class Fact(Base):
    """One stored numeric fact with as-filed audit fields."""

    __tablename__ = "fact"
    __table_args__ = (
        CheckConstraint("raw_sign IN (1, -1)", name="fact_raw_sign_check"),
        CheckConstraint(
            "value = raw_sign * replace(raw_text, ',', '')::numeric "
            "* 10::numeric ^ raw_scale",
            name="fact_value_check",
        ),
        ForeignKeyConstraint(
            ["filing_id", "role_code"],
            ["role.filing_id", "role.role_code"],
            ondelete="CASCADE",
        ),
        Index("fact_filing_id_role_code_idx", "filing_id", "role_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    filing_id: Mapped[int] = mapped_column(BigInteger)
    role_code: Mapped[str] = mapped_column(Text)
    concept: Mapped[str] = mapped_column(Text)
    members: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    is_instant: Mapped[bool]
    label: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(Text)
    raw_text: Mapped[str] = mapped_column(Text)
    raw_scale: Mapped[int] = mapped_column(Integer)
    raw_sign: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    value: Mapped[Decimal] = mapped_column(SQLNumeric(asdecimal=True))


class Disclosure(Base):
    """One stored prose disclosure."""

    __tablename__ = "disclosure"
    __table_args__ = (
        ForeignKeyConstraint(
            ["filing_id", "role_code"],
            ["role.filing_id", "role.role_code"],
            ondelete="CASCADE",
        ),
        Index("disclosure_filing_id_role_code_idx", "filing_id", "role_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    filing_id: Mapped[int] = mapped_column(BigInteger)
    role_code: Mapped[str] = mapped_column(Text)
    concept: Mapped[str] = mapped_column(Text)
    members: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    is_instant: Mapped[bool]
    label: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
