import pytest

from report.errors import NoAnnualFilingException
from report.periods import plan_years
from report.schemas import RequestIntent


def intent(**span: int) -> RequestIntent:
    return RequestIntent(status="resolved", ticker="AAAA", **span)


def test_default_five_years_from_latest_annual() -> None:
    plan = plan_years(intent(), [2021, 2022, 2023, 2024, 2025])

    assert plan.fiscal_years == (2021, 2022, 2023, 2024, 2025)
    assert plan.missing == ()


def test_missing_years_are_reported_not_dropped() -> None:
    plan = plan_years(intent(years_count=3), [2022, 2025])

    assert plan.fiscal_years == (2023, 2024, 2025)
    assert plan.available == (2025,)
    assert plan.missing == (2023, 2024)


def test_explicit_range_beyond_data() -> None:
    plan = plan_years(intent(start_year=2024, end_year=2027), [2024, 2025])

    assert plan.fiscal_years == (2024, 2025, 2026, 2027)
    assert plan.missing == (2026, 2027)


def test_explicit_range_needs_no_annual_filing() -> None:
    plan = plan_years(intent(start_year=2024, end_year=2025), [])

    assert plan.available == ()
    assert plan.missing == (2024, 2025)


def test_no_annual_filing_without_range_is_rejected() -> None:
    with pytest.raises(NoAnnualFilingException):
        plan_years(intent(), [])
