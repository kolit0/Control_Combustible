"""Modelado de Entidades SQLAlchemy 2.0 con estricto cumplimiento ACID y 3NF.

Implementa claves primarias UUIDv7 secuenciales en el tiempo, restricciones CHECK
a nivel de motor relacional e índices B-Tree optimizados para consultas de
rango temporal, filtrado por rol y agregaciones volumétricas.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SqlEnum,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.uuid7 import uuid7
from app.domain.enums import OperatorType, TransactionType


def utc_now() -> datetime:
    """Retorna la marca de tiempo actual en UTC con información de zona horaria."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Clase base declarativa de SQLAlchemy 2.0 con soporte de anotaciones estrictas."""


class OperatorAccount(Base):
    """Entidad de Cuenta de Operador (3NF) para autenticación Zero-Trust RS256."""

    __tablename__ = "operator_accounts"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid7,
        comment="Clave primaria UUIDv7 con ordenamiento temporal.",
    )
    username: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
        comment="Identificador único de inicio de sesión del operador.",
    )
    full_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Nombre completo del operador o supervisor de patio.",
    )
    role: Mapped[OperatorType] = mapped_column(
        SqlEnum(
            OperatorType,
            name="operator_type_enum",
            create_constraint=True,
            validate_strings=True,
        ),
        nullable=False,
        default=OperatorType.OPERADOR_INTERNO,
        index=True,
        comment="Rol operativo asignado al usuario.",
    )
    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Hash Argon2id de la contraseña del operador.",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class FuelTransaction(Base):
    """Entidad Principal: FuelTransaction (Registro inmutable de telemetría de Gasoil).

    Cumple estrictamente el esquema de la Fase 1:
    - id: UUIDv7 (Primary Key)
    - timestamp: TIMESTAMPTZ (UTC por defecto, indexado B-Tree)
    - transaction_type: ENUM estricto ['CARGA', 'DESCARGA']
    - operator_type: ENUM estricto ['OPERADOR_INTERNO', 'CHOFER']
    - operator_name: VARCHAR(100), NOT NULL
    - vehicle_plate: VARCHAR(20), NULLABLE, CHECK (operator_type = 'OPERADOR_INTERNO' OR vehicle_plate IS NOT NULL)
    - volume_liters: DECIMAL(10,2), NOT NULL, CHECK (volume_liters > 0)
    - purpose: VARCHAR(255), NULLABLE (Requerido si transaction_type == 'DESCARGA')
    - tank_final_level: DECIMAL(10,2), NOT NULL
    - evidence_photo_url: VARCHAR(512), NOT NULL
    - idempotency_key: UUID (UNIQUE INDEX)
    """

    __tablename__ = "fuel_transactions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid7,
        comment="UUIDv7 (Primary Key) con ordenamiento secuencial temporal.",
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        comment="TIMESTAMPTZ en UTC por defecto.",
    )
    transaction_type: Mapped[TransactionType] = mapped_column(
        SqlEnum(
            TransactionType,
            name="transaction_type_enum",
            create_constraint=True,
            validate_strings=True,
        ),
        nullable=False,
        comment="ENUM estricto ['CARGA', 'DESCARGA'].",
    )
    operator_type: Mapped[OperatorType] = mapped_column(
        SqlEnum(
            OperatorType,
            name="operator_type_enum",
            create_constraint=True,
            validate_strings=True,
        ),
        nullable=False,
        comment="ENUM estricto ['OPERADOR_INTERNO', 'CHOFER'].",
    )
    operator_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Nombre completo del operador o chofer responsable.",
    )
    vehicle_plate: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
        comment="Placa de la unidad vehicular (Obligatoria si operator_type == 'CHOFER').",
    )
    volume_liters: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        comment="Volumen trasegado en litros (DECIMAL(10,2) > 0).",
    )
    purpose: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        comment="Motivo de uso o destino del combustible (Requerido si transaction_type == 'DESCARGA').",
    )
    tank_final_level: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        comment="Lectura física final del tanque principal en litros (DECIMAL(10,2)).",
    )
    evidence_photo_url: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        comment="URL del objeto WebP almacenado en S3/MinIO (YYYY/MM/DD/<uuid>.webp).",
    )
    evidence_sha256: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="Hash criptográfico SHA-256 del archivo binario procesado.",
    )
    idempotency_key: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        unique=True,
        comment="UUID con índice único para evitar duplicidad por reintentos de red.",
    )
    created_by_account_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("operator_accounts.id", ondelete="SET NULL"),
        nullable=True,
        comment="Referencia 3NF opcional a la cuenta autenticada que registró la operación.",
    )
    trace_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        comment="Correlation / Trace ID del request original para auditoría end-to-end.",
    )

    __table_args__ = (
        CheckConstraint(
            "operator_type = 'OPERADOR_INTERNO' OR (vehicle_plate IS NOT NULL AND length(trim(vehicle_plate)) > 0)",
            name="ck_fuel_transactions_vehicle_plate_required",
        ),
        CheckConstraint(
            "volume_liters > 0",
            name="ck_fuel_transactions_volume_positive",
        ),
        CheckConstraint(
            "transaction_type = 'CARGA' OR (purpose IS NOT NULL AND length(trim(purpose)) > 0)",
            name="ck_fuel_transactions_purpose_on_discharge",
        ),
        CheckConstraint(
            "tank_final_level >= 0",
            name="ck_fuel_transactions_tank_final_level_non_negative",
        ),
        Index(
            "uq_fuel_transactions_idempotency_key",
            "idempotency_key",
            unique=True,
            postgresql_using="btree",
        ),
        Index(
            "idx_fuel_transactions_timestamp_desc",
            timestamp.desc(),
            id.desc(),
            postgresql_using="btree",
        ),
        Index(
            "idx_fuel_transactions_transaction_type",
            "transaction_type",
            postgresql_using="btree",
        ),
        Index(
            "idx_fuel_transactions_operator_type",
            "operator_type",
            postgresql_using="btree",
        ),
        Index(
            "idx_fuel_transactions_operator_name",
            "operator_name",
            postgresql_using="btree",
        ),
    )
