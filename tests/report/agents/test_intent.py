"""The intent agent sends the system prompt, the request and the search tool."""

import asyncio

from langchain_core.tools import StructuredTool

from report.agents.intent import SYSTEM_PROMPT, llm_intent_agent
from report.agents.llm_client import create_llm_clients
from report.schemas import RequestIntent, SearchIssuersArgs
from shared.config.llm import LLMSettings
from tests.report.agents.test_llm import completion, fake_server, tool_call


async def search(query: str) -> str:
    return '[{"ticker": "AAAA", "entity_name": "PT Contoh Tbk.", "score": 1.0}]'


SEARCH = StructuredTool.from_function(
    coroutine=search,
    name="search_issuers",
    description="Search issuers.",
    args_schema=SearchIssuersArgs,
)


def test_agent_asks_with_prompt_and_tool() -> None:
    bodies: list[dict[str, object]] = []
    http = fake_server(
        [
            tool_call("search_issuers", '{"query":"contoh"}'),
            completion({"content": "done"}),
            completion({"content": '{"status":"resolved","ticker":"AAAA"}'}),
        ],
        bodies,
        [],
    )
    agent = llm_intent_agent(create_llm_clients("vllm", LLMSettings(), http))

    intent = asyncio.run(agent("report contoh", SEARCH))

    assert intent == RequestIntent(status="resolved", ticker="AAAA")
    first = bodies[0]
    assert first["messages"] == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "report contoh"},
    ]
    assert [tool["function"]["name"] for tool in first["tools"]] == ["search_issuers"]  # type: ignore[index, union-attr, attr-defined]
