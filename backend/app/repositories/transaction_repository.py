"""Repositorio de Dominio para FuelTransaction con Paginación por Cursor y Agregación SQL.

Implementa:
1. Inserción ACID y consulta por `idempotency_key`.
2. Paginación basada en cursor compuesto `(timestamp DESC, id DESC)` con complejidad O(1)
   apoyada en el índice B-Tree `idx_fuel_transactions_timestamp_desc`.
3. Cálculo de balance volumétrico en tiempo real mediante `SUM(CASE...)` en SQL.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import OperatorType, TransactionType
from app.domain.models import FuelTransaction
from app.schemas.transaction import VolumetricBalanceResponseDTO


def encode_cursor(timestamp: datetime, record_id: UUID) -> str:
    """Codifica el par `(timestamp_iso, uuid7)` en un cursor opaco Base64 URL-safe."""
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    raw = f"{timestamp.isoformat()}|{record_id}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def decode_cursor(cursor_str: str) -> tuple[datetime, UUID]:
    """Decodifica un cursor Base64 a su tupla `(datetime, UUID)` para comparación Keyset."""
    try:
        decoded = base64.urlsafe_b64decode(cursor_str.encode("ascii")).decode("utf-8")
        ts_part, id_part = decoded.split("|", 1)
        parsed_ts = datetime.fromisoformat(ts_part)
        if parsed_ts.tzinfo is None:
            parsed_ts = parsed_ts.replace(tzinfo=timezone.utc)
        parsed_id = UUID(id_part)
        return parsed_ts, parsed_id
    except Exception as exc:
        raise ValueError("El cursor de paginación proporcionado es inválido o está corrupto.") from exc


class FuelTransactionRepository:
    """Repositorio asíncrono para operaciones de persistencia y analítica sobre `FuelTransaction`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_idempotency_key(
        self, idempotency_key: UUID
    ) -> Optional[FuelTransaction]:
        """Busca una transacción existente por su clave única de idempotencia."""
        stmt = select(FuelTransaction).where(
            FuelTransaction.idempotency_key == idempotency_key
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(self, entity: FuelTransaction) -> FuelTransaction:
        """Persiste una nueva entidad `FuelTransaction` dentro de una transacción ACID."""
        self._session.add(entity)
        await self._session.commit()
        await self._session.refresh(entity)
        return entity

    async def get_latest_tank_level(self) -> Decimal:
        """Obtiene la lectura más reciente del nivel de tanque para cálculos automáticos."""
        stmt = (
            select(FuelTransaction.tank_final_level)
            .order_by(FuelTransaction.timestamp.desc(), FuelTransaction.id.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        level = result.scalar_one_or_none()
        return Decimal(str(level)) if level is not None else Decimal("0.00")

    async def list_cursor_paginated(
        self,
        limit: int = 20,
        cursor: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        transaction_type: Optional[TransactionType] = None,
        operator_type: Optional[OperatorType] = None,
        operator_name: Optional[str] = None,
    ) -> tuple[list[FuelTransaction], Optional[str], bool]:
        """Retorna historial paginado mediante Cursor (Keyset Pagination) con filtros compuestos."""
        stmt = select(FuelTransaction)
        filters = []

        if date_from is not None:
            if date_from.tzinfo is None:
                date_from = date_from.replace(tzinfo=timezone.utc)
            filters.append(FuelTransaction.timestamp >= date_from)

        if date_to is not None:
            if date_to.tzinfo is None:
                date_to = date_to.replace(tzinfo=timezone.utc)
            filters.append(FuelTransaction.timestamp <= date_to)

        if transaction_type is not None:
            filters.append(FuelTransaction.transaction_type == transaction_type)

        if operator_type is not None:
            filters.append(FuelTransaction.operator_type == operator_type)

        if operator_name is not None and operator_name.strip():
            filters.append(
                FuelTransaction.operator_name.ilike(f"%{operator_name.strip()}%")
            )

        if cursor:
            cursor_ts, cursor_id = decode_cursor(cursor)
            filters.append(
                or_(
                    FuelTransaction.timestamp < cursor_ts,
                    and_(
                        FuelTransaction.timestamp == cursor_ts,
                        FuelTransaction.id < cursor_id,
                    ),
                )
            )

        if filters:
            stmt = stmt.where(and_(*filters))

        stmt = stmt.order_by(
            FuelTransaction.timestamp.desc(),
            FuelTransaction.id.desc(),
        ).limit(limit + 1)

        result = await self._session.execute(stmt)
        rows = list(result.scalars().all())

        has_more = len(rows) > limit
        items = rows[:limit]

        next_cursor: Optional[str] = None
        if has_more and items:
            last_item = items[-1]
            next_cursor = encode_cursor(last_item.timestamp, last_item.id)

        return items, next_cursor, has_more

    async def get_volumetric_balance(self) -> VolumetricBalanceResponseDTO:
        """Calcula en tiempo real el balance volumétrico usando funciones de agregación SQL `SUM(CASE...)`."""
        load_sum_expr = func.coalesce(
            func.sum(
                case(
                    (
                        FuelTransaction.transaction_type == TransactionType.CARGA,
                        FuelTransaction.volume_liters,
                    ),
                    else_=Decimal("0.00"),
                )
            ),
            Decimal("0.00"),
        )
        discharge_sum_expr = func.coalesce(
            func.sum(
                case(
                    (
                        FuelTransaction.transaction_type == TransactionType.DESCARGA,
                        FuelTransaction.volume_liters,
                    ),
                    else_=Decimal("0.00"),
                )
            ),
            Decimal("0.00"),
        )
        load_count_expr = func.coalesce(
            func.sum(
                case(
                    (FuelTransaction.transaction_type == TransactionType.CARGA, 1),
                    else_=0,
                )
            ),
            0,
        )
        discharge_count_expr = func.coalesce(
            func.sum(
                case(
                    (FuelTransaction.transaction_type == TransactionType.DESCARGA, 1),
                    else_=0,
                )
            ),
            0,
        )

        agg_stmt = select(
            load_sum_expr.label("total_loaded"),
            discharge_sum_expr.label("total_discharged"),
            func.count(FuelTransaction.id).label("total_count"),
            load_count_expr.label("load_count"),
            discharge_count_expr.label("discharge_count"),
            func.max(FuelTransaction.timestamp).label("last_tx_at"),
        )

        agg_result = await self._session.execute(agg_stmt)
        agg_row = agg_result.one()

        total_loaded = Decimal(str(agg_row.total_loaded or "0.00"))
        total_discharged = Decimal(str(agg_row.total_discharged or "0.00"))
        theoretical_balance = total_loaded - total_discharged

        # Obtener la última lectura física reportada en el tanque (`tank_final_level`)
        latest_stmt = (
            select(FuelTransaction.tank_final_level)
            .order_by(FuelTransaction.timestamp.desc(), FuelTransaction.id.desc())
            .limit(1)
        )
        latest_result = await self._session.execute(latest_stmt)
        latest_tank_level_raw = latest_result.scalar_one_or_none()
        last_reported_level = (
            Decimal(str(latest_tank_level_raw))
            if latest_tank_level_raw is not None
            else Decimal("0.00")
        )

        discrepancy = last_reported_level - theoretical_balance

        return VolumetricBalanceResponseDTO(
            total_loaded_liters=float(round(total_loaded, 2)),
            total_discharged_liters=float(round(total_discharged, 2)),
            theoretical_balance_liters=float(round(theoretical_balance, 2)),
            last_reported_tank_level_liters=float(round(last_reported_level, 2)),
            discrepancy_liters=float(round(discrepancy, 2)),
            total_transactions_count=int(agg_row.total_count or 0),
            load_transactions_count=int(agg_row.load_count or 0),
            discharge_transactions_count=int(agg_row.discharge_count or 0),
            last_transaction_at=agg_row.last_tx_at,
        )
