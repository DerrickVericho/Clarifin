"""A merged framework and the results of evaluating it for one filing."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from report.stash.toml_schemas import Check, Metric


@dataclass(frozen=True, slots=True)
class Framework:
    """A framework with the one it extends already applied."""

    name: str
    derived: Mapping[str, tuple[str, ...]]
    metrics: Mapping[str, Metric]
    checks: Mapping[str, Check]


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Left side minus right side of one identity; None when an input is missing."""

    difference: Decimal | None

    @property
    def passed(self) -> bool | None:
        """Tell whether the identity holds, or None when it could not be tested."""
        return None if self.difference is None else self.difference == 0


@dataclass(frozen=True, slots=True)
class MetricResult:
    """One metric's value, or the reason it is not available."""

    label: str
    value: Decimal | None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class Evaluation:
    """Every check and metric of a framework for one filing."""

    checks: dict[str, CheckResult]
    metrics: dict[str, MetricResult]
