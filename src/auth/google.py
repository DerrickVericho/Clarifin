"""Google's half of sign-in through Authlib; the rest of the app sees only GoogleIdentity."""

from collections.abc import Awaitable, Callable
from functools import lru_cache

import httpx2
from authlib.integrations.starlette_client import (
    OAuth,
    OAuthError,
    StarletteOAuth2App,
)
from joserfc.errors import JoseError
from starlette.requests import Request
from starlette.responses import Response

from auth.errors import AuthUnavailableException, LoginRejectedException
from auth.records import GoogleIdentity
from shared.config.settings import AuthSettings

GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"

# Identity only: no Google API access, so no offline access and no refresh token.
GOOGLE_SCOPE = "openid email profile"

GoogleVerifier = Callable[[Request], Awaitable[GoogleIdentity]]


async def login_redirect(request: Request, settings: AuthSettings) -> Response:
    """Redirect to Google's consent screen with fresh state, nonce and PKCE (S256)."""
    client = google_client(settings)
    redirect: Response = await client.authorize_redirect(
        request, settings.google_redirect_uri
    )
    return redirect


async def verify_callback(request: Request, settings: AuthSettings) -> GoogleIdentity:
    """Exchange the callback's code and return the ID token's verified claims."""
    try:
        token = await google_client(settings).authorize_access_token(request)
    except (OAuthError, JoseError, httpx2.HTTPError) as exc:
        # A denied consent, a stale state cookie or a bad token all end the same way.
        raise LoginRejectedException("google_error") from exc

    claims = token.get("userinfo")
    # The email names the account that sign-up creates, so it must be there.
    if not claims or not claims.get("email"):
        raise LoginRejectedException("google_error")

    # The browser loads this URL as an image, so only an HTTPS one is kept.
    picture = claims.get("picture")
    if not (isinstance(picture, str) and picture.startswith("https://")):
        picture = None

    return GoogleIdentity(
        sub=str(claims["sub"]),
        email=str(claims["email"]),
        email_verified=claims.get("email_verified") is True,
        picture=picture,
    )


def google_client(settings: AuthSettings) -> StarletteOAuth2App:
    """Return the Google client, or 503 unless client ID, secret and redirect URI are set."""
    if (
        not settings.google_client_id
        or settings.google_client_secret is None
        or not settings.google_redirect_uri
    ):
        raise AuthUnavailableException("Google sign-in is not configured")

    return _cached_client(
        settings.google_client_id, settings.google_client_secret.get_secret_value()
    )


@lru_cache(maxsize=1)
def _cached_client(client_id: str, client_secret: str) -> StarletteOAuth2App:
    """Register Google once, so its discovery document and keys are fetched once."""
    return OAuth().register(
        name="google",
        client_id=client_id,
        client_secret=client_secret,
        server_metadata_url=GOOGLE_METADATA_URL,
        client_kwargs={"scope": GOOGLE_SCOPE, "code_challenge_method": "S256"},
    )
