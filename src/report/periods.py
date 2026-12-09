"""Turn the span a request asks for into concrete fiscal years."""

from collections.abc import Sequence

from report.errors import NoAnnualFilingException
from report.records import YearPlan
from report.schemas import RequestIntent

DEFAULT_YEARS = 5


def plan_years(intent: RequestIntent, annual_years: Sequence[int]) -> YearPlan:
    """Pick the requested fiscal years and split them by whether an annual filing exists."""
    if intent.start_year is not None and intent.end_year is not None:
        first, last = intent.start_year, intent.end_year
    elif annual_years:
        last = max(annual_years)
        first = last - (intent.years_count or DEFAULT_YEARS) + 1
    else:
        raise NoAnnualFilingException()

    fiscal_years = tuple(range(first, last + 1))
    stored = set(annual_years)
    return YearPlan(
        fiscal_years=fiscal_years,
        available=tuple(year for year in fiscal_years if year in stored),
        missing=tuple(year for year in fiscal_years if year not in stored),
    )
