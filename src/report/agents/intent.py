"""The LLM agent that reads which issuer and span of years a report request asks for."""

from collections.abc import Awaitable, Callable, Sequence

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import BaseTool

from report.llm.client import ProviderClient
from report.llm.completion import complete_with_fallback
from report.schemas import RequestIntent
from shared.telemetry.tracing import Tracing

IntentAgent = Callable[[str, BaseTool], Awaitable[RequestIntent]]

MAX_TOOL_ROUNDS = 3
SYSTEM_PROMPT = """\
You read a report request and identify one listed company and the span of years asked for.

- Always call search_issuers before answering "resolved".
- If the request uses an abbreviation or a search returns nothing, search again with the \
full company name.
- The ticker may only be one returned by search_issuers; never invent or guess a ticker.
- Answer "ambiguous" when several candidates are equally plausible.
- Answer "not_found" when no search returns a fitting candidate.
- Answer "not_a_report" when the text does not ask for a company report.
- Fill span only when the user states years: years_count for a number of years, or \
start_year and end_year when the user writes both; otherwise leave it null.
"""


def llm_intent_agent(
    clients: Sequence[ProviderClient], tracing: Tracing | None = None
) -> IntentAgent:
    """Build an intent agent that asks the given chat models in order, using the issuer search tool."""

    async def agent(text: str, search_tool: BaseTool) -> RequestIntent:
        """Ask the model what the request means, letting it search issuers first."""
        messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(text)]
        return await complete_with_fallback(
            clients,
            messages,
            [search_tool],
            RequestIntent,
            MAX_TOOL_ROUNDS,
            tracing=tracing,
        )

    return agent
