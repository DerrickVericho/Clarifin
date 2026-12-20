"""Keep only the drafted claims whose source was really found and holds their numbers."""

import re
from collections import defaultdict
from collections.abc import Sequence
from itertools import islice
from urllib.parse import urlsplit

from report.web_search.records import WIB, WebClaim, WebTopic
from report.web_search.schemas import ContextDraft, TopicSearch

MAX_CLAIMS = 10

# A page may try to plant its own link in the report; sources are printed from found URLs only.
LINK = re.compile(r"://|www\.", re.IGNORECASE)
NUMBER = re.compile(r"\d(?:[\d.,]*\d)?")


def verify_claims(
    draft: ContextDraft, topics: Sequence[TopicSearch]
) -> tuple[WebClaim, ...]:
    """Drop claims with a made-up source or number or with a link, keeping the first ones in draft order."""
    accessed = {
        found.topic: found.searched_at.astimezone(WIB).date() for found in topics
    }
    page_numbers: defaultdict[tuple[WebTopic, str], set[str]] = defaultdict(set)
    for found in topics:
        for result in found.results:
            page_numbers[found.topic, result.url] |= _numbers(result.content)

    backed = (
        WebClaim(
            topic=claim.topic,
            text=claim.text,
            source_url=claim.source_url,
            site=urlsplit(claim.source_url).hostname or claim.source_url,
            accessed_on=accessed[claim.topic],
        )
        for claim in draft.claims
        if (claim.topic, claim.source_url) in page_numbers
        and not LINK.search(claim.text)
        and _numbers(claim.text) <= page_numbers[claim.topic, claim.source_url]
    )

    return tuple(islice(backed, MAX_CLAIMS))


def _numbers(text: str) -> set[str]:
    """Collect the whole numbers a text holds, reading "27,744" and "27.744" as one number."""
    return {number.replace(",", ".") for number in NUMBER.findall(text)}
