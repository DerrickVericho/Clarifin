"""Bounded validation and extraction of untrusted ZIP uploads."""

from __future__ import annotations

import re
import stat
import zlib
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile, ZipInfo

from extraction.errors import (
    MissingDEIException,
    UploadLimitException,
    ValidationException,
)
from shared.config.settings import UploadSettings


def _member_path(member: ZipInfo) -> PurePosixPath:
    """Validate an archive path and reject links and special files."""

    name = member.filename
    path = PurePosixPath(name)
    mode = member.external_attr >> 16
    file_type = stat.S_IFMT(mode)
    if (
        not name
        or "\\" in name
        or ":" in name
        or "\x00" in member.orig_filename
        or path.is_absolute()
        or ".." in path.parts
        or any(part.endswith((" ", ".")) for part in path.parts)
        or file_type not in (0, stat.S_IFREG, stat.S_IFDIR)
        or member.flag_bits & 1
    ):
        raise ValidationException(
            "Archive contains an unsafe path, special file or encryption"
        )
    return path


def validate_and_extract(
    stream: BinaryIO, destination: Path, limits: UploadSettings
) -> Path:
    """Validate all members, then safely extract one flat filing package."""

    stream.seek(0, 2)
    if stream.tell() > limits.upload_max_bytes:
        raise UploadLimitException("ZIP upload exceeds the compressed size limit")
    stream.seek(0)
    try:
        with ZipFile(stream) as archive:
            members = archive.infolist()
            if len(members) > limits.upload_max_files:
                raise UploadLimitException("Archive contains too many entries")
            files: list[tuple[ZipInfo, PurePosixPath]] = []
            seen: set[str] = set()
            total = 0
            for member in members:
                path = _member_path(member)
                if member.is_dir():
                    continue
                if not re.fullmatch(r"[0-9]{7}[A-Za-z_]*\.html", path.name):
                    raise ValidationException(
                        "Archive must contain only role HTML files"
                    )
                key = str(path).casefold()
                if key in seen:
                    raise ValidationException("Archive contains duplicate member paths")
                seen.add(key)
                total += member.file_size
                if (
                    member.file_size > limits.upload_max_file_bytes
                    or total > limits.upload_max_uncompressed_bytes
                ):
                    raise UploadLimitException(
                        "Archive exceeds the extracted size limit"
                    )
                files.append((member, path))
            dei_files = [path for _, path in files if path.name == "1000000.html"]
            if not dei_files:
                raise MissingDEIException("Package does not contain 1000000.html")
            if len(dei_files) != 1 or len({path.parent for _, path in files}) != 1:
                raise ValidationException(
                    "Archive must contain exactly one filing package"
                )
            parent = dei_files[0].parent
            if len(parent.parts) > 1:
                raise ValidationException(
                    "Package may have at most one wrapper directory"
                )
            # Flatten the optional wrapper; its name is not part of filing identity.
            written = 0
            for member, path in files:
                count = 0
                with (
                    archive.open(member) as source,
                    (destination / path.name).open("xb") as target,
                ):
                    while chunk := source.read(1024 * 1024):
                        count += len(chunk)
                        written += len(chunk)
                        if (
                            count > limits.upload_max_file_bytes
                            or written > limits.upload_max_uncompressed_bytes
                        ):
                            raise UploadLimitException(
                                "Extracted content exceeds its size limit"
                            )
                        target.write(chunk)
    except (BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise ValidationException(
            "ZIP is corrupt, encrypted or uses unsupported compression"
        ) from exc
    return destination
