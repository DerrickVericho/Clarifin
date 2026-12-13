"""Readiness of the local vLLM server: reachable, key accepted, configured model served."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import replace

import httpx2
from pydantic import HttpUrl, SecretStr

from shared.config.llm import LLMSettings, VLLMSettings
from shared.health import VLLMStatus, vllm_status
from shared.resources import AppResources
from tests.extraction.test_ingest import application, database, request

Handler = Callable[[httpx2.Request], httpx2.Response]

# Port 9 (discard) is closed on a test machine, so a connection there is refused at once.
CLOSED_URL = HttpUrl("http://127.0.0.1:9/v1")


def configured() -> VLLMSettings:
    """Build settings for a server that serves `chat` behind the key `secret`."""
    return VLLMSettings(vllm_model="chat", vllm_api_key=SecretStr("secret"))


def models(*names: str) -> Handler:
    """Answer `/v1/models` with the given served model names."""

    def handle(sent: httpx2.Request) -> httpx2.Response:
        """Return the OpenAI model list for any request."""
        return httpx2.Response(
            200, json={"object": "list", "data": [{"id": n} for n in names]}
        )

    return handle


def status_with(handler: Handler, settings: VLLMSettings | None = None) -> VLLMStatus:
    """Run the readiness check against a fake vLLM server."""
    return asyncio.run(
        vllm_status(settings or configured(), httpx2.MockTransport(handler))
    )


def test_served_model_is_ok_and_sends_the_key() -> None:
    seen: list[httpx2.Request] = []

    def handle(sent: httpx2.Request) -> httpx2.Response:
        seen.append(sent)
        return models("chat")(sent)

    assert status_with(handle) == "ok"
    assert seen[0].url.path == "/v1/models"
    assert seen[0].headers["Authorization"] == "Bearer secret"


def test_model_not_served_is_reported() -> None:
    assert status_with(models("other")) == "model_missing"


def test_rejected_key_is_unavailable() -> None:
    assert status_with(lambda sent: httpx2.Response(401)) == "unavailable"


def test_unreadable_answer_is_unavailable() -> None:
    assert (
        status_with(lambda sent: httpx2.Response(200, text="not json")) == "unavailable"
    )


def test_connection_failure_is_unavailable() -> None:
    def refuse(sent: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=sent)

    assert status_with(refuse) == "unavailable"


def test_endpoint_answers_503_with_status_and_no_auth() -> None:
    async def scenario() -> tuple[int, str]:
        async with database() as engine:
            app = application(engine)
            resources: AppResources = app.state.resources
            app.state.resources = replace(
                resources,
                llm=LLMSettings(vllm=VLLMSettings(vllm_base_url=CLOSED_URL)),
            )

            result = await request(
                app,
                b"",
                content_type="",
                method="GET",
                path="/health/vllm",
                headers=(),
            )
            return result.status, json.loads(result.body)["status"]

    assert asyncio.run(scenario()) == (503, "unavailable")
