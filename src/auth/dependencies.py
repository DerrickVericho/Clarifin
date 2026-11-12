"""FastAPI dependencies that turn request credentials into an authorized Principal."""

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from auth.errors import (
    AuthUnavailableException,
    ForbiddenException,
    UnauthenticatedException,
)
from auth.records import AccessRole, Principal
from auth.services import ApiKeyService
from shared.resources import AppResources, get_resources

_logger = logging.getLogger(__name__)

# auto_error=False lets this module, not FastAPI, decide and word every rejection.
API_KEY_HEADER = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Machine credential issued with `python -m auth.cli create`.",
)
BEARER = HTTPBearer(
    auto_error=False,
    description="Reserved for user sessions; every bearer token is rejected for now.",
)


async def get_current_principal(
    api_key: Annotated[str | None, Security(API_KEY_HEADER)],
    bearer: Annotated[HTTPAuthorizationCredentials | None, Security(BEARER)],
    resources: Annotated[AppResources | None, Depends(get_resources)],
) -> Principal:
    """Resolve the caller from exactly one credential, accepting only API keys for now."""
    # Two credentials are ambiguous, and no bearer token is valid yet.
    if api_key is None or bearer is not None:
        raise UnauthenticatedException()
    if resources is None:
        raise AuthUnavailableException()

    principal = await ApiKeyService(resources.sessions).authenticate(api_key)

    _logger.info(
        "request_authenticated",
        extra={"principal": principal.name, "role": principal.role.value},
    )
    return principal


def require_role(
    *allowed: AccessRole,
) -> Callable[[Principal], Awaitable[Principal]]:
    """Build a dependency that admits only callers holding one of the given roles."""

    async def check_role(
        principal: Annotated[Principal, Depends(get_current_principal)],
    ) -> Principal:
        """Pass the caller through when its role is allowed, else refuse it."""
        if principal.role not in allowed:
            raise ForbiddenException()

        return principal

    return check_role
