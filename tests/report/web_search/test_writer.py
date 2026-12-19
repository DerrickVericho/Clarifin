"""What the claim writer sends to the model, and how its answer comes back."""

import asyncio
import json
from datetime import UTC, datetime

from report.llm.client import create_llm_clients
from report.web_search.schemas import ClaimDraft, ContextDraft, TopicSearch, WebResult
from report.web_search.writer import SKILL_FILE, SYSTEM_PROMPT, llm_claim_writer
from shared.config.llm import LLMSettings
from tests.report.llm.test_completion import completion, fake_server

SEARCHED_AT = datetime(2026, 12, 1, 3, tzinfo=UTC)
TOPICS = [
    TopicSearch(
        topic="profile",
        query="q",
        searched_at=SEARCHED_AT,
        results=[
            WebResult(title="Judul", url="https://news.example/a", content="50 cabang.")
        ],
    ),
    TopicSearch(topic="risks", query="q", searched_at=SEARCHED_AT, results=[]),
]
DRAFT = ContextDraft(
    claims=[
        ClaimDraft(
            topic="profile",
            text="Perseroan memiliki 50 cabang.",
            source_url="https://news.example/a",
        )
    ]
)


def test_writer_sends_company_and_results_and_parses_claims() -> None:
    bodies: list[dict[str, object]] = []
    http = fake_server([completion({"content": DRAFT.model_dump_json()})], bodies, [])
    write = llm_claim_writer(create_llm_clients("vllm", LLMSettings(), http))

    draft = asyncio.run(write("PT Contoh Tbk", TOPICS))

    assert draft == DRAFT
    (body,) = bodies
    system, user = body["messages"]  # type: ignore[misc]
    assert system["role"] == "system"
    assert system["content"].startswith(SYSTEM_PROMPT)
    assert system["content"].endswith(SKILL_FILE.read_text("utf-8"))
    assert json.loads(user["content"]) == {
        "company": "PT Contoh Tbk",
        "searches": [
            {
                "topic": "profile",
                "results": [
                    {
                        "title": "Judul",
                        "url": "https://news.example/a",
                        "content": "50 cabang.",
                    }
                ],
            },
            {"topic": "risks", "results": []},
        ],
    }


def test_no_claims_is_a_valid_answer() -> None:
    http = fake_server([completion({"content": '{"claims":[]}'})], [], [])
    write = llm_claim_writer(create_llm_clients("vllm", LLMSettings(), http))

    assert asyncio.run(write("PT Contoh Tbk", TOPICS)) == ContextDraft()
