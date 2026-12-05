import asyncio
import json
import logging
import os
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI

from extraction.errors import (
    WatcherForbiddenException,
    WatcherNotFoundException,
    WatcherUnauthenticatedException,
    WatcherUnexpectedAnswerException,
)
from extraction.records import FileStamp
from extraction.schemas import (
    FailureNote,
    FilingSummary,
    IngestResult,
    StoredCounts,
)
from extraction.watcher import __main__ as entry
from extraction.watcher.__main__ import create_client, main
from extraction.watcher.files import (
    Snapshot,
    log_retry,
    move_file,
    ready_files,
    stamp_file,
    stored_name,
    take_snapshot,
)
from extraction.watcher.folder import FolderWatcher
from shared.config.settings import IngestSettings
from shared.exceptions.errors import AppException
from tests.extraction.test_ingest import (
    TEST_API_KEY,
    application,
    database,
    package_zip,
    raw_connection,
)

Handler = Callable[[httpx2.Request], httpx2.Response]


def test_a_file_is_ready_only_when_its_stamp_is_unchanged(tmp_path: Path) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"data")
    first = take_snapshot(tmp_path)

    assert ready_files({}, first) == []
    assert ready_files(first, take_snapshot(tmp_path)) == [file]

    with file.open("ab") as handle:
        handle.write(b"more")

    assert ready_files(first, take_snapshot(tmp_path)) == []


def test_an_empty_placeholder_is_never_ready(tmp_path: Path) -> None:
    (tmp_path / "a.zip").write_bytes(b"")
    snapshot = take_snapshot(tmp_path)

    assert ready_files(snapshot, take_snapshot(tmp_path)) == []


def test_only_zip_files_directly_in_the_folder_are_listed(tmp_path: Path) -> None:
    for name in ("a.zip", "b.ZIP", "inlineXBRL (1).zip", "c.zip.crdownload"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "done").mkdir()
    (tmp_path / "done" / "d.zip").write_bytes(b"x")

    names = {path.name for path in take_snapshot(tmp_path)}

    assert names == {"a.zip", "b.ZIP", "inlineXBRL (1).zip"}


def test_ready_files_are_oldest_first(tmp_path: Path) -> None:
    newer = tmp_path / "a.zip"
    older = tmp_path / "b.zip"
    newer.write_bytes(b"x")
    older.write_bytes(b"x")
    os.utime(newer, ns=(2_000_000_000, 2_000_000_000))
    os.utime(older, ns=(1_000_000_000, 1_000_000_000))
    snapshot: Snapshot = take_snapshot(tmp_path)

    assert ready_files(snapshot, snapshot) == [older, newer]
    assert snapshot[older] == FileStamp(size=1, modified_ns=1_000_000_000)


def test_an_unreadable_file_is_skipped_not_fatal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.zip").write_bytes(b"x")

    def refuse(self: Path) -> bool:
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "is_file", refuse)

    assert take_snapshot(tmp_path) == {}


def client_for(handler: Handler, key: str = TEST_API_KEY) -> httpx2.AsyncClient:
    """Build a client whose answers come from a stand-in for the proxy."""
    return httpx2.AsyncClient(
        transport=httpx2.MockTransport(handler),
        base_url="http://test",
        headers={"X-API-Key": key},
    )


def app_client(app: FastAPI, key: str = TEST_API_KEY) -> httpx2.AsyncClient:
    """Build a client that talks to the real application in process."""
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://test",
        headers={"X-API-Key": key},
    )


def watching(client: httpx2.AsyncClient, folder: Path, max_bytes: int) -> FolderWatcher:
    """Build a watcher for one folder."""
    return FolderWatcher(client, folder, 1, max_bytes)


def result_json(ticker: str = "ABCD") -> bytes:
    """Build a valid ingest answer for the given ticker."""
    result = IngestResult(
        status="ingested",
        filing_id=1,
        source_sha256="a" * 64,
        ingested_at=datetime.now(UTC),
        filing=FilingSummary(
            ticker=ticker, entity_name="X", fiscal_year=2024, quarter=4
        ),
        stored=StoredCounts(roles=1, numeric_facts=1, disclosures=1),
        warnings=[],
    )

    return result.model_dump_json().encode()


def error_answer(status: int, code: str) -> httpx2.Response:
    """Build an error answer shaped like the API's."""
    body = {"error": {"status_code": status, "code": code, "message": "m"}}

    return httpx2.Response(status, json=body)


def stamp_of(path: Path) -> FileStamp:
    """Stamp one file the way a poll lists it."""
    return take_snapshot(path.parent)[path]


def retry_reasons(caplog: pytest.LogCaptureFixture) -> list[str]:
    """List the reason of every watcher_retry record."""
    return [
        str(record.__dict__["reason"])
        for record in caplog.records
        if record.getMessage() == "watcher_retry"
    ]


def event_fields(
    caplog: pytest.LogCaptureFixture, event: str
) -> list[dict[str, object]]:
    """List the extra fields of every record of one event."""
    standard = {*vars(logging.makeLogRecord({})), "message", "asctime"}

    return [
        {key: value for key, value in vars(record).items() if key not in standard}
        for record in caplog.records
        if record.getMessage() == event
    ]


def test_a_stored_name_keeps_only_safe_ticker_characters() -> None:
    result = IngestResult.model_validate_json(result_json("A/B.C"))

    assert stored_name(result) == "A_B_C_2024_Q4_" + "a" * 12 + ".zip"


def test_a_file_moves_only_while_it_matches_its_stamp(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "a.zip"
    target = tmp_path / "done" / "b.zip"
    file.write_bytes(b"x")
    stamp = stamp_file(file)
    assert stamp.size == 1

    file.write_bytes(b"changed")
    with caplog.at_level(logging.WARNING):
        assert not move_file(file, stamp, target)

    assert file.exists()
    assert retry_reasons(caplog) == ["changed"]

    assert move_file(file, stamp_file(file), target)
    assert target.read_bytes() == b"changed"
    assert not file.exists()


def test_a_retry_logs_the_file_and_its_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        log_retry(Path("folder/a.zip"), "connection")

    assert event_fields(caplog, "watcher_retry") == [
        {"file": "a.zip", "reason": "connection"}
    ]


def test_a_stored_and_a_duplicate_file_move_to_done(tmp_path: Path) -> None:
    (tmp_path / "one.zip").write_bytes(package_zip())
    (tmp_path / "two.zip").write_bytes(package_zip(wrapper=True))

    async def scenario() -> list[str]:
        async with database() as engine:
            async with app_client(application(engine)) as client:
                for name in ("one.zip", "two.zip"):
                    file = tmp_path / name
                    await watching(client, tmp_path, 10**9).process_file(
                        file, stamp_of(file)
                    )

            async with raw_connection(engine) as connection:
                rows = await connection.fetch(
                    "SELECT ticker, fiscal_year, quarter, source_sha256 FROM filing"
                )

        return [
            f"{row['ticker']}_{row['fiscal_year']}_Q{row['quarter']}"
            f"_{row['source_sha256'][:12]}.zip"
            for row in rows
        ]

    stored = asyncio.run(scenario())
    assert len(stored) == 1
    assert list(tmp_path.glob("*.zip")) == []
    names = [path.name for path in (tmp_path / "done").iterdir()]
    assert names == stored


def test_a_corrupt_zip_moves_to_failed_with_its_reason(tmp_path: Path) -> None:
    file = tmp_path / "bad.zip"
    file.write_bytes(b"not a zip")

    async def scenario() -> None:
        async with (
            database() as engine,
            app_client(application(engine)) as client,
        ):
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    asyncio.run(scenario())

    moved = list((tmp_path / "failed").glob("*_bad.zip"))
    assert len(moved) == 1
    assert re.match(r"\d{8}T\d{6}Z_bad\.zip", moved[0].name)
    note = FailureNote.model_validate_json(
        moved[0].with_name(moved[0].name + ".json").read_text(encoding="utf-8")
    )
    assert note.status_code == 400
    assert note.code == "INVALID_ARCHIVE"


def test_a_wrong_key_stops_and_leaves_the_file(tmp_path: Path) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(package_zip())

    async def scenario() -> None:
        async with (
            database() as engine,
            app_client(application(engine), key="wrong") as client,
        ):
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with pytest.raises(WatcherUnauthenticatedException) as stopped:
        asyncio.run(scenario())

    assert stopped.value.status_code == 401
    assert stopped.value.code == "WATCHER_UNAUTHENTICATED"
    assert file.exists()


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (429, "rate_limited"),
        (502, "bad_gateway"),
        (503, "unavailable"),
        (504, "gateway_timeout"),
    ],
)
def test_unavailable_answers_leave_the_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, status: int, reason: str
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")

    async def scenario() -> None:
        async with client_for(lambda request: httpx2.Response(status)) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())

    assert file.exists()
    assert retry_reasons(caplog) == [reason]


def test_a_connection_error_leaves_the_file_and_tries_the_next(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    first = tmp_path / "a.zip"
    second = tmp_path / "b.zip"
    first.write_bytes(b"x")
    second.write_bytes(b"y")
    os.utime(first, ns=(1_000_000_000, 1_000_000_000))
    os.utime(second, ns=(2_000_000_000, 2_000_000_000))
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx2.ConnectError("down")

        return error_answer(400, "INVALID_ARCHIVE")

    async def scenario() -> None:
        async with client_for(handler) as client:
            folder = watching(client, tmp_path, 10**9)
            folder.previous = take_snapshot(tmp_path)
            await folder.run_pass()

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())

    assert retry_reasons(caplog) == ["connection"]
    assert {
        record.name
        for record in caplog.records
        if record.getMessage().startswith("watcher_")
    } == {"clarifin.watcher"}
    assert first.exists()
    assert not second.exists()
    assert len(list((tmp_path / "failed").glob("*_b.zip"))) == 1


@pytest.mark.parametrize(
    ("answer", "exception", "status_code"),
    [
        (httpx2.Response(302), WatcherUnexpectedAnswerException, 502),
        (httpx2.Response(403), WatcherForbiddenException, 403),
        (httpx2.Response(404), WatcherNotFoundException, 404),
        (
            httpx2.Response(200, html="<html></html>"),
            WatcherUnexpectedAnswerException,
            502,
        ),
    ],
)
def test_an_answer_that_judges_no_file_stops(
    tmp_path: Path,
    answer: httpx2.Response,
    exception: type[AppException],
    status_code: int,
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")

    async def scenario() -> None:
        async with client_for(lambda request: answer) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with pytest.raises(exception) as stopped:
        asyncio.run(scenario())

    assert type(stopped.value) is exception
    assert stopped.value.status_code == status_code
    assert file.exists()


@pytest.mark.parametrize(
    ("answer", "event", "reason"),
    [
        (httpx2.Response(200, content=result_json()), "watcher_uploaded", "duplicate"),
        (httpx2.Response(201, content=result_json()), "watcher_uploaded", "ingested"),
        (error_answer(400, "INVALID_ARCHIVE"), "watcher_rejected", "invalid_upload"),
        (error_answer(413, "UPLOAD_LIMIT_EXCEEDED"), "watcher_rejected", "too_large"),
        (error_answer(422, "INVALID_FILING"), "watcher_rejected", "invalid_filing"),
        (error_answer(500, "INGEST_FAILED"), "watcher_rejected", "ingest_failed"),
    ],
)
def test_each_filed_answer_logs_its_own_reason(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    answer: httpx2.Response,
    event: str,
    reason: str,
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")

    async def scenario() -> None:
        async with client_for(lambda request: answer) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with caplog.at_level(logging.INFO):
        asyncio.run(scenario())

    assert [fields["reason"] for fields in event_fields(caplog, event)] == [reason]


def test_an_oversized_file_is_rejected_without_a_request(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"12345")
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(500)

    async def scenario() -> None:
        async with client_for(handler) as client:
            await watching(client, tmp_path, 4).process_file(file, stamp_of(file))

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())

    assert calls == []
    assert [f["reason"] for f in event_fields(caplog, "watcher_rejected")] == [
        "too_large"
    ]
    moved = next((tmp_path / "failed").glob("*_a.zip"))
    note = json.loads(moved.with_name(moved.name + ".json").read_text(encoding="utf-8"))
    assert note["code"] == "UPLOAD_LIMIT_EXCEEDED"
    assert note["status_code"] is None


@pytest.mark.parametrize("status", [413, 422, 500])
def test_a_non_json_error_body_still_moves_the_file(
    tmp_path: Path, status: int
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, html="<p>refused</p>")

    async def scenario() -> None:
        async with client_for(handler) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    asyncio.run(scenario())

    moved = next((tmp_path / "failed").glob("*_a.zip"))
    note = FailureNote.model_validate_json(
        moved.with_name(moved.name + ".json").read_text(encoding="utf-8")
    )
    assert note.status_code == status
    assert note.code is None
    assert note.message is None


def test_a_ticker_cannot_escape_done(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(201, content=result_json("../x"))

    async def scenario() -> None:
        async with client_for(handler) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with caplog.at_level(logging.INFO):
        asyncio.run(scenario())

    names = [path.name for path in (tmp_path / "done").iterdir()]
    assert names == ["___x_2024_Q4_" + "a" * 12 + ".zip"]
    assert [path.name for path in tmp_path.iterdir()] == ["done"]
    assert event_fields(caplog, "watcher_uploaded") == [
        {
            "file": "a.zip",
            "reason": "ingested",
            "status_code": 201,
            "ticker": "../x",
            "fiscal_year": 2024,
            "quarter": 4,
            "filing_id": 1,
        }
    ]


def test_a_locked_file_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")

    def locked(self: Path) -> bytes:
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "read_bytes", locked)

    async def scenario() -> None:
        async with client_for(lambda request: httpx2.Response(500)) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())

    assert file.exists()
    assert retry_reasons(caplog) == ["file_locked"]


def test_a_note_that_cannot_be_written_does_not_undo_the_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")

    def refuse(self: Path, data: str, encoding: str | None = None) -> int:
        raise PermissionError("read-only")

    monkeypatch.setattr(Path, "write_text", refuse)

    async def scenario() -> None:
        async with client_for(lambda request: error_answer(400, "BAD")) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())

    assert len(list((tmp_path / "failed").glob("*_a.zip"))) == 1
    assert retry_reasons(caplog) == []
    assert event_fields(caplog, "watcher_rejected") == [
        {
            "file": "a.zip",
            "reason": "invalid_upload",
            "status_code": 400,
            "error_code": "BAD",
            "error_message": "m",
        }
    ]


def test_an_oversized_file_whose_note_cannot_be_written_is_not_a_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"12345")

    def refuse(self: Path, data: str, encoding: str | None = None) -> int:
        raise PermissionError("read-only")

    monkeypatch.setattr(Path, "write_text", refuse)

    async def scenario() -> None:
        async with client_for(lambda request: httpx2.Response(500)) as client:
            await watching(client, tmp_path, 4).process_file(file, stamp_of(file))

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())

    assert len(list((tmp_path / "failed").glob("*_a.zip"))) == 1
    assert retry_reasons(caplog) == []


@pytest.mark.parametrize(
    ("folder", "answer"),
    [
        ("failed", error_answer(400, "BAD")),
        ("done", httpx2.Response(201, content=result_json())),
    ],
)
def test_a_folder_that_cannot_be_created_leaves_the_file(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    folder: str,
    answer: httpx2.Response,
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"x")
    (tmp_path / folder).write_bytes(b"not a folder")

    async def scenario() -> None:
        async with client_for(lambda request: answer) as client:
            await watching(client, tmp_path, 10**9).process_file(file, stamp_of(file))

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())

    assert file.exists()
    assert retry_reasons(caplog) == ["file_locked"]
    assert not [r for r in caplog.records if r.getMessage() == "watcher_rejected"]
    assert not [r for r in caplog.records if r.getMessage() == "watcher_uploaded"]


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(201, content=result_json()),
        error_answer(400, "INVALID_ARCHIVE"),
    ],
)
def test_a_file_replaced_during_the_upload_stays(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, answer: httpx2.Response
) -> None:
    file = tmp_path / "a.zip"
    file.write_bytes(b"old")

    def handler(request: httpx2.Request) -> httpx2.Response:
        file.write_bytes(b"new content")
        return answer

    async def scenario() -> None:
        async with client_for(handler) as client:
            folder = watching(client, tmp_path, 10**9)
            folder.previous = take_snapshot(tmp_path)
            await folder.run_pass()

    with caplog.at_level(logging.INFO):
        asyncio.run(scenario())

    assert file.read_bytes() == b"new content"
    assert list(tmp_path.glob("*/*")) == []
    assert retry_reasons(caplog) == ["changed"]
    assert event_fields(caplog, "watcher_uploaded") == []
    assert event_fields(caplog, "watcher_rejected") == []


@pytest.mark.parametrize("content", [b"half", b"larger than the limit"])
def test_a_file_rewritten_before_its_turn_is_not_sent(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, content: bytes
) -> None:
    first = tmp_path / "a.zip"
    second = tmp_path / "b.zip"
    first.write_bytes(b"x")
    second.write_bytes(b"y")
    os.utime(first, ns=(1_000_000_000, 1_000_000_000))
    os.utime(second, ns=(2_000_000_000, 2_000_000_000))
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        second.write_bytes(content)
        return httpx2.Response(201, content=result_json())

    async def scenario() -> None:
        async with client_for(handler) as client:
            folder = watching(client, tmp_path, 10)
            folder.previous = take_snapshot(tmp_path)
            await folder.run_pass()

    with caplog.at_level(logging.INFO):
        asyncio.run(scenario())

    assert len(calls) == 1
    assert second.read_bytes() == content
    assert not list(tmp_path.glob("failed/*"))
    assert retry_reasons(caplog) == ["changed"]
    assert len(event_fields(caplog, "watcher_uploaded")) == 1
    assert event_fields(caplog, "watcher_rejected") == []


@pytest.fixture
def restored_logging() -> Iterator[None]:
    """Put the global loggers back after a test that configures them."""
    names = ("", "uvicorn.error", "uvicorn.access", "httpx2", "httpcore2")
    saved = [
        (log, log.handlers[:], log.level, log.propagate, log.disabled)
        for log in (logging.getLogger(name) for name in names)
    ]
    try:
        yield
    finally:
        for log, handlers, level, propagate, disabled in saved:
            log.handlers = handlers
            log.setLevel(level)
            log.propagate = propagate
            log.disabled = disabled


def test_the_client_posts_under_the_configured_base_path(tmp_path: Path) -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(500)

    settings = IngestSettings(
        ingest_api_url="http://host/api",  # type: ignore[arg-type]
        ingest_api_key="secret-key",  # type: ignore[arg-type]
        ingest_watch_dir=tmp_path,
    )

    async def scenario() -> None:
        async with create_client(settings, httpx2.MockTransport(handler)) as client:
            await client.post("v1/filings")

    asyncio.run(scenario())

    assert seen[0].url.path == "/api/v1/filings"
    assert seen[0].headers["X-API-Key"] == "secret-key"


def test_main_returns_one_when_the_key_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    restored_logging: None,
) -> None:
    (tmp_path / "a.zip").write_bytes(b"x")
    monkeypatch.setenv("INGEST_API_KEY", "secret-key")
    monkeypatch.setenv("INGEST_WATCH_DIR", str(tmp_path))
    monkeypatch.setenv("INGEST_POLL_SECONDS", "1")
    monkeypatch.setattr(
        entry,
        "create_client",
        lambda settings: client_for(lambda request: httpx2.Response(401)),
    )

    assert main() == 1

    output = capsys.readouterr().out
    events = [json.loads(line) for line in output.splitlines()]
    stopped = [e for e in events if e["event"] == "watcher_stopped"]
    assert [e["status_code"] for e in stopped] == [401]
    assert [e["error_code"] for e in stopped] == ["WATCHER_UNAUTHENTICATED"]
    assert [e["logger"] for e in stopped] == ["clarifin.watcher"]
    assert "secret-key" not in output
    for name in ("httpx2", "httpcore2.http11"):
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING


def test_main_returns_zero_on_interrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restored_logging: None
) -> None:
    monkeypatch.setenv("INGEST_API_KEY", "secret-key")
    monkeypatch.setenv("INGEST_WATCH_DIR", str(tmp_path))

    async def interrupted(self: FolderWatcher) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(FolderWatcher, "watch", interrupted)

    assert main() == 0
