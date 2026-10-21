"""Endpoints de Autenticación Zero-Trust (RS256 + Cookies HttpOnly + Silent Refresh con Revocación JTI)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from sqlalchemy import select

from app.api.deps import DbSessionDep, get_current_operator
from app.core.config import settings
from app.core.logging import get_trace_id, logger
from app.core.security import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    clear_auth_cookies,
    create_asymmetric_jwt,
    decode_asymmetric_jwt,
    is_token_jti_revoked,
    revoke_token_jti,
    set_auth_cookies,
    verify_password,
)
from app.domain.enums import OperatorType
from app.domain.models import OperatorAccount
from app.schemas.auth import LoginRequestDTO, OperatorProfileDTO

router = APIRouter(prefix="/auth", tags=["Autenticación Zero-Trust (RS256)"])


@router.post(
    "/login",
    response_model=OperatorProfileDTO,
    status_code=status.HTTP_200_OK,
    summary="Autenticación de operador con emisión de JWT RS256 en Cookies HttpOnly",
)
async def login_operator(
    credentials: LoginRequestDTO,
    response: Response,
    session: DbSessionDep,
) -> OperatorProfileDTO:
    """Autentica al operador y entrega los tokens RS256 exclusivamente vía Cookies HttpOnly."""
    stmt = select(OperatorAccount).where(
        OperatorAccount.username == credentials.username,
        OperatorAccount.is_active.is_(True),
    )
    result = await session.execute(stmt)
    account = result.scalar_one_or_none()

    if account is None or not verify_password(credentials.password, account.hashed_password):
        logger.warning(
            "Intento fallido de inicio de sesión.",
            extra={"extra_data": {"username": credentials.username}},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "INVALID_CREDENTIALS",
                "message": "Usuario o contraseña incorrectos.",
                "trace_id": get_trace_id(),
            },
        )

    access_token = create_asymmetric_jwt(
        subject=account.username,
        full_name=account.full_name,
        role=account.role.value,
        token_type="access",
    )
    refresh_token = create_asymmetric_jwt(
        subject=account.username,
        full_name=account.full_name,
        role=account.role.value,
        token_type="refresh",
    )

    set_auth_cookies(
        response=response,
        access_token=access_token,
        refresh_token=refresh_token,
    )

    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES
    )
    logger.info(
        "Operador autenticado exitosamente con JWT RS256.",
        extra={"extra_data": {"username": account.username, "role": account.role.value}},
    )
    return OperatorProfileDTO(
        id=account.id,
        username=account.username,
        full_name=account.full_name,
        role=OperatorType(account.role),
        session_expires_at=expires_at,
        trace_id=get_trace_id(),
    )


@router.post(
    "/refresh",
    response_model=OperatorProfileDTO,
    status_code=status.HTTP_200_OK,
    summary="Silent Refresh: Rotación silenciosa de tokens RS256 con revocación JTI en Redis",
)
async def silent_refresh_token(
    response: Response,
    session: DbSessionDep,
    refresh_cookie: Annotated[Optional[str], Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> OperatorProfileDTO:
    """Valida el Refresh Token HttpOnly con la clave pública RSA, revoca su JTI y rota la sesión."""
    if not refresh_cookie:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "MISSING_REFRESH_COOKIE",
                "message": "No se encontró la cookie HttpOnly de refresco.",
                "trace_id": get_trace_id(),
            },
        )

    try:
        claims = decode_asymmetric_jwt(refresh_cookie, expected_type="refresh")
        username = str(claims["sub"])
        jti = str(claims["jti"])
        exp_ts = int(claims["exp"])
    except jwt.InvalidTokenError as exc:
        clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "INVALID_REFRESH_TOKEN",
                "message": f"El Refresh Token expiró o es inválido: {exc}",
                "trace_id": get_trace_id(),
            },
        ) from exc

    if await is_token_jti_revoked(jti):
        clear_auth_cookies(response)
        logger.warning(
            "Intento de reutilización de Refresh Token ya rotado/revocado detectado.",
            extra={"extra_data": {"username": username, "jti": jti}},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "REFRESH_TOKEN_REVOKED",
                "message": "El Refresh Token ya fue utilizado o revocado.",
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
        clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "OPERATOR_ACCOUNT_INACTIVE",
                "message": "Cuenta de operador inactiva.",
                "trace_id": get_trace_id(),
            },
        )

    # Revocar el Refresh Token consumido (Refresh Token Rotation OWASP Best Practice)
    await revoke_token_jti(jti=jti, exp_timestamp=exp_ts)

    new_access_token = create_asymmetric_jwt(
        subject=account.username,
        full_name=account.full_name,
        role=account.role.value,
        token_type="access",
    )
    new_refresh_token = create_asymmetric_jwt(
        subject=account.username,
        full_name=account.full_name,
        role=account.role.value,
        token_type="refresh",
    )

    set_auth_cookies(
        response=response,
        access_token=new_access_token,
        refresh_token=new_refresh_token,
    )

    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES
    )
    logger.info(
        "Silent Refresh completado exitosamente para operador en patio.",
        extra={"extra_data": {"username": account.username}},
    )
    return OperatorProfileDTO(
        id=account.id,
        username=account.username,
        full_name=account.full_name,
        role=OperatorType(account.role),
        session_expires_at=expires_at,
        trace_id=get_trace_id(),
    )


@router.get(
    "/me",
    response_model=OperatorProfileDTO,
    status_code=status.HTTP_200_OK,
    summary="Obtiene el perfil del operador autenticado mediante la cookie HttpOnly",
)
async def get_authenticated_profile(
    current_operator: Annotated[OperatorProfileDTO, Depends(get_current_operator)],
) -> OperatorProfileDTO:
    """Retorna los metadatos de sesión activa del operador."""
    return current_operator


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cierra la sesión revocando los JTI activos y eliminando las cookies HttpOnly",
)
async def logout_operator(
    response: Response,
    access_cookie: Annotated[Optional[str], Cookie(alias=ACCESS_COOKIE_NAME)] = None,
    refresh_cookie: Annotated[Optional[str], Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> Response:
    """Revoca en Redis los tokens presentes y destruye las cookies HttpOnly."""
    for raw_token, token_type in ((access_cookie, "access"), (refresh_cookie, "refresh")):
        if raw_token:
            try:
                claims = decode_asymmetric_jwt(raw_token, expected_type=token_type)  # type: ignore[arg-type]
                await revoke_token_jti(str(claims["jti"]), int(claims["exp"]))
            except Exception:
                pass

    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
