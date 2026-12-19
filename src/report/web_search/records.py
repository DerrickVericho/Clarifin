"""Domain values the web search shares with the rest of the report."""

from dataclasses import dataclass
from datetime import date, timedelta, timezone
from typing import Literal

# Jakarta keeps one offset all year, so no time zone database is needed.
WIB = timezone(timedelta(hours=7), "WIB")

WebTopic = Literal["profile", "news", "risks"]


@dataclass(frozen=True)
class WebClaim:
    """A sentence backed by a quote from its source, with the site and the day it was read."""

    topic: WebTopic
    text: str
    source_url: str
    site: str
    accessed_on: date


@dataclass(frozen=True)
class WebContext:
    """The verified web claims about an issuer, or a note that none could be gathered."""

    claims: tuple[WebClaim, ...]
    unavailable: bool
