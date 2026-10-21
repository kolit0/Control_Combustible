"""DTOs de Autenticación Zero-Trust (RS256 en Cookies HttpOnly)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import OperatorType


class LoginRequestDTO(BaseModel):
    """Credenciales de acceso para operadores y supervisores de patio."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: str = Field(
        ...,
        min_length=3,
        max_length=64,
        description="Nombre de usuario asignado al operador.",
        examples=["operador_patio"],
    )
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Contraseña de acceso.",
        examples=["GasoilPatio#2026!"],
    )


class OperatorProfileDTO(BaseModel):
    """Perfil público del operador autenticado (sin exponer tokens en el body JSON)."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID = Field(..., description="Identificador UUIDv7 de la cuenta.")
    username: str = Field(..., description="Nombre de usuario.")
    full_name: str = Field(..., description="Nombre completo del operador.")
    role: OperatorType = Field(..., description="Rol operativo asignado.")
    session_expires_at: datetime = Field(..., description="Expiración UTC del Access Token actual.")
    trace_id: str = Field(..., description="Trace ID de la operación de autenticación.")
