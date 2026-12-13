import pytest

from report.errors import NoAnnualFilingException
from report.periods import plan_years
from report.records import Period
from report.schemas import LastYears, RequestIntent, YearRange


def intent(span: LastYears | YearRange | None = None) -> RequestIntent:
    return RequestIntent(status="resolved", ticker="AAAA", span=span)


def annual(*years: int) -> list[Period]:
    return [Period(year, 4) for year in years]


def test_default_five_years_from_latest_annual() -> None:
    plan = plan_years(intent(), annual(2021, 2022, 2023, 2024, 2025))

    assert plan.fiscal_years == (2021, 2022, 2023, 2024, 2025)
    assert plan.missing == ()
    assert plan.latest_interim is None


def test_missing_years_are_reported_not_dropped() -> None:
    plan = plan_years(intent(LastYears(years_count=3)), annual(2022, 2025))

    assert plan.fiscal_years == (2023, 2024, 2025)
    assert plan.available == (2025,)
    assert plan.missing == (2023, 2024)


def test_interim_quarters_do_not_count_as_annual_years() -> None:
    periods = [Period(2024, 3), Period(2025, 4)]

    plan = plan_years(intent(LastYears(years_count=2)), periods)

    assert plan.fiscal_years == (2024, 2025)
    assert plan.missing == (2024,)


def test_newer_interim_is_reported_beside_full_years() -> None:
    periods = [*annual(2024, 2025), Period(2026, 1), Period(2026, 3)]

    plan = plan_years(intent(LastYears(years_count=2)), periods)

    assert plan.fiscal_years == (2024, 2025)
    assert plan.latest_interim == Period(2026, 3)


def test_explicit_range_beyond_data() -> None:
    plan = plan_years(
        intent(YearRange(start_year=2024, end_year=2027)), annual(2024, 2025)
    )

    assert plan.fiscal_years == (2024, 2025, 2026, 2027)
    assert plan.missing == (2026, 2027)


def test_explicit_range_needs_no_annual_filing() -> None:
    plan = plan_years(
        intent(YearRange(start_year=2024, end_year=2025)), [Period(2025, 2)]
    )

    assert plan.available == ()
    assert plan.missing == (2024, 2025)
    assert plan.latest_interim == Period(2025, 2)


def test_interim_only_without_range_names_latest_period() -> None:
    with pytest.raises(NoAnnualFilingException, match="2025 Q2"):
        plan_years(intent(), [Period(2025, 1), Period(2025, 2)])


def test_no_filing_without_range_is_rejected() -> None:
    with pytest.raises(NoAnnualFilingException):
        plan_years(intent(), [])
