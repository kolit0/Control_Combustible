"""DTOs de Mutación, Serialización, Paginación por Cursor y Balance Volumétrico.

Implementa las reglas de negocio estrictas de las Fases 1 y 2 mediante Pydantic v2:
- `vehicle_plate` es obligatorio si `operator_type == 'CHOFER'`.
- `purpose` es obligatorio si `transaction_type == 'DESCARGA'`.
- `volume_liters` debe ser un `Decimal(10,2)` estrictamente mayor a 0.
- `tank_final_level` debe ser un `Decimal(10,2)` mayor o igual a 0.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.domain.enums import OperatorType, TransactionType

PLATE_REGEX = re.compile(r"^[A-Z0-9\- ]{3,20}$")


class FuelTransactionCreateDTO(BaseModel):
    """DTO de entrada para el registro de una transacción de carga o descarga de Gasoil."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        use_enum_values=False,
    )

    transaction_type: TransactionType = Field(
        ...,
        description="Tipo de movimiento volumétrico: 'CARGA' o 'DESCARGA'.",
        examples=[TransactionType.DESCARGA],
    )
    operator_type: OperatorType = Field(
        ...,
        description="Tipo de operador: 'OPERADOR_INTERNO' o 'CHOFER'.",
        examples=[OperatorType.CHOFER],
    )
    operator_name: str = Field(
        ...,
        min_length=2,
        max_length=100,
        description="Nombre completo del operador o chofer responsable.",
        examples=["Roberto Gómez"],
    )
    vehicle_plate: Optional[str] = Field(
        default=None,
        max_length=20,
        description="Placa de la unidad vehicular (Obligatorio cuando operator_type == 'CHOFER').",
        examples=["A89-BC1G"],
    )
    volume_liters: Decimal = Field(
        ...,
        gt=Decimal("0.00"),
        max_digits=10,
        decimal_places=2,
        description="Volumen de Gasoil en litros (estrictamente > 0).",
        examples=[Decimal("450.50")],
    )
    purpose: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Motivo de uso o destino del combustible (Obligatorio cuando transaction_type == 'DESCARGA').",
        examples=["Ruta Logística Centro - Camión Cisterna #14"],
    )
    tank_final_level: Optional[Decimal] = Field(
        default=None,
        ge=Decimal("0.00"),
        max_digits=10,
        decimal_places=2,
        description="Lectura física final del tanque (calculada automáticamente si no se provee).",
        examples=[Decimal("18240.00")],
    )
    idempotency_key: UUID = Field(
        ...,
        description="UUID de idempotencia generado por el cliente PWA.",
    )
    client_timestamp: Optional[datetime] = Field(
        default=None,
        description="Marca de tiempo UTC capturada en el cliente (soporte Offline-First).",
    )

    @field_validator("vehicle_plate", mode="before")
    @classmethod
    def normalize_vehicle_plate(cls, value: Optional[str]) -> Optional[str]:
        """Normaliza la placa vehicular a mayúsculas o None si es cadena vacía."""
        if value is None:
            return None
        cleaned = str(value).strip().upper()
        if not cleaned:
            return None
        if not PLATE_REGEX.match(cleaned):
            raise ValueError(
                "Formato de placa inválido. Use caracteres alfanuméricos y guiones (3 a 20 caracteres)."
            )
        return cleaned

    @field_validator("purpose", mode="before")
    @classmethod
    def normalize_purpose(cls, value: Optional[str]) -> Optional[str]:
        """Normaliza cadenas vacías a None."""
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned if cleaned else None

    @model_validator(mode="after")
    def validate_domain_invariants(self) -> "FuelTransactionCreateDTO":
        """Verifica las invariantes cruzadas de dominio (DDD).

        1. Si `operator_type == CHOFER`, `vehicle_plate` no puede ser nulo.
        2. Si `operator_type == OPERADOR_INTERNO`, se limpia `vehicle_plate` a None.
        3. Si `transaction_type == DESCARGA`, `purpose` es estrictamente obligatorio.
        """
        if self.operator_type == OperatorType.CHOFER:
            if not self.vehicle_plate:
                raise ValueError(
                    "El campo 'vehicle_plate' (Placa del camión) es obligatorio cuando el operador es 'CHOFER'."
                )
        else:
            self.vehicle_plate = None

        if self.transaction_type == TransactionType.DESCARGA:
            if not self.purpose or len(self.purpose.strip()) < 3:
                raise ValueError(
                    "El campo 'purpose' (Motivo de uso) es obligatorio y debe tener al menos 3 caracteres cuando la acción es 'DESCARGA'."
                )

        if self.client_timestamp is not None:
            if self.client_timestamp.tzinfo is None:
                self.client_timestamp = self.client_timestamp.replace(tzinfo=timezone.utc)
            else:
                self.client_timestamp = self.client_timestamp.astimezone(timezone.utc)

        return self


class FuelTransactionResponseDTO(BaseModel):
    """DTO de salida que representa una transacción inmutable registrada."""

    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        json_encoders={Decimal: lambda v: float(round(v, 2))},
    )

    id: UUID = Field(..., description="UUIDv7 secuencial de la transacción.")
    timestamp: datetime = Field(..., description="Fecha y hora UTC del registro.")
    transaction_type: TransactionType = Field(..., description="CARGA o DESCARGA.")
    operator_type: OperatorType = Field(..., description="OPERADOR_INTERNO o CHOFER.")
    operator_name: str = Field(..., description="Nombre del operador o chofer.")
    vehicle_plate: Optional[str] = Field(default=None, description="Placa del vehículo si aplica.")
    volume_liters: float = Field(..., description="Volumen en litros.")
    purpose: Optional[str] = Field(default=None, description="Motivo de uso si aplica.")
    tank_final_level: float = Field(..., description="Nivel físico final del tanque en litros.")
    evidence_photo_url: str = Field(..., description="URL en S3/MinIO de la evidencia WebP.")
    evidence_sha256: str = Field(..., description="Hash SHA-256 del archivo de evidencia.")
    idempotency_key: UUID = Field(..., description="Clave de idempotencia única.")
    trace_id: Optional[str] = Field(default=None, description="Correlation ID del registro.")


class CursorPaginatedTransactionsDTO(BaseModel):
    """DTO de respuesta paginada mediante Cursor (Keyset Pagination O(1))."""

    model_config = ConfigDict(extra="forbid")

    items: list[FuelTransactionResponseDTO] = Field(
        default_factory=list,
        description="Lista de transacciones en la página actual.",
    )
    next_cursor: Optional[str] = Field(
        default=None,
        description="Cursor opaco en Base64 (`timestamp_iso|uuid7`) para solicitar la siguiente página.",
    )
    has_more: bool = Field(
        ...,
        description="Indica si existen registros adicionales posteriores al cursor actual.",
    )
    limit: int = Field(..., description="Tamaño de página aplicado.")


class VolumetricBalanceResponseDTO(BaseModel):
    """DTO de respuesta analítica en tiempo real del balance volumétrico del tanque."""

    model_config = ConfigDict(extra="forbid")

    total_loaded_liters: float = Field(
        ...,
        description="Suma acumulada de todas las operaciones de CARGA en litros.",
    )
    total_discharged_liters: float = Field(
        ...,
        description="Suma acumulada de todas las operaciones de DESCARGA en litros.",
    )
    theoretical_balance_liters: float = Field(
        ...,
        description="Balance teórico neto calculado vía SQL: SUM(CARGA) - SUM(DESCARGA).",
    )
    last_reported_tank_level_liters: float = Field(
        ...,
        description="Última lectura física reportada en `tank_final_level`.",
    )
    discrepancy_liters: float = Field(
        ...,
        description="Diferencia volumétrica entre el nivel físico reportado y el balance teórico.",
    )
    total_transactions_count: int = Field(
        ...,
        description="Total histórico de transacciones auditadas.",
    )
    load_transactions_count: int = Field(
        ...,
        description="Cantidad total de eventos de CARGA.",
    )
    discharge_transactions_count: int = Field(
        ...,
        description="Cantidad total de eventos de DESCARGA.",
    )
    last_transaction_at: Optional[datetime] = Field(
        default=None,
        description="Timestamp UTC del último movimiento registrado.",
    )
    calculated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp UTC exacto del cálculo de agregación SQL.",
    )
