"""The placeholder PDF is a readable file that says what was resolved."""

import re

from report.pdf import render_placeholder
from report.records import Period
from report.schemas import ResolvedRequest


def resolved(entity_name: str = "PT Contoh (Persero) Tbk.") -> ResolvedRequest:
    return ResolvedRequest(
        ticker="AAAA",
        entity_name=entity_name,
        fiscal_years=[2024, 2025],
        available_fiscal_years=[2025],
        missing_fiscal_years=[2024],
        latest_interim=Period(2026, 3),
    )


def test_placeholder_names_issuer_years_and_gaps() -> None:
    pdf = render_placeholder(resolved())

    assert b"placeholder" in pdf.lower()
    assert b"AAAA" in pdf
    assert rb"PT Contoh \(Persero\) Tbk." in pdf
    assert b"Missing annual filings: 2024" in pdf
    assert b"Latest interim filing: 2026 Q3" in pdf


def test_placeholder_offsets_point_at_their_objects() -> None:
    pdf = render_placeholder(resolved("PT Contoh — Ünïcode Tbk."))

    assert pdf.startswith(b"%PDF-1.4")
    assert pdf.endswith(b"%%EOF\n")

    startxref = int(re.findall(rb"startxref\n(\d+)\n", pdf)[0])
    assert pdf[startxref:].startswith(b"xref\n")

    offsets = re.findall(rb"(\d{10}) 00000 n ", pdf)
    for number, offset in enumerate(offsets, start=1):
        assert pdf[int(offset) :].startswith(b"%d 0 obj" % number)
