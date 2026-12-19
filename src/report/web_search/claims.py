"""Keep only the drafted claims that their quoted source really backs."""

import re
from collections import defaultdict
from collections.abc import Sequence
from itertools import islice
from urllib.parse import urlsplit

from report.web_search.records import WIB, WebClaim, WebTopic
from report.web_search.schemas import ClaimDraft, ContextDraft, TopicSearch

MIN_QUOTE_CHARS = 20
MAX_CLAIMS = 15
NUMBER = re.compile(r"\d(?:[\d.,]*\d)?")


def verify_claims(
    draft: ContextDraft, topics: Sequence[TopicSearch]
) -> tuple[WebClaim, ...]:
    """Drop every claim its source does not back, keeping the first ones in draft order."""
    pages: defaultdict[tuple[WebTopic, str], list[str]] = defaultdict(list)
    for found in topics:
        for result in found.results:
            pages[found.topic, result.url].append(result.content)

    accessed = {
        found.topic: found.searched_at.astimezone(WIB).date() for found in topics
    }
    backed = (
        WebClaim(
            topic=claim.topic,
            text=claim.text,
            source_url=claim.source_url,
            site=urlsplit(claim.source_url).hostname or claim.source_url,
            accessed_on=accessed[claim.topic],
        )
        for claim in draft.claims
        if any(
            _backs(content, claim)
            for content in pages.get((claim.topic, claim.source_url), [])
        )
    )

    return tuple(islice(backed, MAX_CLAIMS))


def _backs(content: str, claim: ClaimDraft) -> bool:
    """Tell whether the page holds the claim's quote, and the quote every number claimed."""
    quote, page = _normalized(claim.quote), _normalized(content)
    if len(quote) < MIN_QUOTE_CHARS or quote not in page:
        return False

    # Checking the quote against the page too catches a quote cut inside a number.
    return _numbers(claim.text) <= _numbers(quote) <= _numbers(page)


def _normalized(text: str) -> str:
    """Fold case and collapse whitespace, which a copied quote may change."""
    return " ".join(text.casefold().split())


def _numbers(text: str) -> set[str]:
    """Collect the whole numbers a text holds, separators included."""
    return set(NUMBER.findall(text))
