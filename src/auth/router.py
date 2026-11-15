"""Google sign-in, sign-out and the signed-in caller, under `/v1/auth`."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse

from auth.dependencies import (
    SESSION_COOKIE_NAME,
    get_session_principal,
    require_resources,
    require_session_token,
    session_service,
)
from auth.errors import LoginRejected
from auth.google import GoogleVerifier, login_redirect, verify_callback
from auth.records import GoogleIdentity, Principal
from auth.schemas import SignedInUser
from auth.services import UserService
from shared.resources import AppResources

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# Absolute paths on the shared origin, outside the API's /api prefix.
HOME_URL = "/"
LOGIN_FAILED_URL = "/?login=failed"

Resources = Annotated[AppResources, Depends(require_resources)]


def google_verifier(resources: Resources) -> GoogleVerifier:
    """Provide the Google callback check; tests replace this to fake Google."""

    async def verify(request: Request) -> GoogleIdentity:
        """Verify the callback against Google with the configured client."""
        return await verify_callback(request, resources.auth)

    return verify


@router.get("/google/login", response_class=RedirectResponse, status_code=302)
async def google_login(request: Request, resources: Resources) -> Response:
    """Send the browser to Google to sign in."""
    return await login_redirect(request, resources.auth)


@router.get("/google/callback", response_class=RedirectResponse, status_code=302)
async def google_callback(
    request: Request,
    resources: Resources,
    verify: Annotated[GoogleVerifier, Depends(google_verifier)],
) -> Response:
    """Sign the Google account in (signing it up if new), set the cookie and go home."""
    try:
        identity = await verify(request)
        user = await UserService(resources.sessions, resources.redis).resolve_identity(
            identity
        )
    except LoginRejected as rejection:
        # The browser never learns which check failed.
        _logger.warning("login_rejected", extra={"reason": rejection.reason})
        return RedirectResponse(LOGIN_FAILED_URL, status_code=302)

    sessions = session_service(resources)
    token = await sessions.start(
        user,
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )
    _logger.info("login_succeeded", extra={"principal": user.email, "role": user.role})

    response = RedirectResponse(HOME_URL, status_code=302)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        max_age=int(sessions.lifetime.total_seconds()),
        path="/",
        secure=resources.auth.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.post("/logout", status_code=204)
async def logout(
    token: Annotated[str, Depends(require_session_token)], resources: Resources
) -> Response:
    """End the cookie's session, if still active, and clear the cookie."""
    await session_service(resources).end(token)
    _logger.info("logout")

    response = Response(status_code=204)
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        secure=resources.auth.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/me")
async def me(
    principal: Annotated[Principal, Depends(get_session_principal)],
) -> SignedInUser:
    """Return who the session cookie belongs to."""
    return SignedInUser(email=principal.name, role=principal.role)
