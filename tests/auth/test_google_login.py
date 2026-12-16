"""Google sign-in, browser sessions and the allowlist against real PostgreSQL and Redis."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI, Request
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from auth import cli, google
from auth.errors import (
    AuthUnavailableException,
    InvalidEmailException,
    LoginRejected,
    UnauthenticatedException,
    UserEmailTakenException,
    UserNotFoundException,
)
from auth.google import GoogleVerifier
from auth.records import AccessRole, GoogleIdentity, Principal
from auth.router import google_verifier
from auth.services import SessionService, UserService, hash_secret, session_key
from router import router as api_router
from shared.config.settings import AuthSettings, RedisSettings
from shared.resources import AppResources, create_redis_client
from shared.telemetry.tracing import Tracing
from tests.extraction.test_ingest import (
    TEST_API_KEY,
    HTTPResult,
    application,
    database,
    raw_connection,
    request,
    sessions,
    upload,
)

EMAIL = "analyst@example.com"
SUB = "google-sub-1"
IDENTITY = GoogleIdentity(sub=SUB, email=EMAIL, email_verified=True)
PICTURE = "https://lh3.googleusercontent.com/a/test-photo"
LIFETIME = timedelta(hours=1)

CONFIGURED = AuthSettings(
    google_client_id="test-client-id",
    google_client_secret=SecretStr("test-client-secret"),
    google_redirect_uri="http://localhost:8080/api/v1/auth/google/callback",
    session_cookie_secure=False,
)
CSRF = ((b"x-clarifin-csrf", b"1"), (b"sec-fetch-site", b"same-origin"))
UNREACHABLE_REDIS = RedisSettings(redis_url=SecretStr("redis://127.0.0.1:1/0"))


@asynccontextmanager
async def google_app(
    engine: AsyncEngine,
    outcome: GoogleIdentity | LoginRejected = IDENTITY,
    redis: RedisSettings | None = None,
    auth: AuthSettings = CONFIGURED,
    tracing: Tracing | None = None,
) -> AsyncIterator[FastAPI]:
    """Build the app with Google faked to return one identity or one refusal."""
    app = application(engine, auth=auth, redis=redis, tracing=tracing)

    async def verify(_: Request) -> GoogleIdentity:
        """Answer the callback the way Google would for this test."""
        if isinstance(outcome, LoginRejected):
            raise outcome
        return outcome

    def fake_verifier() -> GoogleVerifier:
        """Replace the real Google check."""
        return verify

    app.dependency_overrides[google_verifier] = fake_verifier
    try:
        yield app
    finally:
        resources = app.state.resources
        assert isinstance(resources, AppResources)
        await resources.redis.aclose()


async def get(
    app: FastAPI,
    path: str,
    headers: tuple[tuple[bytes, bytes], ...] = (),
    query: bytes = b"",
) -> HTTPResult:
    """Send a GET without the default API key header."""
    return await request(
        app,
        b"",
        content_type="",
        method="GET",
        path=path,
        query=query,
        headers=headers,
    )


async def post(
    app: FastAPI, path: str, headers: tuple[tuple[bytes, bytes], ...] = ()
) -> HTTPResult:
    """Send an empty POST without the default API key header."""
    return await request(
        app, b"", content_type="", method="POST", path=path, headers=headers
    )


def set_cookies(result: HTTPResult) -> dict[str, str]:
    """Map each Set-Cookie name to its full header value."""
    return {
        value.decode().split("=", 1)[0]: value.decode()
        for name, value in result.headers
        if name == b"set-cookie"
    }


def location(result: HTTPResult) -> str:
    """Return the redirect target of a response."""
    return next(value.decode() for name, value in result.headers if name == b"location")


@pytest.fixture
def google_discovery(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Serve a stub Google discovery document, then forget the cached client."""
    google._cached_client.cache_clear()
    client = google.google_client(CONFIGURED)

    async def metadata() -> dict[str, str]:
        """Stand in for Google's discovery document."""
        return {
            "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth"
        }

    monkeypatch.setattr(client, "load_server_metadata", metadata)
    yield
    google._cached_client.cache_clear()


async def login_then_callback(
    query: bytes, outcome: GoogleIdentity | LoginRejected = IDENTITY
) -> HTTPResult:
    """Start sign-in with a query, then answer Google's callback under its state cookie."""
    async with database() as pool, google_app(pool, outcome) as app:
        login = await get(app, "/v1/auth/google/login", query=query)
        assert login.status == 302, login.body

        state = set_cookies(login)["clarifin_oauth_state"].split(";", 1)[0]
        return await get(
            app, "/v1/auth/google/callback", ((b"cookie", state.encode()),)
        )


async def sign_in(app: FastAPI) -> tuple[bytes, bytes]:
    """Run the callback and return the session cookie as a request header."""
    callback = await get(app, "/v1/auth/google/callback")
    assert callback.status == 302, callback.body

    cookie = set_cookies(callback)["clarifin_session"]
    return b"cookie", cookie.split(";", 1)[0].encode()


def test_add_user_normalizes_and_rejects_bad_or_taken_emails() -> None:
    async def scenario() -> None:
        async with database() as pool:
            service = UserService(sessions(pool), create_redis_client(RedisSettings()))

            assert await service.add_user(
                "  Analyst@Example.COM ", AccessRole.USER
            ) == (EMAIL)
            with pytest.raises(UserEmailTakenException):
                await service.add_user(EMAIL, AccessRole.ADMIN)
            with pytest.raises(InvalidEmailException):
                await service.add_user("  ", AccessRole.USER)
            with pytest.raises(UserNotFoundException):
                await service.disable_user("nobody@example.com")
            with pytest.raises(UserNotFoundException):
                await service.set_role("nobody@example.com", AccessRole.ADMIN)

    asyncio.run(scenario())


def test_identity_links_on_first_login_then_matches_on_sub() -> None:
    async def scenario() -> None:
        async with database() as pool:
            service = UserService(sessions(pool), create_redis_client(RedisSettings()))
            await service.add_user(EMAIL, AccessRole.UPLOADER)

            async def refusal(identity: GoogleIdentity) -> str:
                """Return why sign-in refused this identity."""
                with pytest.raises(LoginRejected) as rejected:
                    await service.resolve_identity(identity)
                return rejected.value.reason

            unverified = GoogleIdentity(SUB, EMAIL, email_verified=False)
            assert await refusal(unverified) == "email_unverified"

            user = await service.resolve_identity(IDENTITY)
            assert (user.email, user.google_sub) == (EMAIL, SUB)

            # The email is now bound to SUB; another Google account cannot claim it.
            assert await refusal(GoogleIdentity("other-sub", EMAIL, True)) == (
                "sub_mismatch"
            )
            # The Google account still signs in after its email changes.
            renamed = GoogleIdentity(SUB, "renamed@example.com", True)
            assert (await service.resolve_identity(renamed)).email == EMAIL

            await service.disable_user(EMAIL)
            assert await refusal(IDENTITY) == "disabled"

    asyncio.run(scenario())


def test_first_login_of_a_new_account_signs_it_up_as_user() -> None:
    async def scenario() -> None:
        async with database() as pool:
            service = UserService(sessions(pool), create_redis_client(RedisSettings()))
            newcomer = GoogleIdentity("new-sub", "Newcomer@Example.com", True)

            created = await service.resolve_identity(newcomer)
            again = await service.resolve_identity(newcomer)

            assert (created.email, created.google_sub, created.role) == (
                "newcomer@example.com",
                "new-sub",
                "user",
            )
            assert again.id == created.id
            assert len(await service.list_users()) == 1

            unverified = GoogleIdentity("other-sub", "other@example.com", False)
            with pytest.raises(LoginRejected, match="email_unverified"):
                await service.resolve_identity(unverified)
            assert len(await service.list_users()) == 1

    asyncio.run(scenario())


def test_role_change_ends_sessions_holding_the_old_role() -> None:
    async def scenario() -> None:
        async with database() as pool:
            redis = create_redis_client(RedisSettings())
            users = UserService(sessions(pool), redis)
            service = SessionService(sessions(pool), redis, LIFETIME)
            token = await service.start(
                await users.resolve_identity(IDENTITY), None, None
            )

            assert await users.set_role(EMAIL, AccessRole.UPLOADER) == 1
            with pytest.raises(UnauthenticatedException):
                await service.check(token)

            renewed = await service.start(
                await users.resolve_identity(IDENTITY), None, None
            )
            assert await service.check(renewed) == Principal(EMAIL, AccessRole.UPLOADER)
            await redis.aclose()

    asyncio.run(scenario())


def test_session_lives_in_redis_and_history_in_postgres() -> None:
    async def scenario() -> None:
        async with database() as pool:
            redis = create_redis_client(RedisSettings())
            users = UserService(sessions(pool), redis)
            await users.add_user(EMAIL, AccessRole.UPLOADER)
            user = await users.resolve_identity(IDENTITY)
            service = SessionService(sessions(pool), redis, LIFETIME)

            token = await service.start(user, "203.0.113.7", "pytest")
            digest = hash_secret(token)

            assert await service.check(token) == Principal(EMAIL, AccessRole.UPLOADER)
            ttl = await redis.ttl(session_key(digest))
            assert 0 < ttl <= LIFETIME.total_seconds()

            async with raw_connection(pool) as connection:
                row = await connection.fetchrow(
                    "SELECT token_sha256, host(client_ip) AS ip, user_agent, "
                    "expires_at - created_at AS lifetime FROM user_session"
                )
            assert row is not None
            assert (row["token_sha256"], row["ip"], row["user_agent"]) == (
                digest,
                "203.0.113.7",
                "pytest",
            )
            assert abs(row["lifetime"] - LIFETIME) < timedelta(minutes=1)

            await service.end(token)
            await service.end(token)
            with pytest.raises(UnauthenticatedException):
                await service.check(token)

            async with raw_connection(pool) as connection:
                revoked = await connection.fetchval(
                    "SELECT revoked_at IS NOT NULL FROM user_session"
                )
            assert revoked
            await redis.aclose()

    asyncio.run(scenario())


def test_disable_ends_every_active_session() -> None:
    async def scenario() -> None:
        async with database() as pool:
            redis = create_redis_client(RedisSettings())
            users = UserService(sessions(pool), redis)
            await users.add_user(EMAIL, AccessRole.USER)
            user = await users.resolve_identity(IDENTITY)
            service = SessionService(sessions(pool), redis, LIFETIME)
            tokens = [await service.start(user, None, None) for _ in range(2)]

            assert await users.disable_user(EMAIL) == 2

            for token in tokens:
                assert await redis.exists(session_key(hash_secret(token))) == 0
                with pytest.raises(UnauthenticatedException):
                    await service.check(token)
            async with raw_connection(pool) as connection:
                open_rows = await connection.fetchval(
                    "SELECT count(*) FROM user_session WHERE revoked_at IS NULL"
                )
            assert open_rows == 0
            await redis.aclose()

    asyncio.run(scenario())


def test_session_stored_before_pictures_still_authenticates() -> None:
    async def scenario() -> Principal:
        async with database() as pool:
            redis = create_redis_client(RedisSettings())
            # The value Redis held before sessions carried a picture.
            older = {"user_id": 1, "email": EMAIL, "role": "user"}
            await redis.set(
                session_key(hash_secret("older-token")), json.dumps(older), ex=60
            )

            service = SessionService(sessions(pool), redis, LIFETIME)
            principal = await service.check("older-token")
            await redis.aclose()
            return principal

    assert asyncio.run(scenario()) == Principal(EMAIL, AccessRole.USER, picture=None)


def test_unreachable_redis_makes_sessions_unavailable() -> None:
    async def scenario() -> None:
        async with database() as pool:
            redis = create_redis_client(UNREACHABLE_REDIS)
            service = SessionService(sessions(pool), redis, LIFETIME)
            with pytest.raises(AuthUnavailableException):
                await service.check("any-token")
            await redis.aclose()

    asyncio.run(scenario())


def test_callback_sets_session_cookie_that_me_and_upload_accept(
    caplog: pytest.LogCaptureFixture,
) -> None:
    pictured = GoogleIdentity(
        sub=SUB, email=EMAIL, email_verified=True, picture=PICTURE
    )

    async def scenario() -> tuple[HTTPResult, HTTPResult, HTTPResult, HTTPResult]:
        async with database() as pool, google_app(pool, pictured) as app:
            resources = app.state.resources
            assert isinstance(resources, AppResources)
            await UserService(resources.sessions, resources.redis).add_user(
                EMAIL, AccessRole.UPLOADER
            )

            callback = await get(app, "/v1/auth/google/callback")
            cookie = (
                b"cookie",
                set_cookies(callback)["clarifin_session"].split(";")[0].encode(),
            )
            me = await get(app, "/v1/auth/me", (cookie,))
            by_cookie = await upload(app, b"unread package", headers=(cookie, *CSRF))
            by_key = await upload(app, b"unread package")
            return callback, me, by_cookie, by_key

    with caplog.at_level(logging.INFO, logger="auth.router"):
        callback, me, by_cookie, by_key = asyncio.run(scenario())

    assert callback.status == 302
    assert location(callback) == "/"
    cookie = set_cookies(callback)["clarifin_session"].lower()
    for flag in ("httponly", "samesite=lax", "path=/", "max-age=604800"):
        assert flag in cookie

    assert me.status == 200
    assert json.loads(me.body) == {
        "email": EMAIL,
        "role": "uploader",
        "picture": PICTURE,
    }

    # Past authentication, the cookie and the API key meet the same validation.
    assert by_cookie.status == by_key.status
    assert by_cookie.status not in (401, 403)
    assert [record.msg for record in caplog.records] == ["login_succeeded"]


@pytest.mark.parametrize(
    ("outcome", "reason"),
    [
        (GoogleIdentity(SUB, EMAIL, email_verified=False), "email_unverified"),
        (LoginRejected("google_error"), "google_error"),
    ],
)
def test_refused_callback_redirects_without_cookie_and_logs_reason(
    outcome: GoogleIdentity | LoginRejected,
    reason: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> HTTPResult:
        async with database() as pool, google_app(pool, outcome) as app:
            return await get(app, "/v1/auth/google/callback")

    with caplog.at_level(logging.INFO, logger="auth.router"):
        result = asyncio.run(scenario())

    assert result.status == 302
    assert location(result) == "/?login=failed"
    assert "clarifin_session" not in set_cookies(result)
    assert [record.__dict__["reason"] for record in caplog.records] == [reason]


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        pytest.param((), 403, id="no-csrf-header"),
        pytest.param(((b"x-clarifin-csrf", b"1"),), 403, id="no-origin-signal"),
        pytest.param(
            ((b"x-clarifin-csrf", b"1"), (b"sec-fetch-site", b"cross-site")),
            403,
            id="cross-site",
        ),
        pytest.param(
            ((b"x-clarifin-csrf", b"1"), (b"origin", b"http://localhost:8080")),
            204,
            id="origin-fallback",
        ),
        pytest.param(CSRF, 204, id="same-origin"),
    ],
)
def test_cookie_writes_need_the_csrf_guard(
    headers: tuple[tuple[bytes, bytes], ...], status: int
) -> None:
    async def scenario() -> HTTPResult:
        async with database() as pool, google_app(pool) as app:
            resources = app.state.resources
            assert isinstance(resources, AppResources)
            await UserService(resources.sessions, resources.redis).add_user(
                EMAIL, AccessRole.USER
            )
            cookie = await sign_in(app)
            return await post(app, "/v1/auth/logout", (cookie, *headers))

    result = asyncio.run(scenario())

    assert result.status == status
    if status == 403:
        assert json.loads(result.body)["error"]["code"] == "CSRF_REJECTED"


@pytest.mark.parametrize("path", ["/v1/report", "/v1/filings", "/v1/auth/logout"])
def test_openapi_lets_swagger_send_the_csrf_header(path: str) -> None:
    app = FastAPI()
    app.include_router(api_router)

    schema = app.openapi()

    schemes = schema["components"]["securitySchemes"]
    assert schemes["CSRFHeader"]["name"] == "X-Clarifin-CSRF"
    assert schemes["APIKeyHeader"]["name"] == "X-API-Key"
    assert {"CSRFHeader": []} in schema["paths"][path]["post"]["security"]


def test_csrf_origin_fallback_refuses_when_no_origin_is_configured() -> None:
    unset = CONFIGURED.model_copy(update={"google_redirect_uri": None})

    async def scenario() -> HTTPResult:
        async with database() as pool, google_app(pool, auth=unset) as app:
            cookie = await sign_in(app)
            # Neither Fetch Metadata nor Origin: a missing origin must not match.
            return await post(
                app, "/v1/auth/logout", (cookie, (b"x-clarifin-csrf", b"1"))
            )

    result = asyncio.run(scenario())

    assert result.status == 403
    assert json.loads(result.body)["error"]["code"] == "CSRF_REJECTED"


def test_logout_clears_cookie_and_ends_session() -> None:
    async def scenario() -> tuple[HTTPResult, HTTPResult]:
        async with database() as pool, google_app(pool) as app:
            resources = app.state.resources
            assert isinstance(resources, AppResources)
            await UserService(resources.sessions, resources.redis).add_user(
                EMAIL, AccessRole.USER
            )
            cookie = await sign_in(app)
            logout = await post(app, "/v1/auth/logout", (cookie, *CSRF))
            return logout, await get(app, "/v1/auth/me", (cookie,))

    logout, me = asyncio.run(scenario())

    assert logout.status == 204
    assert 'clarifin_session=""' in set_cookies(logout)["clarifin_session"]
    assert me.status == 401


def test_session_cookie_rules_on_upload() -> None:
    async def scenario() -> tuple[HTTPResult, HTTPResult, HTTPResult]:
        async with database() as pool:
            async with google_app(pool) as app:
                # Not registered beforehand: the first login signs up as `user`.
                cookie = await sign_in(app)
                both = await upload(
                    app,
                    b"unread package",
                    headers=((b"x-api-key", TEST_API_KEY.encode()), cookie, *CSRF),
                )
                user_role = await upload(
                    app, b"unread package", headers=(cookie, *CSRF)
                )

            async with google_app(pool, redis=UNREACHABLE_REDIS) as down:
                redis_down = await upload(
                    down, b"unread package", headers=(cookie, *CSRF)
                )
            return both, user_role, redis_down

    both, user_role, redis_down = asyncio.run(scenario())

    assert both.status == 401
    assert user_role.status == 403
    assert json.loads(user_role.body)["error"]["code"] == "FORBIDDEN"
    assert redis_down.status == 503


@pytest.mark.usefixtures("google_discovery")
def test_login_redirects_to_google_with_pkce_and_state_cookie() -> None:
    no_redirect_uri = CONFIGURED.model_copy(update={"google_redirect_uri": None})

    async def scenario() -> tuple[HTTPResult, list[int]]:
        async with database() as pool, google_app(pool) as app:
            configured = await get(app, "/v1/auth/google/login")

        missing = []
        for auth in (AuthSettings(), no_redirect_uri):
            async with database() as pool:
                unconfigured = application(pool, auth=auth)
                missing.append(
                    (await get(unconfigured, "/v1/auth/google/login")).status
                )
        return configured, missing

    configured, missing = asyncio.run(scenario())

    assert configured.status == 302
    target = urlsplit(location(configured))
    query = parse_qs(target.query)
    assert target.netloc == "accounts.google.com"
    assert query["client_id"] == ["test-client-id"]
    assert query["scope"] == ["openid email profile"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == [CONFIGURED.google_redirect_uri]
    for parameter in ("state", "nonce", "code_challenge"):
        assert query[parameter]
    assert "access_type" not in query

    state_cookie = set_cookies(configured)["clarifin_oauth_state"].lower()
    assert "httponly" in state_cookie
    assert "samesite=lax" in state_cookie

    # Client ID, secret and redirect URI are all required; missing any one is 503.
    assert missing == [503, 503]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        pytest.param(b"next=%2Fupload", "/upload", id="path"),
        pytest.param(b"next=%2Fupload%3Ftab%3D1", "/upload?tab=1", id="path-query"),
        pytest.param(b"", "/", id="missing"),
        pytest.param(b"next=%2F%2Fevil.example", "/", id="protocol-relative"),
        pytest.param(b"next=%2F%5Cevil.example", "/", id="backslash"),
        pytest.param(b"next=%2F%09%2Fevil.example", "/", id="control-character"),
        pytest.param(b"next=https%3A%2F%2Fevil.example", "/", id="absolute-url"),
        pytest.param(b"next=%2F" + b"a" * 600, "/", id="too-long"),
    ],
)
@pytest.mark.usefixtures("google_discovery")
def test_login_returns_to_a_safe_next_path_only(query: bytes, expected: str) -> None:
    result = asyncio.run(login_then_callback(query))

    assert result.status == 302
    assert location(result) == expected


@pytest.mark.usefixtures("google_discovery")
def test_refused_login_ignores_next() -> None:
    result = asyncio.run(
        login_then_callback(b"next=%2Fupload", LoginRejected("google_error"))
    )

    assert result.status == 302
    assert location(result) == "/?login=failed"


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ({"picture": PICTURE}, PICTURE),
        ({}, None),
        ({"picture": "http://example.com/photo.jpg"}, None),
        ({"picture": "javascript:alert(1)"}, None),
    ],
    ids=["https", "missing", "plain-http", "script"],
)
def test_callback_keeps_only_an_https_picture(
    monkeypatch: pytest.MonkeyPatch, claims: dict[str, str], expected: str | None
) -> None:
    google._cached_client.cache_clear()
    client = google.google_client(CONFIGURED)

    async def token(_: Request) -> dict[str, dict[str, object]]:
        """Stand in for Google's token endpoint and its verified ID token claims."""
        return {
            "userinfo": {"sub": SUB, "email": EMAIL, "email_verified": True, **claims}
        }

    monkeypatch.setattr(client, "authorize_access_token", token)
    identity = asyncio.run(
        google.verify_callback(Request({"type": "http"}), CONFIGURED)
    )
    google._cached_client.cache_clear()

    assert identity.picture == expected


def test_app_origin_comes_from_the_redirect_uri() -> None:
    assert AuthSettings().app_origin is None
    assert (
        AuthSettings(google_redirect_uri="http://localhost:8080/api/cb").app_origin
        == "http://localhost:8080"
    )
    assert (
        AuthSettings(google_redirect_uri="https://clarifin.example/api/cb").app_origin
        == "https://clarifin.example"
    )


def test_cli_adds_lists_and_disables_users() -> None:
    async def scenario() -> list[str]:
        async with database() as pool:
            redis = create_redis_client(RedisSettings())

            async def command(*argv: str) -> str:
                """Run one CLI command against the isolated database."""
                return await cli.execute(
                    cli.build_parser().parse_args(argv), sessions(pool), redis
                )

            outputs = [
                await command("user", "list"),
                await command("user", "add", "Analyst@Example.com", "--role", "user"),
                await command("user", "list"),
                await command("user", "role", EMAIL, "--role", "admin"),
                await command("user", "disable", EMAIL),
                await command("user", "list"),
            ]
            await redis.aclose()
            return outputs

    empty, added, listed, promoted, disabled, after = asyncio.run(scenario())

    assert empty == "No users."
    assert added.startswith(f"Added {EMAIL} (user).")
    assert listed.startswith(f"{EMAIL}\tuser\t")
    assert listed.endswith("never signed in")
    assert promoted.startswith(f"{EMAIL} is now admin; ended 0 active session(s).")
    assert disabled == f"Disabled {EMAIL}; ended 0 active session(s)."
    assert after.startswith(f"{EMAIL}\tadmin\t")
    assert "\tdisabled " in after
