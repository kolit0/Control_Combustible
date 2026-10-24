"""Endpoints Administrativos Corporativos (RBAC - Rol ADMINISTRADOR).

Permite la auditoría completa de transacciones, visualización de evidencias,
y la gestión de cuentas para operarios y choferes con soporte de acceso Web y CLI.
"""

from __future__ import annotations

from typing import Annotated, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select

from app.api.deps import DbSessionDep, get_current_admin
from app.core.logging import get_trace_id, logger
from app.core.security import hash_password
from app.domain.enums import OperatorType
from app.domain.models import FuelTransaction, OperatorAccount
from app.schemas.auth import (
    OperatorAccountListItemDTO,
    OperatorCreateRequestDTO,
    OperatorProfileDTO,
)
from app.schemas.transaction import FuelTransactionResponseDTO

router = APIRouter(prefix="/admin", tags=["Administración Corporativa (RBAC)"])


@router.get(
    "/operators",
    response_model=List[OperatorAccountListItemDTO],
    summary="Listado completo de cuentas de operadores, choferes y administradores",
)
async def list_operators(
    _: Annotated[OperatorProfileDTO, Depends(get_current_admin)],
    session: DbSessionDep,
) -> List[OperatorAccountListItemDTO]:
    """Retorna todas las cuentas registradas con su estado y rol."""
    stmt = select(OperatorAccount).order_by(desc(OperatorAccount.created_at))
    result = await session.execute(stmt)
    accounts = result.scalars().all()
    return [
        OperatorAccountListItemDTO(
            id=acc.id,
            username=acc.username,
            full_name=acc.full_name,
            role=acc.role,
            is_active=acc.is_active,
            created_at=acc.created_at,
        )
        for acc in accounts
    ]


@router.post(
    "/operators",
    response_model=OperatorAccountListItemDTO,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar un nuevo operador o chofer para acceso Web y CLI",
)
async def create_operator(
    payload: OperatorCreateRequestDTO,
    _: Annotated[OperatorProfileDTO, Depends(get_current_admin)],
    session: DbSessionDep,
) -> OperatorAccountListItemDTO:
    """Crea una nueva cuenta operativa o de chofer en la base de datos."""
    clean_username = payload.username.strip().lower()

    # Verificar si el nombre de usuario ya está registrado
    stmt_check = select(OperatorAccount).where(OperatorAccount.username == clean_username)
    res_check = await session.execute(stmt_check)
    if res_check.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "USERNAME_ALREADY_EXISTS",
                "message": f"El nombre de usuario '{clean_username}' ya se encuentra registrado.",
                "trace_id": get_trace_id(),
            },
        )

    new_account = OperatorAccount(
        username=clean_username,
        full_name=payload.full_name.strip(),
        role=payload.role,
        hashed_password=hash_password(payload.password),
        is_active=True,
    )
    session.add(new_account)
    await session.commit()
    await session.refresh(new_account)

    logger.info(
        "Nueva cuenta operativa creada por el Administrador.",
        extra={
            "extra_data": {
                "username": new_account.username,
                "role": new_account.role.value,
                "created_id": str(new_account.id),
            }
        },
    )

    return OperatorAccountListItemDTO(
        id=new_account.id,
        username=new_account.username,
        full_name=new_account.full_name,
        role=new_account.role,
        is_active=new_account.is_active,
        created_at=new_account.created_at,
    )


@router.patch(
    "/operators/{operator_id}/toggle-active",
    response_model=OperatorAccountListItemDTO,
    summary="Activar o desactivar cuenta de operador / chofer",
)
async def toggle_operator_status(
    operator_id: UUID,
    admin: Annotated[OperatorProfileDTO, Depends(get_current_admin)],
    session: DbSessionDep,
) -> OperatorAccountListItemDTO:
    """Habilita o deshabilita el acceso de un operador a la plataforma y CLI."""
    if admin.id == operator_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "CANNOT_DEACTIVATE_SELF",
                "message": "No puede desactivar su propia cuenta de administrador en uso.",
                "trace_id": get_trace_id(),
            },
        )

    stmt = select(OperatorAccount).where(OperatorAccount.id == operator_id)
    res = await session.execute(stmt)
    account = res.scalar_one_or_none()
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "OPERATOR_NOT_FOUND",
                "message": "La cuenta indicada no existe en el sistema.",
                "trace_id": get_trace_id(),
            },
        )

    account.is_active = not account.is_active
    await session.commit()
    await session.refresh(account)

    return OperatorAccountListItemDTO(
        id=account.id,
        username=account.username,
        full_name=account.full_name,
        role=account.role,
        is_active=account.is_active,
        created_at=account.created_at,
    )


@router.get(
    "/transactions/all",
    response_model=List[FuelTransactionResponseDTO],
    summary="Auditoría global de transacciones con visualización completa de evidencias S3",
)
async def list_all_transactions_admin(
    _: Annotated[OperatorProfileDTO, Depends(get_current_admin)],
    session: DbSessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> List[FuelTransactionResponseDTO]:
    """Retorna el registro completo de transacciones para supervisión corporativa."""
    stmt = (
        select(FuelTransaction)
        .order_by(desc(FuelTransaction.timestamp), desc(FuelTransaction.id))
        .limit(limit)
    )
    result = await session.execute(stmt)
    records = result.scalars().all()
    return [FuelTransactionResponseDTO.model_validate(rec) for rec in records]
