"""Compute a framework's checks and metrics from one filing's plain facts."""

from collections.abc import Iterable, Mapping
from decimal import Decimal

from report.stash.records import CheckResult, Evaluation, Framework, MetricResult
from report.stash.toml_schemas import Check, Metric

MONTHS_PER_QUARTER = 3
TWELVE = Decimal(12)
TWO = Decimal(2)

type Values = Mapping[str, Decimal | None]


def resolve_inputs(
    inputs: Mapping[str, tuple[str, ...]], facts: Mapping[str, Decimal]
) -> dict[str, Decimal | None]:
    """Sum each input's concepts, negating `-` ones and counting absent `?` ones as 0."""
    values: dict[str, Decimal | None] = {}
    for name, concepts in inputs.items():
        total: Decimal | None = Decimal(0)
        for concept in concepts:
            value = facts.get(concept.strip("-?"))
            if value is None and not concept.endswith("?"):
                total = None
                break
            if value is not None and total is not None:
                total += -value if concept.startswith("-") else value
        values[name] = total

    return values


def evaluate(
    framework: Framework,
    inputs: Mapping[str, tuple[str, ...]],
    facts: Mapping[str, Decimal],
    quarter: int,
    prior_year_end: Mapping[str, Decimal] | None = None,
) -> Evaluation:
    """Run every check, then every metric that no failed check covers."""
    current = _with_derived(framework.derived, resolve_inputs(inputs, facts))
    prior = (
        None
        if prior_year_end is None
        else _with_derived(framework.derived, resolve_inputs(inputs, prior_year_end))
    )

    checks = {
        name: CheckResult(_difference(check, current))
        for name, check in framework.checks.items()
    }
    failed = {
        name: {term.lstrip("-") for term in (*check.left, *check.right)}
        for name, check in framework.checks.items()
        if checks[name].passed is False
    }

    months = MONTHS_PER_QUARTER * quarter
    metrics = {
        name: _metric(metric, current, prior, months, failed, framework.derived)
        for name, metric in framework.metrics.items()
    }

    return Evaluation(checks=checks, metrics=metrics)


def _sum(terms: Iterable[str], values: Values) -> Decimal | None:
    """Add named values, subtracting `-` ones; None when any of them is missing."""
    total = Decimal(0)
    for term in terms:
        value = values.get(term.lstrip("-"))
        if value is None:
            return None
        total += -value if term.startswith("-") else value

    return total


def _with_derived(
    derived: Mapping[str, tuple[str, ...]], values: Values
) -> dict[str, Decimal | None]:
    """Add every derived value, building each after the values it sums."""
    resolved = dict(values)

    def resolve(name: str) -> None:
        """Compute one derived value once its derived terms are known."""
        if name in resolved:
            return
        for term in derived[name]:
            if term.lstrip("-") in derived:
                resolve(term.lstrip("-"))
        resolved[name] = _sum(derived[name], resolved)

    for name in derived:
        resolve(name)

    return resolved


def _difference(check: Check, values: Values) -> Decimal | None:
    """Subtract a check's right sum from its left sum."""
    left, right = _sum(check.left, values), _sum(check.right, values)
    if left is None or right is None:
        return None

    return left - right


def _depends_on(name: str, derived: Mapping[str, tuple[str, ...]]) -> set[str]:
    """Name a value together with every input and derived value it is built from."""
    names = {name}
    for term in derived.get(name, ()):
        names |= _depends_on(term.lstrip("-"), derived)

    return names


def _metric(
    metric: Metric,
    current: Values,
    prior: Values | None,
    months: int,
    failed: Mapping[str, set[str]],
    derived: Mapping[str, tuple[str, ...]],
) -> MetricResult:
    """Divide one metric's numerator by its denominator, or say why it cannot."""
    used = _depends_on(metric.num, derived) | _depends_on(metric.den, derived)
    for check, names in failed.items():
        if used & names:
            return MetricResult(metric.label, None, f"check {check} failed")

    num, den = current.get(metric.num), current.get(metric.den)
    if num is None or den is None:
        return MetricResult(metric.label, None, "input not available")

    if metric.annualize:
        num = num * TWELVE / months
    if metric.average == "den":
        opening = None if prior is None else prior.get(metric.den)
        if opening is None:
            return MetricResult(metric.label, None, "prior year-end not available")
        den = (opening + den) / TWO

    if den == 0:
        return MetricResult(metric.label, None, "denominator is zero")

    return MetricResult(metric.label, num / den)
