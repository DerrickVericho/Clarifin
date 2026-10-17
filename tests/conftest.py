"""Shared fixtures for the checked-in filing sample."""

from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture(scope="session")
def sample_package(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Extract the test filing into a session-local directory."""
    destination = tmp_path_factory.mktemp("sample-package")
    archive = Path(__file__).resolve().parents[1] / "data-test/BBCAXBRL.zip"
    with ZipFile(archive) as source:
        source.extractall(destination)

    return destination
