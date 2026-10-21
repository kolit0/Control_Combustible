"""Seguridad Zero-Trust: JWT Asimétrico (RS256) y Gestión de Cookies HttpOnly.

Cumple las mitigaciones OWASP Top 10 exigidas en la Fase 4:
1. Firma con clave privada RSA-2048 y verificación con clave pública RSA-2048 (RS256).
2. Entrega exclusiva mediante cookies `HttpOnly`, `Secure`, `SameSite=Strict`.
3. Soporte de Silent Refresh mediante Refresh Token rotativo de corta/media vida.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import jwt
from fastapi import Response
from pwdlib import PasswordHash

from app.core.config import settings
from app.core.uuid7 import uuid7

password_hasher = PasswordHash.recommended()

ACCESS_COOKIE_NAME = "gasoil_access_token"
REFRESH_COOKIE_NAME = "gasoil_refresh_token"


def hash_password(plain_password: str) -> str:
    """Genera un hash Argon2id seguro a partir de una contraseña en texto plano."""
    return password_hasher.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifica de forma resistente a ataques de timing una contraseña contra su hash."""
    try:
        return password_hasher.verify(plain_password, hashed_password)
    except Exception:
        return False


def create_asymmetric_jwt(
    subject: str,
    full_name: str,
    role: str,
    token_type: Literal["access", "refresh"] = "access",
) -> str:
    """Firma un JSON Web Token asimétrico usando el algoritmo RS256.

    Args:
        subject: Identificador único o username del operador autenticado.
        full_name: Nombre completo del operador.
        role: Rol de dominio ('OPERADOR_INTERNO' o 'CHOFER').
        token_type: Tipo de token ('access' o 'refresh').

    Returns:
        str: JWT firmado criptográficamente con la clave privada RSA.
    """
    now = datetime.now(timezone.utc)
    if token_type == "access":
        expire = now + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    else:
        expire = now + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)

    payload: dict[str, Any] = {
        "sub": subject,
        "name": full_name,
        "role": role,
        "type": token_type,
        "jti": str(uuid7()),
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "iss": settings.APP_NAME,
    }

    return jwt.encode(
        payload=payload,
        key=settings.JWT_PRIVATE_KEY_PEM,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_asymmetric_jwt(
    token: str,
    expected_type: Literal["access", "refresh"] = "access",
) -> dict[str, Any]:
    """Verifica y decodifica un JWT usando exclusivamente la clave pública RSA (RS256).

    Args:
        token: Cadena JWT extraída de la cookie HttpOnly.
        expected_type: Tipo de token esperado ('access' o 'refresh').

    Returns:
        dict[str, Any]: Claims validados del token.

    Raises:
        jwt.InvalidTokenError: Si el token expiró, fue alterado o el tipo no coincide.
    """
    decoded: dict[str, Any] = jwt.decode(
        jwt=token,
        key=settings.JWT_PUBLIC_KEY_PEM,
        algorithms=[settings.JWT_ALGORITHM],
        options={"require": ["exp", "iat", "sub", "type", "jti"]},
    )
    if decoded.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Se esperaba un token de tipo '{expected_type}'.")
    return decoded


def set_auth_cookies(
    response: Response,
    access_token: str,
    refresh_token: str,
) -> None:
    """Inyecta los tokens de sesión en cookies HttpOnly, Secure y SameSite=Strict.

    Prohíbe el acceso desde JavaScript (`httponly=True`) mitigando vectores XSS
    y bloquea el envío cross-site (`samesite="strict"`) mitigando vectores CSRF.
    """
    access_max_age = settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60
    refresh_max_age = settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS * 86400

    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        max_age=access_max_age,
        expires=access_max_age,
        path="/",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=refresh_max_age,
        expires=refresh_max_age,
        path="/api/v1/auth",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )


def clear_auth_cookies(response: Response) -> None:
    """Elimina las cookies HttpOnly de sesión al cerrar sesión."""
    response.delete_cookie(
        key=ACCESS_COOKIE_NAME,
        path="/",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/api/v1/auth",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )
