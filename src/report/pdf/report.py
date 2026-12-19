"""What the downloaded report says: the resolved request, the web claims and their sources."""

import re

from report.pdf.document import text_document
from report.schemas import ResolvedRequest
from report.web_search.records import WebContext, WebTopic

TOPIC_TITLES: dict[WebTopic, str] = {
    "profile": "Company profile",
    "risks": "Key risks",
}


def render_report(request: ResolvedRequest, context: WebContext) -> bytes:
    """Render what was resolved and what the web adds, with its sources."""
    interim = request.latest_interim
    paragraphs = [
        f"{request.ticker} - {request.entity_name}",
        "PLACEHOLDER: the report content is not built yet.",
        f"Requested fiscal years: {_join(request.fiscal_years)}",
        f"Available annual filings: {_join(request.available_fiscal_years)}",
        f"Missing annual filings: {_join(request.missing_fiscal_years)}",
        "Latest interim filing: "
        + (f"{interim.fiscal_year} Q{interim.quarter}" if interim else "none"),
        "",
        "Web context",
        *_web_paragraphs(context),
    ]

    return text_document(paragraphs)


def report_filename(request: ResolvedRequest) -> str:
    """Name the download after the issuer and its years, safe inside an HTTP header."""
    ticker = re.sub(r"[^A-Za-z0-9]", "_", request.ticker)
    return f"{ticker}_{request.fiscal_years[0]}-{request.fiscal_years[-1]}.pdf"


def _join(years: list[int]) -> str:
    """List years for reading, or say there are none."""
    return ", ".join(map(str, years)) or "none"


def _web_paragraphs(context: WebContext) -> list[str]:
    """List the claims under their topic and then their sources, or say why there are none."""
    if context.unavailable:
        return ["Web information is not available."]
    if not context.claims:
        return ["No verified web information was found."]

    by_topic = {
        title: [claim for claim in context.claims if claim.topic == topic]
        for topic, title in TOPIC_TITLES.items()
    }
    cited = {
        claim.source_url: claim for claims in by_topic.values() for claim in claims
    }
    numbers = {url: number for number, url in enumerate(cited, start=1)}

    paragraphs: list[str] = []
    for title, claims in by_topic.items():
        if claims:
            paragraphs += ["", title]
            paragraphs += [
                f"- {claim.text} [{numbers[claim.source_url]}]" for claim in claims
            ]

    paragraphs += ["", "Sources"]
    paragraphs += [
        f"[{numbers[url]}] {claim.site} - accessed {claim.accessed_on} - {url}"
        for url, claim in cited.items()
    ]
    return paragraphs
