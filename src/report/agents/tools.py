"""Tools the report agents may call, each remembering what it showed the model."""

import json
from collections.abc import Sequence

from langchain_core.tools import BaseTool, StructuredTool

from report.agents.issuers import search_issuers
from report.records import Issuer, IssuerCandidate
from report.schemas import SearchIssuersArgs

SEARCH_TOOL_NAME = "search_issuers"
SEARCH_TOOL_DESCRIPTION = (
    "Search the issuers that have stored filings by company name or ticker. "
    "Returns a JSON list of candidates with ticker, entity_name and a 0-1 score."
)
INVALID_QUERY_REPLY = "error: query must be 1-200 characters"


class IssuerSearchTool:
    """One request's issuer search tool and every candidate it has shown the model."""

    def __init__(self, issuers: Sequence[Issuer]) -> None:
        """Search within these issuers and start with nothing shown."""
        self.issuers = issuers
        self.seen: dict[str, IssuerCandidate] = {}
        self.last: list[IssuerCandidate] = []
        self.tool: BaseTool = StructuredTool.from_function(
            coroutine=self.search,
            name=SEARCH_TOOL_NAME,
            description=SEARCH_TOOL_DESCRIPTION,
            args_schema=SearchIssuersArgs,
            handle_validation_error=INVALID_QUERY_REPLY,
        )

    async def search(self, query: str) -> str:
        """Search issuers, remember the candidates shown, and reply with them as JSON."""
        candidates = search_issuers(self.issuers, query)

        self.seen.update((candidate.ticker, candidate) for candidate in candidates)
        self.last = candidates

        return json.dumps(
            [
                {
                    "ticker": candidate.ticker,
                    "entity_name": candidate.entity_name,
                    "score": round(candidate.score, 3),
                }
                for candidate in candidates
            ]
        )
