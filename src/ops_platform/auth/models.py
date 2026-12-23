"""Modelos de autenticación."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Role(StrEnum):
    ADMIN = "admin"
    USER = "user"


class User(BaseModel):
    id: str
    email: str
    role: Role
    password_hash: str


class Principal(BaseModel):
    """Quien hace la solicitud, según el token. No lleva el correo: no viaja a logs ni trazas."""

    id: str
    role: Role

    @property
    def is_admin(self) -> bool:
        return self.role is Role.ADMIN


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - tipo de esquema, no un secreto
    role: Role
    expires_in: int


class DemoAccount(BaseModel):
    role: Role
    email: str
    password: str
