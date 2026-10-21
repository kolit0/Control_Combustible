"""Endpoints Analíticos en Tiempo Real (`GET /api/v1/analytics/balance`)."""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.deps import TransactionServiceDep
from app.schemas.transaction import VolumetricBalanceResponseDTO

router = APIRouter(prefix="/analytics", tags=["Analítica e Inventario Volumétrico"])


@router.get(
    "/balance",
    response_model=VolumetricBalanceResponseDTO,
    status_code=status.HTTP_200_OK,
    summary="Cálculo en tiempo real del balance volumétrico mediante agregación SQL SUM(CASE...)",
)
async def get_volumetric_balance(
    service: TransactionServiceDep,
) -> VolumetricBalanceResponseDTO:
    """Retorna el balance volumétrico teórico vs físico en tiempo real desde PostgreSQL."""
    return await service.get_realtime_balance()
