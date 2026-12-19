"""Which drafted claims survive the check against their quoted source."""

from datetime import UTC, date, datetime

import pytest

from report.web_search.claims import MAX_CLAIMS, verify_claims
from report.web_search.records import WebClaim, WebTopic
from report.web_search.schemas import ClaimDraft, ContextDraft, TopicSearch, WebResult

URL = "https://news.example/a"
CONTENT = "Perseroan membuka   50 cabang baru di Jawa pada tahun ini."
QUOTE = "membuka 50 cabang baru di Jawa"
MORNING = datetime(2026, 12, 1, 3, tzinfo=UTC)


def claim(
    text: str = "Perseroan membuka 50 cabang baru.",
    quote: str = QUOTE,
    source_url: str = URL,
    topic: WebTopic = "profile",
) -> ClaimDraft:
    """Draft one claim, backed by the sample page unless told otherwise."""
    return ClaimDraft(topic=topic, text=text, source_url=source_url, quote=quote)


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


def test_claim_quoting_its_source_passes_with_site_and_access_date() -> None:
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
        pytest.param(claim(quote="menutup 50 cabang lama di Jawa"), id="made-up quote"),
        pytest.param(claim(quote="50 cabang"), id="short quote"),
        pytest.param(claim(quote="   50 cabang           "), id="padded short quote"),
        pytest.param(claim(text="Membuka 60 cabang."), id="number not in quote"),
        pytest.param(claim(text="Membuka 5 cabang."), id="part of a quoted number"),
    ],
)
def test_unbacked_claim_is_dropped_and_others_stay(unbacked: ClaimDraft) -> None:
    kept = verify(unbacked, claim())

    assert [item.text for item in kept] == ["Perseroan membuka 50 cabang baru."]


@pytest.mark.parametrize(
    ("text", "passes"),
    [("Ada 1.200 karyawan.", True), ("Ada 1.250 karyawan.", False)],
)
def test_number_with_separators_must_match_exactly(text: str, passes: bool) -> None:
    content = "Perseroan mempekerjakan 1.200 karyawan tetap."
    drafted = claim(text=text, quote="mempekerjakan 1.200 karyawan tetap")

    assert bool(verify(drafted, content=content)) is passes


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("Ada 500 cabang.", "500 cabang aktif di seluruh Indonesia"),
        ("Ada 1 cabang.", "Perseroan mengoperasikan 1"),
    ],
)
def test_quote_cut_inside_a_number_is_dropped(text: str, quote: str) -> None:
    content = "Perseroan mengoperasikan 1.500 cabang aktif di seluruh Indonesia."

    assert verify(claim(text=text, quote=quote), content=content) == ()


def test_number_ending_the_sentence_still_matches() -> None:
    drafted = claim(text="Berdiri sejak 1998.", quote="Perseroan berdiri pada 1998")

    assert len(verify(drafted, content="Perseroan berdiri pada 1998.")) == 1


def test_case_and_whitespace_differences_still_pass() -> None:
    assert len(verify(claim(quote="MEMBUKA 50 cabang\n baru  di jawa"))) == 1


def test_claim_without_numbers_needs_only_its_quote() -> None:
    assert len(verify(claim(text="Perseroan berekspansi di Jawa."))) == 1


def test_first_claims_are_kept_in_order_up_to_the_limit() -> None:
    texts = [f"Klaim {'x' * index}" for index in range(MAX_CLAIMS + 5)]

    kept = verify(*[claim(text=text) for text in texts])

    assert [item.text for item in kept] == texts[:MAX_CLAIMS]


def test_dropped_claims_do_not_use_up_the_limit() -> None:
    made_up = [claim(quote="kutipan karangan yang panjang")] * MAX_CLAIMS

    assert len(verify(*made_up, claim())) == 1


def test_empty_draft_keeps_nothing() -> None:
    assert verify() == ()
