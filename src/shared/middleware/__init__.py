"""Request middleware and the one place the app's middleware stack is assembled."""

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from shared.config.settings import Settings
from shared.middleware.logging_middleware import RequestLogMiddleware
from shared.middleware.upload_body_limit import (
    MULTIPART_OVERHEAD_BYTES,
    UploadBodyLimitMiddleware,
)

UPLOAD_PATH = "/v1/filings"
OAUTH_STATE_COOKIE = "clarifin_oauth_state"
OAUTH_STATE_MAX_AGE_SECONDS = 600


def configure_middleware(app: FastAPI, config: Settings) -> None:
    """Add the middleware stack; the last one added runs first on each request."""
    # Innermost: rejects an oversized upload before multipart parsing allocates storage.
    app.add_middleware(
        UploadBodyLimitMiddleware,
        path=UPLOAD_PATH,
        max_bytes=config.upload.upload_max_bytes + MULTIPART_OVERHEAD_BYTES,
    )

    # Carries only Authlib's state, nonce and PKCE verifier from login to callback. Lax,
    # because Google's redirect back is a cross-site navigation.
    app.add_middleware(
        SessionMiddleware,
        secret_key=config.auth.oauth_state_secret.get_secret_value(),
        session_cookie=OAUTH_STATE_COOKIE,
        max_age=OAUTH_STATE_MAX_AGE_SECONDS,
        same_site="lax",
        https_only=config.auth.session_cookie_secure,
    )

    # Outermost, so every response, rejections by the layers above included, is logged.
    app.add_middleware(RequestLogMiddleware)
