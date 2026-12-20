"""The PDF is a readable file that says what was resolved and what the web adds."""

import re
from datetime import date

from report.pdf.report import render_report
from report.records import Period
from report.schemas import ResolvedRequest
from report.web_search.records import WebClaim, WebContext, WebTopic

UNAVAILABLE = WebContext((), unavailable=True)


def resolved(entity_name: str = "PT Contoh (Persero) Tbk.") -> ResolvedRequest:
    return ResolvedRequest(
        ticker="AAAA",
        entity_name=entity_name,
        fiscal_years=[2024, 2025],
        available_fiscal_years=[2025],
        missing_fiscal_years=[2024],
        latest_interim=Period(2026, 3),
    )


def claim(
    text: str,
    url: str,
    topic: WebTopic = "profile",
    accessed_on: date = date(2026, 12, 1),
) -> WebClaim:
    return WebClaim(topic, text, url, url.split("/")[2], accessed_on)


def shown_lines(pdf: bytes) -> list[str]:
    """Read back the text lines in the order the pages show them."""
    return [
        re.sub(rb"\\([\\()])", rb"\1", line).decode("cp1252")
        for line in re.findall(rb"^\((.*)\) Tj T\*$", pdf, re.MULTILINE)
    ]


def assert_offsets_point_at_their_objects(pdf: bytes) -> None:
    assert pdf.startswith(b"%PDF-1.4")
    assert pdf.endswith(b"%%EOF\n")

    startxref = int(re.findall(rb"startxref\n(\d+)\n", pdf)[0])
    assert pdf[startxref:].startswith(b"xref\n")

    offsets = re.findall(rb"(\d{10}) 00000 n ", pdf)
    assert offsets
    for number, offset in enumerate(offsets, start=1):
        assert pdf[int(offset) :].startswith(b"%d 0 obj" % number)


def test_report_names_issuer_years_and_gaps() -> None:
    pdf = render_report(resolved(), UNAVAILABLE)

    assert b"placeholder" in pdf.lower()
    assert b"AAAA" in pdf
    assert rb"PT Contoh \(Persero\) Tbk." in pdf
    assert b"Missing annual filings: 2024" in pdf
    assert b"Latest interim filing: 2026 Q3" in pdf


def test_short_report_is_one_page_with_valid_offsets() -> None:
    pdf = render_report(resolved("PT Contoh — Ünïcode Tbk."), UNAVAILABLE)

    assert b"/Count 1 " in pdf
    assert_offsets_point_at_their_objects(pdf)


def test_claims_are_grouped_by_topic_with_numbered_sources() -> None:
    context = WebContext(
        (
            claim("Menghadapi risiko kredit.", "https://risk.example/r", "risks"),
            claim("Memiliki 50 cabang.", "https://news.example/a"),
            claim("Berdiri pada 1957.", "https://other.example/b"),
            claim("Memiliki 90 ATM.", "https://news.example/a"),
        ),
        unavailable=False,
    )

    lines = shown_lines(render_report(resolved(), context))

    assert lines[lines.index("Web context") :] == [
        "Web context",
        "",
        "Company profile",
        "- Memiliki 50 cabang. [1]",
        "- Berdiri pada 1957. [2]",
        "- Memiliki 90 ATM. [1]",
        "",
        "Key risks",
        "- Menghadapi risiko kredit. [3]",
        "",
        "Sources",
        "[1] news.example - accessed 2026-12-01 - https://news.example/a",
        "[2] other.example - accessed 2026-12-01 - https://other.example/b",
        "[3] risk.example - accessed 2026-12-01 - https://risk.example/r",
    ]


def test_page_found_on_two_days_is_listed_with_both_dates() -> None:
    url = "https://news.example/a"
    context = WebContext(
        (claim("Satu.", url), claim("Dua.", url, "risks", date(2026, 12, 9))),
        unavailable=False,
    )

    lines = shown_lines(render_report(resolved(), context))

    assert "- Satu. [1]" in lines
    assert "- Dua. [2]" in lines
    assert lines[-2:] == [
        "[1] news.example - accessed 2026-12-01 - https://news.example/a",
        "[2] news.example - accessed 2026-12-09 - https://news.example/a",
    ]


def test_topic_without_claims_has_no_heading() -> None:
    context = WebContext((claim("Satu.", "https://a.example/a"),), unavailable=False)

    assert "Key risks" not in shown_lines(render_report(resolved(), context))


def test_long_source_url_is_shown_whole() -> None:
    url = "https://a.example/" + "laporan-tahunan/" * 12 + "akhir.pdf"
    context = WebContext((claim("Satu.", url),), unavailable=False)

    lines = shown_lines(render_report(resolved(), context))

    assert max(map(len, lines)) <= 80
    assert url in "".join(lines)


def test_capital_heavy_url_stays_inside_the_page() -> None:
    url = "https://a.example/" + "LAPORAN%20TAHUNAN%20" * 8
    pdf = render_report(resolved(), WebContext((claim("Satu.", url),), False))
    # Helvetica advance widths per 1000 units; anything else here is at most 722 wide.
    widths = {
        "%": 889,
        "0": 556,
        "2": 556,
        "L": 556,
        "T": 611,
        "P": 667,
        "A": 667,
        "O": 778,
    }

    (size,) = re.findall(rb"/F1 (\d+) Tf", pdf)
    widest = max(
        sum(widths.get(character, 722) for character in line) * int(size) / 1000
        for line in shown_lines(pdf)
        if "%20" in line
    )

    assert 56 + widest <= 595


def test_unavailable_context_says_so() -> None:
    lines = shown_lines(render_report(resolved(), UNAVAILABLE))

    assert lines[-1] == "Web information is not available."
    assert "Sources" not in lines


def test_available_context_without_claims_says_none_verified() -> None:
    lines = shown_lines(render_report(resolved(), WebContext((), unavailable=False)))

    assert lines[-1] == "No verified web information was found."
    assert "Sources" not in lines


def test_long_report_spans_pages_without_losing_lines() -> None:
    claims = tuple(
        claim(f"Klaim {index} → ünïcode (lihat).", f"https://a.example/{index}")
        for index in range(40)
    )

    pdf = render_report(resolved(), WebContext(claims, unavailable=False))

    (count,) = re.findall(rb"/Count (\d+) ", pdf)
    assert int(count) == len(re.findall(rb"/Type /Page ", pdf)) == 3
    assert_offsets_point_at_their_objects(pdf)
    lines = shown_lines(pdf)
    assert [line for line in lines if line.startswith("- ")] == [
        f"- Klaim {index} ? ünïcode (lihat). [{index + 1}]" for index in range(40)
    ]
    assert lines[-1].startswith("[40] a.example")
