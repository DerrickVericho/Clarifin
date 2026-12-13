"""Render the report file a user downloads."""

import re
import textwrap

from report.schemas import ResolvedRequest

LINE_CHARACTERS = 80


# ponytail: hand-written one-page PDF, so the placeholder needs no dependency. Replace it
# with the real renderer once the report has content to lay out.
def render_placeholder(request: ResolvedRequest) -> bytes:
    """Render one page that says what was resolved and that the report is not built yet."""
    interim = request.latest_interim
    paragraphs = [
        f"{request.ticker} - {request.entity_name}",
        "PLACEHOLDER: the report content is not built yet.",
        f"Requested fiscal years: {_join(request.fiscal_years)}",
        f"Available annual filings: {_join(request.available_fiscal_years)}",
        f"Missing annual filings: {_join(request.missing_fiscal_years)}",
        "Latest interim filing: "
        + (f"{interim.fiscal_year} Q{interim.quarter}" if interim else "none"),
    ]
    lines = [
        line
        for paragraph in paragraphs
        for line in textwrap.wrap(paragraph, LINE_CHARACTERS)
    ]

    return _one_page_pdf(lines)


def report_filename(request: ResolvedRequest) -> str:
    """Name the download after the issuer and its years, safe inside an HTTP header."""
    ticker = re.sub(r"[^A-Za-z0-9]", "_", request.ticker)
    return f"{ticker}_{request.fiscal_years[0]}-{request.fiscal_years[-1]}.pdf"


def _join(years: list[int]) -> str:
    """List years for reading, or say there are none."""
    return ", ".join(map(str, years)) or "none"


def _one_page_pdf(lines: list[str]) -> bytes:
    """Build an A4 PDF that shows the lines from the top in a standard font."""
    shown = b"\n".join(b"(%s) Tj T*" % _escape(line) for line in lines)
    content = b"BT /F1 12 Tf 20 TL 56 780 Td\n" + shown + b"\nET"

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
            b" /Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
        (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica"
            b" /Encoding /WinAnsiEncoding >>"
        ),
    ]

    pdf = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)

    size = len(objects) + 1
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return (
        pdf
        + b"xref\n0 %d\n0000000000 65535 f \n%s" % (size, table)
        + b"trailer\n<< /Size %d /Root 1 0 R >>\n" % size
        + b"startxref\n%d\n%%%%EOF\n" % len(pdf)
    )


def _escape(text: str) -> bytes:
    """Encode text for a PDF string, replacing characters the font cannot show."""
    encoded = text.encode("cp1252", errors="replace")
    return re.sub(rb"([\\()])", rb"\\\1", encoded)
