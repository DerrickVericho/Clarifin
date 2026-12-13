"""FastAPI dependencies that turn request credentials into an authorized Principal."""

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import (
    APIKeyCookie,
    APIKeyHeader,
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from auth.errors import (
    AuthUnavailableException,
    CsrfRejectedException,
    ForbiddenException,
    UnauthenticatedException,
)
from auth.records import AccessRole, Principal
from auth.services import ApiKeyService, SessionService
from shared.resources import AppResources, get_resources

_logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "clarifin_session"
CSRF_HEADER = "X-Clarifin-CSRF"
SAFE_METHODS = frozenset({"GET", "HEAD"})

# auto_error=False lets this module, not FastAPI, decide and word every rejection.
API_KEY_HEADER = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Machine credential issued with `python -m auth.cli create`.",
)
SESSION_COOKIE = APIKeyCookie(
    name=SESSION_COOKIE_NAME,
    auto_error=False,
    description="Browser session set by Google sign-in. Writes also need "
    "`X-Clarifin-CSRF: 1` from the app's own origin.",
)
# Named explicitly: the default name is the class, which X-API-Key already uses.
CSRF_TOKEN = APIKeyHeader(
    name=CSRF_HEADER,
    scheme_name="CSRFHeader",
    auto_error=False,
    description="Enter `1`. Needed for writes made with the session cookie.",
)
BEARER = HTTPBearer(
    auto_error=False,
    description="Not accepted; any bearer token is rejected.",
)


def require_resources(
    resources: Annotated[AppResources | None, Depends(get_resources)],
) -> AppResources:
    """Return the running app's resources, or 503 outside the lifespan."""
    if resources is None:
        raise AuthUnavailableException()

    return resources


def session_service(resources: AppResources) -> SessionService:
    """Build the session service with the configured session lifetime."""
    return SessionService(
        resources.sessions,
        resources.redis,
        timedelta(hours=resources.auth.session_ttl_hours),
    )


def require_session_token(
    request: Request,
    token: Annotated[str | None, Security(SESSION_COOKIE)],
    csrf: Annotated[str | None, Security(CSRF_TOKEN)],
    resources: Annotated[AppResources, Depends(require_resources)],
) -> str:
    """Return the session cookie, refusing a cookie-borne write from another site."""
    if token is None:
        raise UnauthenticatedException()

    if request.method not in SAFE_METHODS and not _passes_csrf_guard(
        request, csrf, resources.auth.app_origin
    ):
        raise CsrfRejectedException()

    return token


async def get_session_principal(
    token: Annotated[str, Depends(require_session_token)],
    resources: Annotated[AppResources, Depends(require_resources)],
) -> Principal:
    """Resolve the caller from the session cookie alone."""
    return await session_service(resources).check(token)


async def get_current_principal(
    request: Request,
    api_key: Annotated[str | None, Security(API_KEY_HEADER)],
    session_token: Annotated[str | None, Security(SESSION_COOKIE)],
    csrf: Annotated[str | None, Security(CSRF_TOKEN)],
    bearer: Annotated[HTTPAuthorizationCredentials | None, Security(BEARER)],
    resources: Annotated[AppResources | None, Depends(get_resources)],
) -> Principal:
    """Resolve the caller from exactly one credential: an API key or a session cookie."""
    # Two credentials are ambiguous, and no bearer token is ever valid.
    if bearer is not None or (api_key is None) == (session_token is None):
        raise UnauthenticatedException()
    running = require_resources(resources)

    if api_key is not None:
        principal = await ApiKeyService(running.sessions).authenticate(api_key)
    else:
        token = require_session_token(request, session_token, csrf, running)
        principal = await get_session_principal(token, running)

    _logger.info(
        "request_authenticated",
        extra={"principal": principal.name, "role": principal.role.value},
    )
    return principal


def require_role(
    *allowed: AccessRole, session_only: bool = False
) -> Callable[[Principal], Awaitable[Principal]]:
    """Build a dependency that admits only callers holding one of the given roles."""
    # A session-only route ignores API keys, so only a signed-in person reaches it.
    resolve = get_session_principal if session_only else get_current_principal

    async def check_role(
        principal: Annotated[Principal, Depends(resolve)],
    ) -> Principal:
        """Pass the caller through when its role is allowed, else refuse it."""
        if principal.role not in allowed:
            raise ForbiddenException()

        return principal

    return check_role


def _passes_csrf_guard(
    request: Request, csrf: str | None, app_origin: str | None
) -> bool:
    """Tell whether a write came from the app's own pages: same origin plus our header."""
    if csrf != "1":
        return False

    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site == "same-origin"

    # Browsers without Fetch Metadata still send Origin on a cross-site POST. With no
    # configured origin, nothing matches: a missing Origin must never equal a missing one.
    origin = request.headers.get("origin")
    return app_origin is not None and origin == app_origin
