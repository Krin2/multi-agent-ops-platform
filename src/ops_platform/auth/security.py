"""Contraseñas (Argon2) y tokens JWT firmados (HS256) con vencimiento."""

from __future__ import annotations

import time

import jwt
from pwdlib import PasswordHash

from ops_platform.auth.models import Principal, Role, User
from ops_platform.errors import AuthenticationError
from ops_platform.settings import Settings

_hasher = PasswordHash.recommended()
# Para gastar el mismo tiempo cuando el correo no existe y no revelar qué cuentas hay.
_DUMMY_HASH = _hasher.hash("no-such-user")
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    return _hasher.verify(password, password_hash or _DUMMY_HASH) and password_hash is not None


def create_token(user: User, settings: Settings) -> tuple[str, int]:
    """Token y segundos de vigencia. El `sub` es el id, nunca el correo."""
    settings.require("jwt_secret")
    expires_in = settings.jwt_expire_minutes * 60
    now = int(time.time())
    payload = {"sub": user.id, "role": user.role.value, "iat": now, "exp": now + expires_in}
    token = jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)
    return token, expires_in


def decode_token(token: str, settings: Settings) -> Principal:
    settings.require("jwt_secret")
    try:
        data = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "role"]},
        )
        return Principal(id=data["sub"], role=Role(data["role"]))
    except (jwt.PyJWTError, ValueError) as error:
        raise AuthenticationError("Token inválido o vencido.") from error
