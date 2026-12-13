"""Validation rules of the report request intent."""

import pytest
from pydantic import ValidationError

from report.schemas import LastYears, RequestIntent, YearRange


def intent(span: dict[str, int]) -> RequestIntent:
    return RequestIntent.model_validate(
        {"status": "resolved", "ticker": "AAAA", "span": span}
    )


def test_resolved_intent_requires_ticker() -> None:
    with pytest.raises(ValidationError):
        RequestIntent(status="resolved")


@pytest.mark.parametrize(
    "span",
    [
        {"start_year": 2024},
        {"start_year": 2025, "end_year": 2021},
        {"years_count": 3, "start_year": 2021, "end_year": 2023},
        {"years_count": 0},
        {"years_count": 11},
    ],
)
def test_inconsistent_spans_are_rejected(span: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        intent(span)


def test_valid_intents_pass() -> None:
    assert RequestIntent(status="not_a_report").ticker is None
    assert intent({"years_count": 5}).span == LastYears(years_count=5)
    assert intent({"start_year": 2021, "end_year": 2021}).span == YearRange(
        start_year=2021, end_year=2021
    )


def test_schema_offers_the_model_one_kind_of_span() -> None:
    """The model fills every field it is shown, so count and range must not sit side by side."""
    schema = RequestIntent.model_json_schema()

    assert set(schema["properties"]) == {"status", "ticker", "span"}
    assert schema["properties"]["span"]["anyOf"] == [
        {"$ref": "#/$defs/LastYears"},
        {"$ref": "#/$defs/YearRange"},
        {"type": "null"},
    ]
