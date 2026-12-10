"""The issuer search tool replies in JSON and remembers what it showed."""

import asyncio
import json

from report.agents.tools import INVALID_QUERY_REPLY, IssuerSearchTool
from report.records import Issuer

MANDIRI = Issuer("BMRI", "PT Bank Mandiri (Persero) Tbk.")
ISSUERS = [MANDIRI, Issuer("BBCA", "PT Bank Central Asia Tbk.")]


def test_search_replies_with_candidates_and_remembers_them() -> None:
    search = IssuerSearchTool(ISSUERS)

    reply = asyncio.run(search.tool.ainvoke({"query": "bank mandiri"}))

    [candidate] = json.loads(reply)
    assert candidate["ticker"] == "BMRI"
    assert candidate["entity_name"] == MANDIRI.entity_name
    assert list(search.seen) == ["BMRI"]
    assert [c.ticker for c in search.last] == ["BMRI"]


def test_seen_keeps_every_search_and_last_only_the_latest() -> None:
    search = IssuerSearchTool(ISSUERS)

    asyncio.run(search.tool.ainvoke({"query": "bank mandiri"}))
    asyncio.run(search.tool.ainvoke({"query": "bank central asia"}))

    assert set(search.seen) == {"BMRI", "BBCA"}
    assert [c.ticker for c in search.last] == ["BBCA"]


def test_invalid_arguments_return_error_text() -> None:
    search = IssuerSearchTool(ISSUERS)

    reply = asyncio.run(search.tool.ainvoke({"query": ""}))

    assert reply == INVALID_QUERY_REPLY
    assert search.seen == {}
