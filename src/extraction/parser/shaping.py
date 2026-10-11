"""Explicit row shaping at the boundary with db/schema.sql."""

import json
from collections.abc import Sequence
from dataclasses import astuple, dataclass

from extraction.parser.errors import FilingValidationError, RoleIdentityError
from extraction.parser.models import Fact, Filing

FILING_COLUMNS = (
    "source_sha256",
    "ticker",
    "entity_name",
    "fiscal_year",
    "quarter",
    "entry_point",
    "entity_main_industry",
    "sector",
    "subsector",
    "industry",
    "subindustry",
    "controlling_shareholder",
    "currency",
    "conversion_rate",
    "level_of_rounding",
    "audit_status",
    "auditor_opinion",
    "warnings",
)
ROLE_COLUMNS = ("filing_id", "role_code", "role_title", "statement")
FACT_COLUMNS = (
    "filing_id",
    "role_code",
    "concept",
    "members",
    "is_instant",
    "label",
    "unit",
    "raw_text",
    "raw_scale",
    "raw_sign",
    "value",
)
DISCLOSURE_COLUMNS = (
    "filing_id",
    "role_code",
    "concept",
    "members",
    "is_instant",
    "label",
    "text",
)


@dataclass(frozen=True, slots=True)
class ChildRows:
    """Column-ordered argument sets for the three child tables."""

    roles: tuple[tuple[object, ...], ...]
    facts: tuple[tuple[object, ...], ...]
    disclosures: tuple[tuple[object, ...], ...]


def to_filing_row(filing: Filing) -> tuple[object, ...]:
    """Shape parent arguments, encoding warnings as JSON for asyncpg.

    Args:
        filing: Extracted parent metadata.
    Returns:
        Values in FILING_COLUMNS order.
    """
    return (*astuple(filing)[:-1], json.dumps(filing.warnings))


def shape_children(facts: Sequence[Fact], filing_id: int) -> ChildRows:
    """Collapse roles and partition numeric and text records without losing members.

    Args:
        facts: Surviving parser records.
        filing_id: Database-generated parent identity.
    Returns:
        Explicit child rows for each table.
    Raises:
        RoleIdentityError: Role identities disagree or a title is missing.
        FilingValidationError: A record has neither or both numeric and text content.
    """
    roles: dict[str, tuple[str, str]] = {}
    numbers: list[tuple[object, ...]] = []
    disclosures: list[tuple[object, ...]] = []
    for fact in facts:
        if fact.role_title is None:
            raise RoleIdentityError(f"Role title missing for {fact.role_code}")
        identity = (fact.role_title, fact.statement)
        if fact.role_code in roles and roles[fact.role_code] != identity:
            raise RoleIdentityError(f"Conflicting role identity: {fact.role_code}")
        roles[fact.role_code] = identity
        common = (
            filing_id,
            fact.role_code,
            fact.concept,
            list(fact.members),
            fact.is_instant,
            fact.label,
        )
        if (fact.numeric is None) == (fact.text is None):
            raise FilingValidationError(
                "A fact must contain exactly one of number or text"
            )
        if fact.numeric is not None:
            numbers.append((*common, *astuple(fact.numeric)))
        else:
            disclosures.append((*common, fact.text))
    return ChildRows(
        tuple((filing_id, code, *identity) for code, identity in sorted(roles.items())),
        tuple(numbers),
        tuple(disclosures),
    )
