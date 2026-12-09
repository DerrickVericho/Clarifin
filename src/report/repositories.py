"""Read issuers and their annual fiscal years from the filing table."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from report.records import Issuer
from shared.models.financial_report import Filing

ANNUAL_QUARTER = 4


async def list_issuers(session: AsyncSession) -> list[Issuer]:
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


async def annual_fiscal_years(session: AsyncSession, ticker: str) -> list[int]:
    """List the fiscal years, oldest first, in which this ticker has an annual filing."""
    statement = (
        select(Filing.fiscal_year)
        .where(Filing.ticker == ticker, Filing.quarter == ANNUAL_QUARTER)
        .distinct()
        .order_by(Filing.fiscal_year)
    )
    return list(await session.scalars(statement))
