"""Inyección de Dependencias de FastAPI: Sesiones ACID y Autenticación Zero-Trust RS256."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Optional
from uuid import UUID

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_trace_id
from app.core.security import (
    ACCESS_COOKIE_NAME,
    decode_asymmetric_jwt,
    is_token_jti_revoked,
)
from app.domain.enums import OperatorType
from app.domain.models import OperatorAccount
from app.infrastructure.database import get_db_session
from app.schemas.auth import OperatorProfileDTO
from app.services.transaction_service import FuelTransactionService

DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]


def get_transaction_service(session: DbSessionDep) -> FuelTransactionService:
    """Construye una instancia del servicio transaccional con la sesión activa."""
    return FuelTransactionService(session)


TransactionServiceDep = Annotated[FuelTransactionService, Depends(get_transaction_service)]


async def get_current_operator(
    session: DbSessionDep,
    access_cookie: Annotated[Optional[str], Cookie(alias=ACCESS_COOKIE_NAME)] = None,
    authorization: Annotated[Optional[str], Header()] = None,
) -> OperatorProfileDTO:
    """Valida el JWT RS256 proveniente de Cookie HttpOnly o de Header Authorization (soporte CLI)."""
    raw_token = access_cookie
    if not raw_token and authorization and authorization.startswith("Bearer "):
        raw_token = authorization.split("Bearer ", 1)[1].strip()

    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "MISSING_AUTH_CREDENTIALS",
                "message": "Sesión no autenticada. No se encontró la cookie HttpOnly ni el Bearer token.",
                "trace_id": get_trace_id(),
            },
        )

    try:
        claims = decode_asymmetric_jwt(raw_token, expected_type="access")
        username = str(claims["sub"])
        jti = str(claims["jti"])
        exp_ts = int(claims["exp"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "ACCESS_TOKEN_EXPIRED",
                "message": "El token de acceso ha expirado. Ejecute Silent Refresh en /api/v1/auth/refresh.",
                "trace_id": get_trace_id(),
            },
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "INVALID_ACCESS_TOKEN",
                "message": f"Firma RS256 inválida o token corrupto: {exc}",
                "trace_id": get_trace_id(),
            },
        ) from exc

    if await is_token_jti_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "ACCESS_TOKEN_REVOKED",
                "message": "La sesión fue cerrada o revocada.",
                "trace_id": get_trace_id(),
            },
        )

    stmt = select(OperatorAccount).where(
        OperatorAccount.username == username,
        OperatorAccount.is_active.is_(True),
    )
    result = await session.execute(stmt)
    account = result.scalar_one_or_none()

    if account is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "OPERATOR_ACCOUNT_INACTIVE",
                "message": "La cuenta del operador no existe o fue revocada.",
                "trace_id": get_trace_id(),
            },
        )

    return OperatorProfileDTO(
        id=account.id,
        username=account.username,
        full_name=account.full_name,
        role=OperatorType(account.role),
        session_expires_at=datetime.fromtimestamp(exp_ts, tz=timezone.utc),
        trace_id=get_trace_id(),
    )


async def get_current_admin(
    current_operator: Annotated[OperatorProfileDTO, Depends(get_current_operator)],
) -> OperatorProfileDTO:
    """Verifica que el usuario autenticado tenga el rol estricto de ADMINISTRADOR."""
    if current_operator.role != OperatorType.ADMINISTRADOR:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FORBIDDEN_ADMIN_ACCESS",
                "message": "Acceso denegado. Se requieren credenciales de Administrador.",
                "trace_id": get_trace_id(),
            },
        )
    return current_operator


async def get_optional_operator_id(
    session: DbSessionDep,
    access_cookie: Annotated[Optional[str], Cookie(alias=ACCESS_COOKIE_NAME)] = None,
) -> Optional[UUID]:
    """Extrae el UUID de la cuenta autenticada si la cookie RS256 está presente y no revocada."""
    if not access_cookie:
        return None
    try:
        claims = decode_asymmetric_jwt(access_cookie, expected_type="access")
        if await is_token_jti_revoked(str(claims["jti"])):
            return None
        username = str(claims["sub"])
        stmt = select(OperatorAccount.id).where(
            OperatorAccount.username == username,
            OperatorAccount.is_active.is_(True),
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()
    except Exception:
        return None
