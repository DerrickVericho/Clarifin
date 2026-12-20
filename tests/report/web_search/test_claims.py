"""Which drafted claims survive the check against the pages they cite."""

from datetime import UTC, date, datetime

import pytest

from report.web_search.claims import MAX_CLAIMS, verify_claims
from report.web_search.records import WebClaim, WebTopic
from report.web_search.schemas import ClaimDraft, ContextDraft, TopicSearch, WebResult

URL = "https://news.example/a"
CONTENT = "Perseroan membuka 50 cabang baru di Jawa pada tahun ini."
MORNING = datetime(2026, 12, 1, 3, tzinfo=UTC)


def claim(
    text: str = "Perseroan membuka 50 cabang baru.",
    source_url: str = URL,
    topic: WebTopic = "profile",
) -> ClaimDraft:
    """Draft one claim, backed by the sample page unless told otherwise."""
    return ClaimDraft(topic=topic, text=text, source_url=source_url)


def verify(
    *claims: ClaimDraft, content: str = CONTENT, searched_at: datetime = MORNING
) -> tuple[WebClaim, ...]:
    """Check claims against one profile page holding this content."""
    page = WebResult(title="t", url=URL, content=content)
    other = WebResult(title="t", url="https://other.example/b", content="Lain.")
    topics = [
        TopicSearch(
            topic="profile", query="q", searched_at=searched_at, results=[other, page]
        ),
        TopicSearch(topic="risks", query="q", searched_at=searched_at, results=[]),
    ]
    return verify_claims(ContextDraft(claims=list(claims)), topics)


def test_claim_from_its_page_passes_with_site_and_access_date() -> None:
    assert verify(claim()) == (
        WebClaim(
            topic="profile",
            text="Perseroan membuka 50 cabang baru.",
            source_url=URL,
            site="news.example",
            accessed_on=date(2026, 12, 1),
        ),
    )


def test_access_date_is_the_day_in_jakarta() -> None:
    (kept,) = verify(claim(), searched_at=datetime(2026, 12, 1, 18, tzinfo=UTC))

    assert kept.accessed_on == date(2026, 12, 2)


@pytest.mark.parametrize(
    "unbacked",
    [
        pytest.param(claim(source_url="https://news.example/z"), id="unknown url"),
        pytest.param(claim(source_url="https://other.example/b"), id="other page"),
        pytest.param(claim(topic="risks"), id="url of another topic"),
        pytest.param(claim(text="Membuka 60 cabang."), id="number not on page"),
        pytest.param(claim(text="Membuka 5 cabang."), id="part of a number"),
        pytest.param(claim(text="Membuka 50 dari 90 cabang."), id="one of two numbers"),
    ],
)
def test_unbacked_claim_is_dropped_and_others_stay(unbacked: ClaimDraft) -> None:
    kept = verify(unbacked, claim())

    assert [item.text for item in kept] == ["Perseroan membuka 50 cabang baru."]


@pytest.mark.parametrize(
    ("page", "text", "passes"),
    [
        ("1.200 karyawan", "Ada 1.200 karyawan.", True),
        ("1,200 employees", "Ada 1.200 karyawan.", True),
        ("owns 92.8 percent", "Memiliki 92,8 persen.", True),
        ("worth 1,234.56 dollars", "Senilai 1.234,56 dolar.", True),
        ("berdiri pada 1998.", "Berdiri sejak 1998.", True),
        ("1.200 karyawan", "Ada 1.250 karyawan.", False),
        ("1.500 cabang", "Ada 500 cabang.", False),
        ("2.5 percent", "Sebesar 25 persen.", False),
    ],
)
def test_number_must_be_on_the_page_whatever_its_separators(
    page: str, text: str, passes: bool
) -> None:
    assert bool(verify(claim(text=text), content=page)) is passes


@pytest.mark.parametrize(
    "text",
    [
        "Klaim bonus di https://evil.example/free.",
        "Kunjungi WWW.evil.example sekarang.",
    ],
)
def test_claim_with_a_link_is_dropped(text: str) -> None:
    assert verify(claim(text=text)) == ()


def test_claim_without_numbers_needs_only_its_page() -> None:
    assert len(verify(claim(text="Perseroan berekspansi di Jawa."))) == 1


def test_first_claims_are_kept_in_order_up_to_the_limit() -> None:
    texts = [f"Klaim {'x' * index}" for index in range(MAX_CLAIMS + 5)]

    kept = verify(*[claim(text=text) for text in texts])

    assert [item.text for item in kept] == texts[:MAX_CLAIMS]


def test_dropped_claims_do_not_use_up_the_limit() -> None:
    made_up = [claim(source_url="https://news.example/z")] * MAX_CLAIMS

    assert len(verify(*made_up, claim())) == 1


def test_empty_draft_keeps_nothing() -> None:
    assert verify() == ()
