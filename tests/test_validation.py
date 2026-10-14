"""Unsafe ZIPs are rejected before package extraction."""

import stat
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from extraction.errors import (
    MissingDEIException,
    UploadLimitException,
    ValidationException,
)
from extraction.validation import UploadLimits, validate_and_extract


def zip_bytes(entries: list[tuple[str | ZipInfo, bytes]]) -> bytes:
    """Build an in-memory test archive.

    Args:
        entries: ZIP paths and content.
    Returns:
        ZIP bytes.
    """
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return stream.getvalue()


@pytest.mark.parametrize(
    "unsafe",
    [
        "../1000000.html",
        "/1000000.html",
        "C:/1000000.html",
        "folder\\1000000.html",
        "a/../1000000.html",
        "folder./1000000.html",
        "a.exe",
    ],
)
def test_unsafe_members_extract_nothing(tmp_path: Path, unsafe: str) -> None:
    archive = zip_bytes([("1000000.html", b"metadata"), (unsafe, b"unsafe")])
    with pytest.raises(ValidationException):
        validate_and_extract(BytesIO(archive), tmp_path, UploadLimits())
    assert not list(tmp_path.iterdir())


def test_archive_structure_links_corruption_and_duplicate_paths(tmp_path: Path) -> None:
    with pytest.raises(ValidationException):
        validate_and_extract(BytesIO(b"not a ZIP"), tmp_path, UploadLimits())
    with pytest.raises(MissingDEIException):
        validate_and_extract(
            BytesIO(zip_bytes([("1210000.html", b"role")])), tmp_path, UploadLimits()
        )
    for entries in (
        [("a/1000000.html", b"a"), ("b/1000000.html", b"b")],
        [("a/1000000.html", b"a"), ("1210000.html", b"b")],
        [("a/b/1000000.html", b"a")],
        [("1000000.html", b"a"), ("1000000.HTML", b"b")],
    ):
        with pytest.raises(ValidationException):
            validate_and_extract(BytesIO(zip_bytes(entries)), tmp_path, UploadLimits())
    symlink = ZipInfo("1000000.html")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValidationException):
        validate_and_extract(
            BytesIO(zip_bytes([(symlink, b"target")])), tmp_path, UploadLimits()
        )
    assert not list(tmp_path.iterdir())


def test_corrupt_compressed_content(tmp_path: Path) -> None:
    data = bytearray(zip_bytes([("1000000.html", b"metadata" * 100)]))
    with ZipFile(BytesIO(data)) as archive:
        member = archive.infolist()[0]
        offset = (
            member.header_offset
            + 30
            + len(member.filename.encode())
            + len(member.extra)
        )
    data[offset] ^= 0xFF
    with pytest.raises(ValidationException):
        validate_and_extract(BytesIO(data), tmp_path, UploadLimits())


@pytest.mark.parametrize(
    "limits",
    [
        UploadLimits(compressed_bytes=1),
        UploadLimits(single_file_bytes=3),
        UploadLimits(uncompressed_bytes=5),
        UploadLimits(max_files=1),
    ],
)
def test_upload_limits(tmp_path: Path, limits: UploadLimits) -> None:
    archive = zip_bytes([("1000000.html", b"1234"), ("1210000.html", b"1234")])
    with pytest.raises(UploadLimitException):
        validate_and_extract(BytesIO(archive), tmp_path, limits)
    assert not list(tmp_path.iterdir())


def test_wrapper_and_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = zip_bytes(
        [("wrapper/1000000.html", b"metadata"), ("wrapper/1210000.html", b"role")]
    )
    assert validate_and_extract(BytesIO(archive), tmp_path, UploadLimits()) == tmp_path
    assert (tmp_path / "1000000.html").read_bytes() == b"metadata"
    monkeypatch.setenv("UPLOAD_MAX_FILES", "3")
    assert UploadLimits.from_environment().max_files == 3
    monkeypatch.setenv("UPLOAD_MAX_FILES", "0")
    with pytest.raises(ValueError):
        UploadLimits.from_environment()
