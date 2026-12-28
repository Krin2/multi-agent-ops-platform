"""Usuarios en Redis y cuentas demo.

`user:{email}` es un hash con id, correo, rol y hash de contraseña. El correo (en minúsculas) es la
clave de búsqueda; el `id` es el que circula en tokens, dueños de jobs y trazas.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from redis.asyncio import Redis

from ops_platform.auth.models import DemoAccount, Role, User
from ops_platform.auth.security import hash_password, verify_password
from ops_platform.errors import AuthenticationError
from ops_platform.settings import Settings

logger = logging.getLogger(__name__)


class UserStore:
    def __init__(self, redis: Redis):
        self.redis = redis

    @staticmethod
    def key(email: str) -> str:
        return f"user:{email.strip().lower()}"

    async def get(self, email: str) -> User | None:
        raw = await self.redis.hgetall(self.key(email))
        return User.model_validate(raw) if raw else None

    async def create(self, email: str, password: str, role: Role) -> User:
        """Crea el usuario; si ya existe, actualiza rol y contraseña conservando su id."""
        email = email.strip().lower()
        existing = await self.get(email)
        user = User(
            id=existing.id if existing else uuid.uuid4().hex,
            email=email,
            role=role,
            password_hash=await asyncio.to_thread(hash_password, password),
        )
        await self.redis.hset(self.key(email), mapping={**user.model_dump(), "role": role.value})
        return user

    async def authenticate(self, email: str, password: str) -> User:
        user = await self.get(email)
        stored = user.password_hash if user else None
        # Argon2 es intencionadamente lento y usa CPU: va a un hilo para no frenar el event loop.
        valid = await asyncio.to_thread(verify_password, password, stored)
        if not valid or user is None:
            raise AuthenticationError("Correo o contraseña incorrectos.")
        return user


def demo_accounts(settings: Settings) -> list[DemoAccount]:
    """Cuentas demo configuradas (ambas variables de cada una); vacío si no hay ninguna."""
    pairs = [
        (Role.ADMIN, settings.demo_admin_email, settings.demo_admin_password),
        (Role.USER, settings.demo_user_email, settings.demo_user_password),
    ]
    return [
        DemoAccount(role=role, email=email, password=password.get_secret_value())
        for role, email, password in pairs
        if email and password
    ]


async def seed_demo_users(store: UserStore, settings: Settings) -> int:
    """Crea las cuentas demo al arrancar. Es idempotente."""
    accounts = demo_accounts(settings)
    for account in accounts:
        await store.create(account.email, account.password, account.role)
    if accounts:
        logger.info("Cuentas demo listas", extra={"count": len(accounts)})
    return len(accounts)
