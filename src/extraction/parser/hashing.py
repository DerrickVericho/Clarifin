"""Deterministic hashes for filing identity and parser regression checks."""

import hashlib
from collections.abc import Sequence
from pathlib import Path

from extraction.parser.models import ParsedFact


def package_sha256(package: Path) -> str:
    """Hash sorted filenames and contents according to the existing identity contract."""
    digest = hashlib.sha256()
    for path in sorted(package.iterdir(), key=lambda item: item.name):
        digest.update(path.name.encode())
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
    return digest.hexdigest()


def digest(facts: Sequence[ParsedFact]) -> str:
    """Hash sorted parser output using the notebook's regression serialization."""
    lines = sorted(
        f"{f.role_code}|{f.role_title}|{f.statement}|{f.concept}|{f.label}|"
        f"{f.is_instant}|{','.join(f.members)}|{f.numeric.value if f.numeric else None}|{f.text}"
        for f in facts
    )
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()
