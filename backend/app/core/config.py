"""Configuración tipada del sistema basada en Pydantic Settings v2.

Gestiona variables de entorno, conexión asíncrona a PostgreSQL 15+, Redis,
MinIO/S3, políticas estrictas de CORS y el par de claves asimétricas RSA-2048
para autenticación JWT (RS256).
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, List

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _generate_rsa_keypair() -> tuple[str, str]:
    """Genera un par de claves RSA de 2048 bits en formato PEM para firma RS256.

    Se invoca automáticamente cuando no se inyectan claves PEM estáticas por
    variables de entorno, garantizando que el algoritmo RS256 funcione siempre.

    Returns:
        tuple[str, str]: (private_key_pem, public_key_pem)
    """
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")

    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return private_pem, public_pem


_DEFAULT_PRIV_PEM, _DEFAULT_PUB_PEM = _generate_rsa_keypair()


class Settings(BaseSettings):
    """Esquema inmutable de configuración de la aplicación."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Metadatos del Servicio
    ENVIRONMENT: str = Field(default="development")
    APP_NAME: str = Field(default="Sistema de Telemetría e Inventario de Gasoil")
    APP_VERSION: str = Field(default="1.0.0")
    DEBUG: bool = Field(default=False)

    # PostgreSQL 15+ (SQLAlchemy 2.0 Async)
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://gasoil_admin:gasoil_secure_pass_2026@localhost:5432/gasoil_telemetry"
    )

    # Redis (Rate Limiting & Idempotency 24h)
    REDIS_URL: str = Field(
        default="redis://:redis_secure_pass_2026@localhost:6379/0"
    )

    # Almacenamiento S3 / MinIO
    S3_ENDPOINT_URL: str = Field(default="http://localhost:9000")
    S3_PUBLIC_URL: str = Field(default="http://localhost:9000")
    S3_ACCESS_KEY: str = Field(default="minio_admin_key")
    S3_SECRET_KEY: str = Field(default="minio_secret_key_2026")
    S3_BUCKET_NAME: str = Field(default="gasoil-evidence-bucket")
    S3_REGION: str = Field(default="us-east-1")

    # Seguridad Criptográfica RS256 & Cookies HttpOnly
    JWT_ALGORITHM: str = Field(default="RS256")
    JWT_PRIVATE_KEY_PEM: str = Field(default=_DEFAULT_PRIV_PEM)
    JWT_PUBLIC_KEY_PEM: str = Field(default=_DEFAULT_PUB_PEM)
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, ge=5, le=120)
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, ge=1, le=30)
    COOKIE_SECURE: bool = Field(default=False)
    COOKIE_DOMAIN: str | None = Field(default=None)

    # Operador y Administrador por defecto (Seed inicial para puesta en marcha)
    DEFAULT_OPERATOR_USERNAME: str = Field(default="operador_patio")
    DEFAULT_OPERATOR_PASSWORD: str = Field(default="GasoilPatio#2026!")
    DEFAULT_OPERATOR_FULL_NAME: str = Field(default="Carlos Mendoza (Supervisor Patio)")

    DEFAULT_ADMIN_USERNAME: str = Field(default="admin_general")
    DEFAULT_ADMIN_PASSWORD: str = Field(default="GasoilAdmin#2026!")
    DEFAULT_ADMIN_FULL_NAME: str = Field(default="Administrador General de Telemetría")

    # Políticas de Protección de API
    CORS_ALLOWED_ORIGINS: Annotated[List[str], NoDecode] = Field(
        default=["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    RATE_LIMIT_TRANSACTIONS_PER_MINUTE: int = Field(default=30, ge=1)
    IDEMPOTENCY_TTL_SECONDS: int = Field(default=86400, ge=60)
    MAX_UPLOAD_SIZE_BYTES: int = Field(default=5 * 1024 * 1024)  # 5 MB exactos

    @field_validator("CORS_ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | List[str]) -> List[str]:
        """Parsea lista de orígenes permitidos en formato JSON o CSV."""
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            trimmed = value.strip()
            if trimmed.startswith("["):
                parsed = json.loads(trimmed)
                return [str(item).strip() for item in parsed]
            return [item.strip() for item in trimmed.split(",") if item.strip()]
        return ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    """Retorna instancia singleton en caché de la configuración global."""
    return Settings()


settings = get_settings()
