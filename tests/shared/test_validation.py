"""Start-up warnings for the third-party API keys that are missing."""

import logging

import pytest
from pydantic import SecretStr

from shared.config.llm import GeminiSettings, LLMSettings
from shared.config.settings import Settings, WebSearchSettings
from shared.validation import validate_key

KEY = SecretStr("s3cret-key")


@pytest.mark.parametrize(
    ("tavily", "gemini", "events"),
    [
        (None, None, ["web_search_not_configured", "gemini_not_configured"]),
        (KEY, None, ["gemini_not_configured"]),
        (None, KEY, ["web_search_not_configured"]),
        (KEY, KEY, []),
    ],
)
def test_each_missing_key_is_warned_about(
    caplog: pytest.LogCaptureFixture,
    tavily: SecretStr | None,
    gemini: SecretStr | None,
    events: list[str],
) -> None:
    settings = Settings(
        websearch=WebSearchSettings(tavily_api_key=tavily),
        llm=LLMSettings(gemini=GeminiSettings(gemini_api_key=gemini)),
    )

    validate_key(settings)

    records = [r for r in caplog.records if r.name == "shared.validation"]
    assert [record.getMessage() for record in records] == events
    assert all(record.levelno == logging.WARNING for record in records)
    assert "s3cret-key" not in caplog.text


def test_empty_keys_from_compose_are_warned_about(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Compose passes an unset variable through as an empty string.
    monkeypatch.setenv("TAVILY_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")

    validate_key(Settings())

    assert [
        r.getMessage() for r in caplog.records if r.name == "shared.validation"
    ] == [
        "web_search_not_configured",
        "gemini_not_configured",
    ]
