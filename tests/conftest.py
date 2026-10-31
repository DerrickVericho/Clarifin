"""Shared fixtures for the checked-in filing sample."""

import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from shared.config.settings import AppSettings, UploadSettings


@pytest.fixture(autouse=True)
def hermetic_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep app and upload settings at their defaults whatever the shell or `.env` says."""
    for name in list(os.environ):
        if name == "APP_ENV" or name.startswith("UPLOAD_MAX_"):
            monkeypatch.delenv(name)

    # Database settings keep reading `.env`: integration tests need its DATABASE_URL.
    for group in (AppSettings, UploadSettings):
        monkeypatch.setitem(group.model_config, "env_file", None)


@pytest.fixture(scope="session")
def sample_package(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Extract the test filing into a session-local directory."""
    destination = tmp_path_factory.mktemp("sample-package")
    archive = Path(__file__).resolve().parents[1] / "data-test/BBCAXBRL.zip"
    with ZipFile(archive) as source:
        source.extractall(destination)

    return destination
