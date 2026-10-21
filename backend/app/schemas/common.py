"""Esquemas comunes para respuestas estandarizadas y trazabilidad OpenAPI 3.1."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponseDTO(BaseModel):
    """Estructura uniforme de errores HTTP con Trace ID para correlación en ELK/Loki."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., description="Código semántico del error de dominio o infraestructura.")
    message: str = Field(..., description="Descripción legible del motivo del rechazo.")
    trace_id: str = Field(..., description="Correlation ID único del request.")
    details: Any | None = Field(default=None, description="Detalle adicional de validación.")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Marca de tiempo UTC del evento.",
    )
