"""Langfuse settings: both keys or neither, and never the developer's real keys in tests."""

import pytest
from pydantic import SecretStr, ValidationError

from shared.config.settings import LangfuseSettings, Settings

BOTH_OR_NEITHER = "LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY"


def test_no_keys_means_tracing_is_not_configured() -> None:
    settings = LangfuseSettings()

    assert settings.langfuse_public_key is None
    assert settings.langfuse_secret_key is None
    assert str(settings.langfuse_base_url) == "https://cloud.langfuse.com/"


def test_env_file_keys_never_reach_tests() -> None:
    assert Settings().langfuse.langfuse_public_key is None


def test_public_key_without_secret_key_is_rejected() -> None:
    with pytest.raises(ValidationError, match=BOTH_OR_NEITHER):
        LangfuseSettings(langfuse_public_key="pk-lf-x")


def test_secret_key_without_public_key_is_rejected() -> None:
    with pytest.raises(ValidationError, match=BOTH_OR_NEITHER):
        LangfuseSettings(langfuse_secret_key=SecretStr("sk-lf-x"))


def test_secret_key_stays_out_of_repr() -> None:
    settings = LangfuseSettings(
        langfuse_public_key="pk-lf-x", langfuse_secret_key=SecretStr("sk-lf-secret")
    )

    assert "sk-lf-secret" not in repr(settings)
