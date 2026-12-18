"""Start-up checks that warn about settings the app can run without."""

import logging

from shared.config.settings import Settings

_logger = logging.getLogger(__name__)


def validate_key(settings: Settings) -> None:
    """Warn about each third-party API key that is missing; the app still starts."""
    if settings.websearch.tavily_api_key is None:
        _logger.warning("web_search_not_configured")

    if settings.llm.gemini.gemini_api_key is None:
        _logger.warning("gemini_not_configured")
