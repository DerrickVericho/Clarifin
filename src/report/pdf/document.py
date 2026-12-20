"""Write plain paragraphs as the bytes of an A4 PDF."""

import re
import textwrap
from collections.abc import Sequence

# Together these keep a full line inside the page, even in a URL full of capitals.
FONT_SIZE = 10
LINE_CHARACTERS = 75
LINES_PER_PAGE = 36


# ponytail: hand-written plain-text PDF, so it needs no dependency. Replace it with the
# real renderer once the report has figures and tables to lay out.
def text_document(paragraphs: Sequence[str]) -> bytes:
    """Show the paragraphs in a standard font, wrapped, on as many A4 pages as needed."""
    # Wrapping an empty paragraph gives no line at all, and breaking at hyphens would cut URLs.
    lines = [
        line
        for paragraph in paragraphs
        for line in textwrap.wrap(paragraph, LINE_CHARACTERS, break_on_hyphens=False)
        or [""]
    ]
    pages = [
        lines[start : start + LINES_PER_PAGE]
        for start in range(0, len(lines), LINES_PER_PAGE)
    ]

    # Objects 1 to 3 are the catalog, the page list and the font; each page then adds two.
    page_numbers = range(4, 4 + 2 * len(pages), 2)
    kids = b" ".join(b"%d 0 R" % number for number in page_numbers)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(pages)),
        (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica"
            b" /Encoding /WinAnsiEncoding >>"
        ),
    ]
    for number, page in zip(page_numbers, pages, strict=True):
        shown = b"\n".join(b"(%s) Tj T*" % _escape(line) for line in page)
        content = b"BT /F1 %d Tf 20 TL 56 780 Td\n" % FONT_SIZE + shown + b"\nET"
        objects += [
            (
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]"
                b" /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>"
                % (number + 1)
            ),
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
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
