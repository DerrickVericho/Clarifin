"""Read issuers and their filed periods from the filing table."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from report.records import Issuer, Period
from shared.models.financial_report import Filing


class IssuerRepository:
    """Run issuer queries through sessions owned by the report service."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Keep the session factory used by the report service."""
        self.sessions = sessions

    async def list_issuers(self, session: AsyncSession) -> list[Issuer]:
        """List every ticker with stored filings under its newest filed name."""
        statement = (
            select(Filing.ticker, Filing.entity_name)
            .ext(distinct_on(Filing.ticker))
            .order_by(
                Filing.ticker,
                Filing.fiscal_year.desc(),
                Filing.quarter.desc(),
                Filing.id.desc(),
            )
        )
        rows = await session.execute(statement)
        return [Issuer(ticker, entity_name) for ticker, entity_name in rows]

    async def filed_periods(self, session: AsyncSession, ticker: str) -> list[Period]:
        """List every period this ticker has filed, oldest first."""
        statement = (
            select(Filing.fiscal_year, Filing.quarter)
            .where(Filing.ticker == ticker)
            .distinct()
            .order_by(Filing.fiscal_year, Filing.quarter)
        )
        rows = await session.execute(statement)
        return [Period(fiscal_year, quarter) for fiscal_year, quarter in rows]
