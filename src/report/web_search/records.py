"""Domain values the web search shares with the rest of the report."""

from datetime import timedelta, timezone
from typing import Literal

# Jakarta keeps one offset all year, so no time zone database is needed.
WIB = timezone(timedelta(hours=7), "WIB")

WebTopic = Literal["profile", "news", "risks"]
