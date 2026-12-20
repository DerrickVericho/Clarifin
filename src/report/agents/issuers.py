"""Spelling-similarity search over issuers known from stored filings."""

import re
from collections.abc import Sequence
from difflib import SequenceMatcher

from report.records import Issuer, IssuerCandidate

MIN_SCORE = 0.6
MAX_CANDIDATES = 5
SHORT_QUERY_MAX_LETTERS = 4

LEGAL_TOKENS = frozenset({"pt", "tbk", "persero"})
NON_ALNUM = re.compile(r"[^\w]|_")


def normalize_name(name: str) -> str:
    """Lowercase a company name and drop punctuation and legal-form words."""
    tokens = NON_ALNUM.sub(" ", name.casefold()).split()
    return " ".join(token for token in tokens if token not in LEGAL_TOKENS)


def search_issuers(issuers: Sequence[Issuer], query: str) -> list[IssuerCandidate]:
    """Rank issuers by name similarity, also matching tickers for short one-word queries."""
    wanted = normalize_name(query)
    matches_ticker = " " not in wanted and len(wanted) <= SHORT_QUERY_MAX_LETTERS

    candidates: list[IssuerCandidate] = []
    for issuer in issuers:
        name = normalize_name(issuer.entity_name)
        score = SequenceMatcher(None, wanted, name).ratio()
        if matches_ticker:
            ticker = issuer.ticker.casefold()
            score = max(score, SequenceMatcher(None, wanted, ticker).ratio())
        if score >= MIN_SCORE:
            candidates.append(IssuerCandidate(issuer.ticker, issuer.entity_name, score))

    candidates.sort(key=lambda candidate: (-candidate.score, candidate.ticker))
    return candidates[:MAX_CANDIDATES]
