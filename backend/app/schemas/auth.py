"""DTOs de Autenticación Zero-Trust (RS256 en Cookies HttpOnly)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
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


class OperatorCreateRequestDTO(BaseModel):
    """DTO para registrar una nueva cuenta de Operador o Chofer desde el panel Admin."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: str = Field(
        ...,
        min_length=3,
        max_length=64,
        description="Identificador único para web y CLI.",
        examples=["chofer_ramirez"],
    )
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Contraseña de acceso inicial.",
        examples=["ChoferPass#2026"],
    )
    full_name: str = Field(
        ...,
        min_length=3,
        max_length=100,
        description="Nombre completo del trabajador o transportista.",
        examples=["Pedro Ramírez"],
    )
    role: OperatorType = Field(
        default=OperatorType.OPERADOR_INTERNO,
        description="Rol del usuario: 'OPERADOR_INTERNO', 'CHOFER' o 'ADMINISTRADOR'.",
    )


class OperatorUpdateRequestDTO(BaseModel):
    """DTO para actualizar datos, rol o contraseña de un usuario desde el panel Admin."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: Optional[str] = Field(
        default=None,
        min_length=3,
        max_length=100,
        description="Nombre completo actualizado del usuario.",
    )
    role: Optional[OperatorType] = Field(
        default=None,
        description="Nuevo rol asignado al usuario.",
    )
    password: Optional[str] = Field(
        default=None,
        min_length=8,
        max_length=128,
        description="Nueva contraseña si se desea restablecer.",
    )


class OperatorAccountListItemDTO(BaseModel):
    """Información administrativa de cuenta de operador para el portal corporativo."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID = Field(..., description="UUIDv7 de la cuenta.")
    username: str = Field(..., description="Nombre de usuario.")
    full_name: str = Field(..., description="Nombre completo.")
    role: OperatorType = Field(..., description="Rol asignado.")
    is_active: bool = Field(..., description="Estado de acceso a la plataforma y CLI.")
    created_at: datetime = Field(..., description="Fecha de creación UTC.")
