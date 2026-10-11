"""Bounded validation and extraction of untrusted ZIP uploads."""

from __future__ import annotations

import os
import re
import stat
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile, ZipInfo

from extraction.parser.errors import ArchiveError, MissingDEIError, UploadLimitError


@dataclass(frozen=True, slots=True)
class UploadLimits:
    """Resource ceilings applied before and during ZIP extraction."""

    compressed_bytes: int = 25 * 1024 * 1024
    uncompressed_bytes: int = 200 * 1024 * 1024
    single_file_bytes: int = 25 * 1024 * 1024
    max_files: int = 200

    @classmethod
    def from_environment(cls) -> UploadLimits:
        """Load positive upload ceilings from environment variables.

        Returns:
            Validated upload limits.
        Raises:
            ValueError: A setting is not a positive integer.
        """
        names = (
            "UPLOAD_MAX_BYTES",
            "UPLOAD_MAX_UNCOMPRESSED_BYTES",
            "UPLOAD_MAX_FILE_BYTES",
            "UPLOAD_MAX_FILES",
        )
        defaults = cls()
        values = tuple(
            int(os.environ.get(name, str(default)))
            for name, default in zip(
                names,
                (
                    defaults.compressed_bytes,
                    defaults.uncompressed_bytes,
                    defaults.single_file_bytes,
                    defaults.max_files,
                ),
                strict=True,
            )
        )
        if any(value < 1 for value in values):
            raise ValueError("Upload limits must be positive integers")
        return cls(*values)


def _member_path(member: ZipInfo) -> PurePosixPath:
    """Validate an archive path and reject links and special files.

    Args:
        member: ZIP central-directory entry.
    Returns:
        Validated portable member path.
    Raises:
        ArchiveError: The path or file type is unsafe.
    """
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
        raise ArchiveError(
            "Archive contains an unsafe path, special file or encryption"
        )
    return path


def extract_archive(stream: BinaryIO, destination: Path, limits: UploadLimits) -> Path:
    """Validate all members, then safely extract one flat filing package.

    Args:
        stream: Seekable uploaded ZIP stream.
        destination: Empty temporary extraction directory.
        limits: Compressed and extracted resource ceilings.
    Returns:
        Directory containing the DEI and role files.
    Raises:
        ArchiveError: ZIP content or package layout is invalid.
        MissingDEIError: The metadata file is missing.
        UploadLimitError: A configured ceiling is exceeded.
    """
    stream.seek(0, 2)
    if stream.tell() > limits.compressed_bytes:
        raise UploadLimitError("ZIP upload exceeds the compressed size limit")
    stream.seek(0)
    try:
        with ZipFile(stream) as archive:
            members = archive.infolist()
            if len(members) > limits.max_files:
                raise UploadLimitError("Archive contains too many entries")
            files: list[tuple[ZipInfo, PurePosixPath]] = []
            seen: set[str] = set()
            total = 0
            for member in members:
                path = _member_path(member)
                if member.is_dir():
                    continue
                if not re.fullmatch(r"[0-9]{7}[A-Za-z_]*\.html", path.name):
                    raise ArchiveError("Archive must contain only role HTML files")
                key = str(path).casefold()
                if key in seen:
                    raise ArchiveError("Archive contains duplicate member paths")
                seen.add(key)
                total += member.file_size
                if (
                    member.file_size > limits.single_file_bytes
                    or total > limits.uncompressed_bytes
                ):
                    raise UploadLimitError("Archive exceeds the extracted size limit")
                files.append((member, path))
            dei_files = [path for _, path in files if path.name == "1000000.html"]
            if not dei_files:
                raise MissingDEIError("Package does not contain 1000000.html")
            if len(dei_files) != 1 or len({path.parent for _, path in files}) != 1:
                raise ArchiveError("Archive must contain exactly one filing package")
            parent = dei_files[0].parent
            if len(parent.parts) > 1:
                raise ArchiveError("Package may have at most one wrapper directory")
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
                            count > limits.single_file_bytes
                            or written > limits.uncompressed_bytes
                        ):
                            raise UploadLimitError(
                                "Extracted content exceeds its size limit"
                            )
                        target.write(chunk)
    except (BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise ArchiveError(
            "ZIP is corrupt, encrypted or uses unsupported compression"
        ) from exc
    return destination
