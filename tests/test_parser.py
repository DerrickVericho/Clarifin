"""Regression parity and extraction failure behaviour."""

from dataclasses import fields, replace
from decimal import Decimal
from pathlib import Path
from shutil import copytree

import pytest
from lxml import etree

from extraction.errors import (
    ConflictingFactException,
    EntryPointException,
    FilingValidationException,
    MissingDEIException,
    RoleIdentityException,
)
from extraction.parser.extract import extract_facts, extract_filing, extract_package
from extraction.parser.hashing import digest, package_sha256
from extraction.parser.models import ParsedFact, ParsedFiling
from extraction.parser.xml import (
    IX,
    concept_name,
    element_text,
    parse_xml,
    read_dei,
    read_numeric,
    resolve_contexts,
    row_label,
)
from extraction.services import shape_children
from shared.models.financial_report import (
    Disclosure,
    Fact,
    Filing,
    Role,
)

SAMPLES = Path(__file__).resolve().parents[1] / "data-sample"
EXPECTED = [
    ("ASII", "35361f5aa584", 2101, 1917, 184, 428, 7418, 2269),
    ("BBCA", "ae89bd153a33", 1517, 1478, 39, 436, 2425, 1549),
    ("BFIN", "a4f27f6e2883", 330, 231, 99, 141, 7063, 349),
    ("BSDE", "3e338b0a63bf", 475, 364, 111, 212, 10583, 527),
    ("PANS", "8dd757ac946e", 179, 156, 23, 119, 6234, 180),
    ("PNLF", "7e48e76fc5e3", 180, 180, 0, 74, 3148, 254),
    ("PTPP", "d2cd2f5f72e9", 258, 258, 0, 140, 10204, 306),
]


@pytest.mark.parametrize("ticker,expected,total,numeric,text,plain,nil,prior", EXPECTED)
def test_sample_parity(
    ticker: str,
    expected: str,
    total: int,
    numeric: int,
    text: int,
    plain: int,
    nil: int,
    prior: int,
) -> None:
    result = extract_package(SAMPLES / f"{ticker}XBRL")
    stats = result.statistics
    assert digest(result.facts)[:12] == expected
    assert digest(tuple(reversed(result.facts))) == digest(result.facts)
    assert (stats.facts_emitted, stats.facts_text, stats.facts_plain) == (
        total,
        text,
        plain,
    )
    assert (stats.facts_nil_skipped, stats.facts_prior_period_skipped) == (nil, prior)
    assert (
        stats.facts_tagged
        == nil
        + prior
        + stats.facts_unresolved_skipped
        + stats.facts_duplicates_collapsed
        + total
    )
    assert not result.filing.warnings
    assert all((fact.label is None) == bool(fact.members) for fact in result.facts)
    rows = shape_children(result.facts, 19)
    assert len(rows.facts) == numeric
    assert len(rows.disclosures) == text
    assert all(
        row.filing_id == 19 for row in (*rows.roles, *rows.facts, *rows.disclosures)
    )
    assert all(
        isinstance(row.members, list) for row in (*rows.facts, *rows.disclosures)
    )
    assert all(isinstance(row, Role) for row in rows.roles)
    assert all(isinstance(row, Fact) for row in rows.facts)
    assert all(isinstance(row, Disclosure) for row in rows.disclosures)


def test_orm_models_map_schema_columns() -> None:
    assert set(Filing.__table__.columns.keys()) == {"id", "ingested_at"} | {
        field.name for field in fields(ParsedFiling)
    }
    assert set(Role.__table__.columns.keys()) == {
        "filing_id",
        "role_code",
        "role_title",
        "statement",
    }
    assert set(Fact.__table__.columns.keys()) == {
        "id",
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
    }
    assert set(Disclosure.__table__.columns.keys()) == {
        "id",
        "filing_id",
        "role_code",
        "concept",
        "members",
        "is_instant",
        "label",
        "text",
    }


def test_metadata_contexts_and_exact_numeric(tmp_path: Path) -> None:
    result = extract_package(SAMPLES / "BBCAXBRL")
    assert result.filing.ticker == "BBCA"
    assert (result.filing.fiscal_year, result.filing.quarter) == (2026, 2)
    assert result.filing.conversion_rate == Decimal("17880.00000")
    assert any(
        f.numeric and f.numeric.value == Decimal(49765390000000)
        for f in result.facts
        if f.concept == "InterestIncome"
    )
    contexts = resolve_contexts({"CurrentPeriodEndDate": "June 30, 2026"})
    assert len(contexts) == 7
    assert contexts["PriorEndYearDuration"].start is None
    with pytest.raises(FilingValidationException):
        resolve_contexts({"CurrentPeriodEndDate": "not a date"})
    number = etree.fromstring(
        f'<ix:nonFraction xmlns:ix="{IX[1:-1]}" name="c:Amount" unitRef="IDR" sign="-" scale="-2">12345678901234567890123456789012345</ix:nonFraction>'
    )
    assert read_numeric(number).value == Decimal(
        "-123456789012345678901234567890123.45"
    )
    number.set("scale", "6")
    number.text = "1,234"
    assert read_numeric(number).value == Decimal(-1234000000)
    for invalid in ("NaN", "Infinity", "not-number"):
        number.text = invalid
        with pytest.raises(FilingValidationException):
            read_numeric(number)
    number.attrib.pop("name")
    with pytest.raises(FilingValidationException):
        concept_name(number)
    file = tmp_path / "role.html"
    file.write_text(
        '<!DOCTYPE root [<!ENTITY secret SYSTEM "file:///secret">]><root>&secret;</root>',
        encoding="utf-8",
    )
    with pytest.raises(FilingValidationException):
        parse_xml(file)
    assert row_label(etree.fromstring("<value> x </value>")) is None
    assert element_text(etree.fromstring("<value> x <b> y </b></value>")) == "x y"


def test_input_failures_and_hash(tmp_path: Path) -> None:
    with pytest.raises(MissingDEIException):
        extract_filing(tmp_path)
    package = copytree(SAMPLES / "PNLFXBRL", tmp_path / "package")
    assert package_sha256(package) == package_sha256(SAMPLES / "PNLFXBRL")
    (package / "1210000.html").write_text("mixed", encoding="utf-8")
    with pytest.raises(EntryPointException):
        extract_filing(package)
    (package / "1210000.html").unlink()
    for path in package.iterdir():
        if path.name != "1000000.html":
            path.rename(path.with_name("7" + path.name[1:]))
    with pytest.raises(EntryPointException, match="not verified"):
        extract_filing(package)


def test_role_failures_duplicates_and_warnings(tmp_path: Path) -> None:
    role = tmp_path / "1910000.html"
    role.write_text(
        f"""<root xmlns:ix="{IX[1:-1]}" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
    [1910000] Example
    <ix:nonNumeric name="c:Empty" xsi:nil="true"/>
    <ix:nonNumeric name="c:Unknown" contextRef="Unrecognized">x</ix:nonNumeric>
    <ix:nonNumeric name="c:Prior" contextRef="PriorYearInstant">x</ix:nonNumeric>
    <ix:nonNumeric name="c:Text" contextRef="CurrentYearInstant_1910000_Member">one</ix:nonNumeric>
    <ix:nonNumeric name="c:Text" contextRef="CurrentYearInstant_1910000_Member">one</ix:nonNumeric>
    </root>""",
        encoding="utf-8",
    )
    facts, stats = extract_facts(tmp_path, resolve_contexts({}))
    assert len(facts) == 1
    assert (
        stats.facts_nil_skipped,
        stats.facts_prior_period_skipped,
        stats.facts_unresolved_skipped,
        stats.facts_duplicates_collapsed,
    ) == (1, 1, 1, 1)
    assert facts[0].members == ("Member",)
    assert len(stats.warnings) == 3
    role.write_text(
        role.read_text().replace(">one</ix:nonNumeric>", ">two</ix:nonNumeric>", 1),
        encoding="utf-8",
    )
    with pytest.raises(ConflictingFactException):
        extract_facts(tmp_path, resolve_contexts({}))
    role.write_bytes(b"")
    _, stats = extract_facts(tmp_path, resolve_contexts({}))
    assert any("parse failed" in warning for warning in stats.warnings)
    assert read_dei(
        etree.fromstring(
            f'<root xmlns:ix="{IX[1:-1]}" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><ix:nonNumeric name="c:A" xsi:nil="true"/></root>'
        )
    ) == {"A": None}


def test_shaping_rejects_inconsistent_rows() -> None:
    fact = ParsedFact(
        "1210000",
        "[1210000] Example",
        "balance_sheet",
        "Amount",
        "Amount",
        (),
        True,
        None,
        "one",
    )
    with pytest.raises(RoleIdentityException):
        shape_children((fact, replace(fact, role_title="other")), 1)
    with pytest.raises(RoleIdentityException):
        shape_children((replace(fact, role_title=None),), 1)
    with pytest.raises(FilingValidationException):
        shape_children((replace(fact, text=None),), 1)
