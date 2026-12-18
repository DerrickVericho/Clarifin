"""Shared fixtures for the checked-in filing sample."""

import os
from collections.abc import Iterator
from pathlib import Path
from zipfile import ZipFile

import pytest

from shared.config.llm import GeminiSettings, LLMRoutingSettings, VLLMSettings
from shared.config.settings import (
    AppSettings,
    AuthSettings,
    IngestSettings,
    LangfuseSettings,
    TelemetrySettings,
    UploadSettings,
    WebSearchSettings,
)
from shared.telemetry.logging import trace_id_context


@pytest.fixture(autouse=True)
def outside_any_trace() -> Iterator[None]:
    """Start every test with no trace id, as every request does; a traced block keeps it set."""
    token = trace_id_context.set(None)
    yield
    trace_id_context.reset(token)


@pytest.fixture(autouse=True)
def hermetic_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep app, upload, telemetry, tracing, LLM and search settings at their defaults whatever the shell says."""
    for name in list(os.environ):
        if name in ("APP_ENV", "APP_VERSION") or name.startswith(
            (
                "UPLOAD_MAX_",
                "OTEL_",
                "GOOGLE_",
                "OAUTH_",
                "SESSION_",
                "INGEST_",
                "VLLM_",
                "GEMINI_",
                "LLM_",
                "LANGFUSE_",
                "TAVILY_",
            )
        ):
            monkeypatch.delenv(name)

    # Database and Redis settings keep reading `.env`: integration tests need their URLs.
    for group in (
        AppSettings,
        AuthSettings,
        IngestSettings,
        UploadSettings,
        TelemetrySettings,
        LangfuseSettings,
        VLLMSettings,
        GeminiSettings,
        LLMRoutingSettings,
        WebSearchSettings,
    ):
        monkeypatch.setitem(group.model_config, "env_file", None)


@pytest.fixture(scope="session")
def sample_package(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Extract the test filing into a session-local directory."""
    destination = tmp_path_factory.mktemp("sample-package")
    archive = Path(__file__).resolve().parents[1] / "data-test/BBCAXBRL.zip"
    with ZipFile(archive) as source:
        source.extractall(destination)

    return destination
