"""What the claim writer sends to the model, and how its answer comes back."""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from pydantic import SecretStr

from report.errors import LLMUnavailableException
from report.web_search.schemas import ClaimDraft, ContextDraft, TopicSearch, WebResult
from report.web_search.writer import SYSTEM_PROMPT, llm_claim_writer
from shared.config.llm import GeminiSettings, LLMSettings
from tests.report.llm.test_completion import completion, fake_server

WITH_KEY = LLMSettings(gemini=GeminiSettings(gemini_api_key=SecretStr("k")))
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
    write = llm_claim_writer("gemini", WITH_KEY, http_client=http)

    draft = asyncio.run(write("PT Contoh Tbk", TOPICS))

    assert draft == DRAFT
    (body,) = bodies
    system, user = body["messages"]  # type: ignore[misc]
    assert system == {"role": "system", "content": SYSTEM_PROMPT}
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

    draft = asyncio.run(
        llm_claim_writer("gemini", WITH_KEY, http_client=http)("PT Contoh Tbk", TOPICS)
    )

    assert draft == ContextDraft()


def test_missing_gemini_key_fails_when_called_not_when_built() -> None:
    write = llm_claim_writer("gemini", LLMSettings())

    with pytest.raises(LLMUnavailableException):
        asyncio.run(write("PT Contoh Tbk", TOPICS))
