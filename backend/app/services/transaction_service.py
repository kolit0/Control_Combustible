"""Servicio de Aplicación para el procesamiento transaccional de telemetría de Gasoil."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_trace_id, logger
from app.domain.enums import OperatorType, TransactionType
from app.domain.models import FuelTransaction
from app.infrastructure.storage import storage_service
from app.repositories.transaction_repository import FuelTransactionRepository
from app.schemas.transaction import (
    CursorPaginatedTransactionsDTO,
    FuelTransactionCreateDTO,
    FuelTransactionResponseDTO,
    VolumetricBalanceResponseDTO,
)


class FuelTransactionService:
    """Orquesta la validación de negocio, almacenamiento S3/WebP y persistencia ACID."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = FuelTransactionRepository(session)

    async def register_transaction(
        self,
        dto: FuelTransactionCreateDTO,
        validated_image_bytes: bytes,
        created_by_account_id: Optional[UUID] = None,
    ) -> tuple[FuelTransactionResponseDTO, bool]:
        """Registra una transacción de Gasoil garantizando idempotencia en BD y S3.

        Args:
            dto: Datos validados por Pydantic v2.
            validated_image_bytes: Bytes de la imagen ya validada en MIME y tamaño (<= 5MB).
            created_by_account_id: UUIDv7 opcional del operador autenticado.

        Returns:
            tuple[FuelTransactionResponseDTO, bool]: (DTO serializado, is_duplicate_replay)
        """
        # 1. Segunda barrera de idempotencia en PostgreSQL (Índice único uq_fuel_transactions_idempotency_key)
        existing_tx = await self._repository.get_by_idempotency_key(dto.idempotency_key)
        if existing_tx is not None:
            logger.info(
                "Clave de idempotencia ya existente en PostgreSQL; retornando registro previo.",
                extra={"extra_data": {"idempotency_key": str(dto.idempotency_key)}},
            )
            return FuelTransactionResponseDTO.model_validate(existing_tx), True

        # 2. Procesamiento SHA-256 + conversión WebP + subida a S3 (YYYY/MM/DD/<uuid>.webp)
        stored_evidence = await storage_service.store_evidence_photo(validated_image_bytes)

        # 3. Cálculo automático o validación del nivel final del tanque (Suma en CARGA, Resta en DESCARGA)
        current_tank_level = await self._repository.get_latest_tank_level()
        if dto.tank_final_level is not None:
            effective_tank_level = dto.tank_final_level
        else:
            if dto.transaction_type == TransactionType.CARGA:
                effective_tank_level = current_tank_level + dto.volume_liters
            else:
                effective_tank_level = max(Decimal("0.00"), current_tank_level - dto.volume_liters)

        # 4. Construcción de la entidad de dominio con timestamp UTC e inyección de Trace ID
        effective_timestamp = dto.client_timestamp or datetime.now(timezone.utc)
        entity = FuelTransaction(
            timestamp=effective_timestamp,
            transaction_type=dto.transaction_type,
            operator_type=dto.operator_type,
            operator_name=dto.operator_name,
            vehicle_plate=dto.vehicle_plate,
            volume_liters=dto.volume_liters,
            purpose=dto.purpose,
            tank_final_level=effective_tank_level,
            evidence_photo_url=stored_evidence.public_url,
            evidence_sha256=stored_evidence.sha256_hash,
            idempotency_key=dto.idempotency_key,
            created_by_account_id=created_by_account_id,
            trace_id=get_trace_id(),
        )

        try:
            saved_entity = await self._repository.create(entity)
        except IntegrityError:
            await self._session.rollback()
            concurrent_tx = await self._repository.get_by_idempotency_key(dto.idempotency_key)
            if concurrent_tx is not None:
                logger.info(
                    "Condición de carrera resuelta vía UNIQUE CONSTRAINT sobre idempotency_key.",
                    extra={"extra_data": {"idempotency_key": str(dto.idempotency_key)}},
                )
                return FuelTransactionResponseDTO.model_validate(concurrent_tx), True
            raise

        logger.info(
            "Transacción de combustible registrada exitosamente en PostgreSQL.",
            extra={
                "extra_data": {
                    "transaction_id": str(saved_entity.id),
                    "transaction_type": saved_entity.transaction_type.value,
                    "operator_type": saved_entity.operator_type.value,
                    "volume_liters": float(saved_entity.volume_liters),
                    "tank_final_level": float(saved_entity.tank_final_level),
                    "evidence_sha256": saved_entity.evidence_sha256,
                }
            },
        )
        return FuelTransactionResponseDTO.model_validate(saved_entity), False

    async def list_transactions(
        self,
        limit: int = 20,
        cursor: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        transaction_type: Optional[TransactionType] = None,
        operator_type: Optional[OperatorType] = None,
        operator_name: Optional[str] = None,
    ) -> CursorPaginatedTransactionsDTO:
        """Obtiene el historial paginado por cursor con filtros opcionales."""
        try:
            items, next_cursor, has_more = await self._repository.list_cursor_paginated(
                limit=limit,
                cursor=cursor,
                date_from=date_from,
                date_to=date_to,
                transaction_type=transaction_type,
                operator_type=operator_type,
                operator_name=operator_name,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "INVALID_PAGINATION_CURSOR",
                    "message": str(exc),
                    "trace_id": get_trace_id(),
                },
            ) from exc

        return CursorPaginatedTransactionsDTO(
            items=[FuelTransactionResponseDTO.model_validate(item) for item in items],
            next_cursor=next_cursor,
            has_more=has_more,
            limit=limit,
        )

    async def get_realtime_balance(self) -> VolumetricBalanceResponseDTO:
        """Retorna el cálculo analítico en tiempo real del balance volumétrico del tanque."""
        return await self._repository.get_volumetric_balance()
