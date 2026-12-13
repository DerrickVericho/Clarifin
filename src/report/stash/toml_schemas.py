"""Typed shapes of the mapping and framework TOML files, validated when read."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CONCEPT = re.compile(r"-?[A-Za-z][A-Za-z0-9]*\??")


class _Strict(BaseModel):
    """Reject unknown keys, so a misspelt key fails at load instead of being ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class MappingHeader(_Strict):
    """The `[mapping]` table."""

    name: str
    entry_point: str | None = None


class MappingFile(_Strict):
    """One file in `mappings/`."""

    mapping: MappingHeader
    inputs: dict[str, tuple[str, ...]]

    @field_validator("inputs")
    @classmethod
    def _concepts_are_names(
        cls, inputs: dict[str, tuple[str, ...]]
    ) -> dict[str, tuple[str, ...]]:
        """Accept only bare concept names with the `-` and `?` markers."""
        for name, concepts in inputs.items():
            for concept in concepts:
                if not CONCEPT.fullmatch(concept):
                    raise ValueError(f"input {name}: {concept!r} is not a concept")

        return inputs


class Metric(_Strict):
    """One ratio shown in a report."""

    label: str
    num: str
    den: str
    annualize: bool = False
    average: Literal["den"] | None = None


class Check(_Strict):
    """One accounting identity whose two sums must be equal."""

    left: tuple[str, ...]
    right: tuple[str, ...]


class FrameworkHeader(_Strict):
    """The `[framework]` table."""

    name: str
    extends: str | None = None
    subindustries: tuple[str, ...] = ()


class FrameworkFile(_Strict):
    """One file in `frameworks/`."""

    framework: FrameworkHeader
    derived: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    metrics: dict[str, Metric] = Field(default_factory=dict)
    checks: dict[str, Check] = Field(default_factory=dict)
