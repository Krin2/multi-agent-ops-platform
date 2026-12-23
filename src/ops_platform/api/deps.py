"""Dependencias de FastAPI: identidad del solicitante y control por rol."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer

from ops_platform.auth import Principal, Role, UserStore, decode_token
from ops_platform.errors import AuthenticationError
from ops_platform.infra import JobStore

oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)


def get_store(request: Request) -> JobStore:
    return request.app.state.store


def get_users(request: Request) -> UserStore:
    return request.app.state.users


async def get_principal(
    request: Request, token: Annotated[str | None, Depends(oauth2)]
) -> Principal:
    if not token:
        raise HTTPException(401, "Falta el token.", headers={"WWW-Authenticate": "Bearer"})
    try:
        return decode_token(token, request.app.state.settings)
    except AuthenticationError as error:
        raise HTTPException(401, str(error), headers={"WWW-Authenticate": "Bearer"}) from error


def require_role(*roles: Role):
    async def check(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if principal.role not in roles:
            raise HTTPException(403, "No tienes permiso para esta acción.")
        return principal

    return check


CurrentUser = Annotated[Principal, Depends(get_principal)]
AdminOnly = Annotated[Principal, Depends(require_role(Role.ADMIN))]
