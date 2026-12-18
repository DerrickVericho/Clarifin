"""Tavily web search settings read from the environment."""

import pytest

from shared.config.settings import Settings, WebSearchSettings


def test_no_key_means_web_search_is_not_configured() -> None:
    settings = WebSearchSettings()

    assert settings.tavily_api_key is None
    assert str(settings.tavily_base_url) == "https://api.tavily.com/"
    assert settings.tavily_timeout_seconds == 20.0


def test_empty_key_reads_as_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "")

    assert WebSearchSettings().tavily_api_key is None


def test_key_stays_out_of_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-secret")

    settings = WebSearchSettings()

    assert settings.tavily_api_key is not None
    assert "tvly-secret" not in repr(settings)


def test_settings_carry_websearch_group() -> None:
    assert isinstance(Settings().websearch, WebSearchSettings)
