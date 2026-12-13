"""Turn the span a request asks for into concrete fiscal years."""

from collections.abc import Sequence

from report.errors import NoAnnualFilingException
from report.records import Period, YearPlan
from report.schemas import LastYears, RequestIntent, YearRange

DEFAULT_YEARS = 5
ANNUAL_QUARTER = 4


def plan_years(intent: RequestIntent, periods: Sequence[Period]) -> YearPlan:
    """Pick the requested fiscal years, split them by annual filing, and note a newer interim."""
    annual = {p.fiscal_year for p in periods if p.quarter == ANNUAL_QUARTER}
    latest = max(periods, default=None)
    latest_interim = (
        latest if latest is not None and latest.quarter < ANNUAL_QUARTER else None
    )

    span = intent.span
    if isinstance(span, YearRange):
        first, last = span.start_year, span.end_year
    elif annual:
        last = max(annual)
        count = span.years_count if isinstance(span, LastYears) else DEFAULT_YEARS
        first = last - count + 1
    elif latest_interim is not None:
        raise NoAnnualFilingException(
            f"The issuer has interim filings only, up to {latest_interim.fiscal_year} "
            f"Q{latest_interim.quarter}; give an explicit year range"
        )
    else:
        raise NoAnnualFilingException()

    fiscal_years = tuple(range(first, last + 1))
    return YearPlan(
        fiscal_years=fiscal_years,
        available=tuple(year for year in fiscal_years if year in annual),
        missing=tuple(year for year in fiscal_years if year not in annual),
        latest_interim=latest_interim,
    )
