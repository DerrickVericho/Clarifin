"""Sector-agnostic package orchestration and regression hashing."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from lxml import etree

from extraction.parser.errors import (
    ConflictingFactError,
    EntryPointError,
    FilingValidationError,
    MissingDEIError,
)
from extraction.parser.models import ExtractedPackage, Fact, Filing, Period, Statistics
from extraction.parser.xml import (
    IX,
    NIL,
    concept_name,
    element_text,
    parse_xml,
    read_dei,
    read_numeric,
    resolve_contexts,
    row_label,
)

TITLE_RE = r"\[\d{7}[A-Za-z_]*\][^<\r\n]*"
STATEMENTS = {
    "2": "balance_sheet",
    "3": "income_statement",
    "4": "equity",
    "5": "cash_flow",
    "6": "notes",
}
QUARTERS = {"Kuartal I": 1, "Kuartal II": 2, "Kuartal III": 3, "Tahunan": 4}
CURRENT = frozenset(("CurrentYearDuration", "CurrentYearInstant"))


def package_sha256(package: Path) -> str:
    """Hash sorted filenames and contents according to the existing identity contract.

    Args:
        package: Flat directory of package files.
    Returns:
        SHA-256 hex identity.
    Raises:
        OSError: A package file cannot be read.
    """
    digest = hashlib.sha256()
    for path in sorted(package.iterdir(), key=lambda item: item.name):
        digest.update(path.name.encode())
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
    return digest.hexdigest()


def _required(dei: Mapping[str, str | None], key: str) -> str:
    """Require one nonempty DEI field.

    Args:
        dei: Field lookup.
        key: Required concept.
    Returns:
        Reported field value.
    Raises:
        FilingValidationError: The field is empty or absent.
    """
    value = dei.get(key)
    if not value:
        raise FilingValidationError(f"Required DEI field missing: {key}")
    return value


def extract_filing(package: Path) -> tuple[Filing, dict[str, Period]]:
    """Read filing metadata and period contexts from a package.

    Args:
        package: Unpacked package directory.
    Returns:
        Filing and resolved contexts.
    Raises:
        MissingDEIError: The required metadata file is absent.
        EntryPointError: Role codes disagree or are unverified.
        FilingValidationError: Metadata is incomplete or invalid.
    """
    if not (package / "1000000.html").is_file():
        raise MissingDEIError("Package does not contain 1000000.html")
    files = sorted(path for path in package.iterdir() if path.suffix == ".html")
    digits = {path.stem[0] for path in files if path.stem != "1000000"}
    if len(digits) != 1:
        raise EntryPointError(f"Role codes disagree on entry point: {sorted(digits)}")
    entry_point = next(iter(digits))
    if entry_point not in "1234568":
        raise EntryPointError("Entry point not verified")
    try:
        root = parse_xml(package / "1000000.html")
    except (etree.XMLSyntaxError, OSError) as exc:
        raise FilingValidationError("DEI XML cannot be parsed") from exc
    dei = read_dei(root)
    contexts = resolve_contexts(dei)
    end = contexts["CurrentYearInstant"].end
    if end is None or contexts["CurrentYearDuration"].start is None:
        raise FilingValidationError("Current period dates are required")
    raw_period = _required(dei, "PeriodOfFinancialStatementsSubmissions")
    quarter = next(
        (q for label, q in QUARTERS.items() if raw_period.startswith(label + " ")), None
    )
    if quarter is None:
        raise FilingValidationError("Unrecognized filing period")
    rate_element = root.find(f".//{IX}nonFraction")
    rate = (
        None
        if rate_element is None or rate_element.get(NIL) == "true"
        else read_numeric(rate_element, require_unit=False).value
    )
    filing = Filing(
        source_sha256=package_sha256(package),
        ticker=_required(dei, "EntityCode"),
        entity_name=_required(dei, "EntityName"),
        fiscal_year=end.year,
        quarter=quarter,
        entry_point=entry_point,
        entity_main_industry=_required(dei, "EntityMainIndustry"),
        sector=_required(dei, "Sector"),
        subsector=_required(dei, "Subsector"),
        industry=_required(dei, "Industry"),
        subindustry=_required(dei, "Subindustry"),
        controlling_shareholder=dei.get("ControllingShareholderInformation"),
        currency=_required(dei, "DescriptionOfPresentationCurrency"),
        conversion_rate=rate,
        level_of_rounding=_required(dei, "LevelOfRoundingUsedInFinancialStatements"),
        audit_status=_required(dei, "TypeOfReportOnFinancialStatements"),
        auditor_opinion=dei.get("TypeOfAuditorsOpinion"),
    )
    return filing, contexts


def extract_facts(
    package: Path, contexts: Mapping[str, Period]
) -> tuple[tuple[Fact, ...], Statistics]:
    """Apply the three extraction rules to every role's numbers and prose.

    Args:
        package: Unpacked package directory.
        contexts: Resolved DEI contexts.
    Returns:
        Surviving facts and diagnostic counters.
    Raises:
        ConflictingFactError: Duplicate identities have unequal values.
        FilingValidationError: A surviving numeric element is invalid.
    """
    facts: list[Fact] = []
    seen: dict[tuple[str, str, tuple[str, ...]], Fact] = {}
    stats = Statistics()
    for path in sorted(package.iterdir()):
        if path.suffix != ".html" or path.stem == "1000000":
            continue
        role = path.stem
        title = re.search(TITLE_RE, path.read_text(encoding="utf-8", errors="replace"))
        statement = STATEMENTS.get(role[1:2], "unknown")
        if statement == "unknown":
            stats.warnings.append(
                f"unknown statement digit {role[1:2]!r} in role {role}"
            )
        try:
            root = parse_xml(path)
        except (etree.XMLSyntaxError, FilingValidationError, OSError):
            stats.warnings.append(f"parse failed {role}")
            continue
        for el in root.iter(IX + "nonFraction", IX + "nonNumeric"):
            stats.facts_tagged += 1
            if el.get(NIL) == "true":
                stats.facts_nil_skipped += 1
                continue
            context_ref = el.get("contextRef", "")
            base, *rest = context_ref.split("_")
            members = tuple(rest[1:])
            stats.facts_dimensional_seen += bool(members)
            if base not in contexts:
                stats.facts_unresolved_skipped += 1
                stats.warnings.append(f"unresolved contextRef {context_ref} in {role}")
                continue
            if base not in CURRENT:
                stats.facts_prior_period_skipped += 1
                continue
            prose = el.tag == IX + "nonNumeric"
            fact = Fact(
                role,
                title.group(0).strip() if title else None,
                statement,
                concept_name(el),
                None if members else row_label(el),
                members,
                contexts[base].is_instant,
                None if prose else read_numeric(el),
                element_text(el) if prose else None,
            )
            key = (role, fact.concept, members)
            previous = seen.get(key)
            if previous is not None:
                old_value = previous.numeric.value if previous.numeric else None
                value = fact.numeric.value if fact.numeric else None
                if (old_value, previous.text) != (value, fact.text):
                    raise ConflictingFactError(f"Conflicting values for {key}")
                stats.facts_duplicates_collapsed += 1
                continue
            seen[key] = fact
            facts.append(fact)
    stats.facts_emitted = len(facts)
    stats.facts_plain = sum(not fact.members for fact in facts)
    stats.facts_dimensional = len(facts) - stats.facts_plain
    stats.facts_text = sum(fact.text is not None for fact in facts)
    if stats.facts_plain < 70:
        stats.warnings.append("Fewer than 70 plain facts emitted")
    return tuple(facts), stats


def extract_package(package: Path) -> ExtractedPackage:
    """Extract one package into typed filing, fact and diagnostic records.

    Args:
        package: Unpacked package directory.
    Returns:
        Complete deterministic extraction result.
    Raises:
        PackageError: Package or filing data violates the extraction contract.
    """
    filing, contexts = extract_filing(package)
    facts, stats = extract_facts(package, contexts)
    if "IDR" not in filing.currency:
        stats.warnings.append("Non-IDR currency is unsampled; values stored as filed")
    return ExtractedPackage(
        replace(filing, warnings=tuple(stats.warnings)), facts, stats
    )


def digest(facts: Sequence[Fact]) -> str:
    """Hash sorted parser output using the notebook's regression serialization.

    Args:
        facts: Parsed facts in any order.
    Returns:
        Stable SHA-256 hex digest.
    """
    lines = sorted(
        f"{f.role_code}|{f.role_title}|{f.statement}|{f.concept}|{f.label}|"
        f"{f.is_instant}|{','.join(f.members)}|{f.numeric.value if f.numeric else None}|{f.text}"
        for f in facts
    )
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()
