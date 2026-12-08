"""Validation rules of the report request intent."""

import pytest
from pydantic import ValidationError

from report.schemas import RequestIntent


def test_resolved_intent_requires_ticker() -> None:
    with pytest.raises(ValidationError):
        RequestIntent(status="resolved")


def test_year_range_needs_both_ends_in_order() -> None:
    with pytest.raises(ValidationError):
        RequestIntent(status="resolved", ticker="AAAA", start_year=2024)

    with pytest.raises(ValidationError):
        RequestIntent(status="resolved", ticker="AAAA", start_year=2025, end_year=2021)


def test_range_and_count_are_exclusive() -> None:
    with pytest.raises(ValidationError):
        RequestIntent(
            status="resolved",
            ticker="AAAA",
            years_count=3,
            start_year=2021,
            end_year=2023,
        )


def test_years_count_is_bounded() -> None:
    with pytest.raises(ValidationError):
        RequestIntent(status="resolved", ticker="AAAA", years_count=0)


def test_valid_intents_pass() -> None:
    assert RequestIntent(status="not_a_report").ticker is None
    assert (
        RequestIntent(status="resolved", ticker="AAAA", years_count=5).years_count == 5
    )
    assert (
        RequestIntent(
            status="resolved", ticker="AAAA", start_year=2021, end_year=2021
        ).end_year
        == 2021
    )
