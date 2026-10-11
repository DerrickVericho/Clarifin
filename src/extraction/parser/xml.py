"""XML parsing rules from EXTRACTION_METHODOLOGY sections 3–5."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal, DecimalException, localcontext
from pathlib import Path

from lxml import etree

from extraction.parser.errors import FilingValidationError
from extraction.parser.models import Numeric, Period

IX = "{http://www.xbrl.org/2008/inlineXBRL}"
NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"


def parse_xml(path: Path) -> etree._Element:
    """Read XML without resolving entities or accessing external resources.

    Args:
        path: Role document to read.
    Returns:
        Recovered XML root.
    Raises:
        FilingValidationError: The document is empty or contains a DTD.
        etree.XMLSyntaxError: XML cannot be recovered.
    """
    tree = etree.parse(
        str(path),
        etree.XMLParser(
            recover=True,
            huge_tree=True,
            resolve_entities=False,
            no_network=True,
            load_dtd=False,
        ),
    )
    root = tree.getroot()
    if root is None or tree.docinfo.internalDTD is not None:
        raise FilingValidationError("Empty XML or unsupported DTD")
    return root


def element_text(element: etree._Element) -> str:
    """Collapse whitespace in an element's descendant text.

    Args:
        element: Tagged element.
    Returns:
        Normalized text.
    """
    return " ".join(
        "".join(
            text.decode() if isinstance(text, bytes) else text
            for text in element.itertext()
        ).split()
    )


def concept_name(element: etree._Element) -> str:
    """Read a concept's local name.

    Args:
        element: Tagged element.
    Returns:
        Concept without its namespace prefix.
    Raises:
        FilingValidationError: The name attribute is absent.
    """
    name = element.get("name")
    if not name:
        raise FilingValidationError("Tagged element has no concept name")
    return name.split(":")[-1]


def read_dei(root: etree._Element) -> dict[str, str | None]:
    """Collect DEI values while preserving nil fields.

    Args:
        root: DEI XML root.
    Returns:
        Concept-to-value lookup.
    Raises:
        FilingValidationError: A concept name is absent.
    """
    return {
        concept_name(el): None if el.get(NIL) == "true" else element_text(el)
        for el in root.iter(IX + "nonNumeric", IX + "nonFraction")
    }


def resolve_contexts(dei: Mapping[str, str | None]) -> dict[str, Period]:
    """Resolve the seven context names, tolerating absent comparative dates.

    Args:
        dei: DEI field lookup.
    Returns:
        Context-to-period lookup.
    Raises:
        FilingValidationError: A reported date is invalid.
    """
    dates = {}
    for key in (
        "CurrentPeriodStartDate",
        "CurrentPeriodEndDate",
        "PriorPeriodStartDate",
        "PriorPeriodEndDate",
        "PriorYearEndDate",
        "Prior2YearEndDate",
    ):
        value = dei.get(key)
        try:
            dates[key] = (
                datetime.strptime(value, "%B %d, %Y").replace(tzinfo=UTC).date()
                if value
                else None
            )
        except ValueError as exc:
            raise FilingValidationError(f"Invalid DEI date: {key}") from exc
    current_end = dates["CurrentPeriodEndDate"]
    prior_end = dates["PriorPeriodEndDate"]
    year_end = dates["PriorYearEndDate"]
    return {
        "CurrentYearDuration": Period(
            dates["CurrentPeriodStartDate"], current_end, False
        ),
        "CurrentYearInstant": Period(None, current_end, True),
        "PriorYearDuration": Period(dates["PriorPeriodStartDate"], prior_end, False),
        "PriorYearInstant": Period(None, prior_end, True),
        "PriorEndYearDuration": Period(
            year_end.replace(month=1, day=1) if year_end else None, year_end, False
        ),
        "PriorEndYearInstant": Period(None, year_end, True),
        "Prior2YearsInstant": Period(None, dates["Prior2YearEndDate"], True),
    }


def read_numeric(element: etree._Element, *, require_unit: bool = True) -> Numeric:
    """Compute an exact signed and scaled number from its audit trail.

    Args:
        element: Non-nil numeric element.
        require_unit: Require a unit for facts, unlike the DEI conversion rate.
    Returns:
        Numeric value and source attributes.
    Raises:
        FilingValidationError: Numeric content or required attributes are invalid.
    """
    raw_text = element_text(element)
    unit = element.get("unitRef", "")
    try:
        scale = int(element.get("scale", ""))
        number = Decimal(raw_text.replace(",", ""))
        if not number.is_finite() or abs(scale) > 1000 or (require_unit and not unit):
            raise ValueError("Invalid numeric attributes")
        sign = -1 if element.get("sign") == "-" else 1
        with localcontext() as context:
            context.prec = max(28, len(number.as_tuple().digits) + abs(scale) + 2)
            value = sign * number * Decimal(10) ** scale
    except (ValueError, DecimalException) as exc:
        raise FilingValidationError("Invalid numeric content, unit or scale") from exc
    return Numeric(unit, raw_text, scale, sign, value)


def row_label(element: etree._Element) -> str | None:
    """Find the first non-tagged label cell in the containing table row.

    Args:
        element: Tagged fact element.
    Returns:
        Row label, or none when absent.
    """
    row: etree._Element | None = element
    while row is not None and (
        not isinstance(row.tag, str) or etree.QName(row).localname != "tr"
    ):
        row = row.getparent()
    if row is not None:
        for cell in row:
            if any(
                isinstance(child.tag, str) and child.tag.startswith(IX)
                for child in cell.iter()
            ):
                continue
            label = element_text(cell)
            if label:
                return label
    return None
