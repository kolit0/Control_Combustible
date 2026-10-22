"""Punto de entrada principal del Backend (FastAPI + OpenAPI 3.1.0).

Orquesta el ciclo de vida de la aplicación, inicialización de PostgreSQL 15+,
pool de Redis, políticas estrictas de CORS, middlewares de seguridad OWASP Top 10,
Rate Limiting, Idempotencia (24h) y propagación end-to-end del Trace ID.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import settings
from app.core.logging import get_trace_id, logger
from app.infrastructure.database import engine, init_database_and_seed
from app.infrastructure.redis import redis_store
from app.infrastructure.storage import storage_service
from app.middlewares.correlation import CorrelationAndSecurityHeadersMiddleware
from app.middlewares.idempotency import RedisIdempotencyMiddleware
from app.middlewares.media_validator import PayloadSizeGuardMiddleware
from app.middlewares.rate_limit import RedisRateLimitMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Gestiona el arranque y apagado ordenado de los recursos de infraestructura."""
    logger.info(
        "Iniciando Sistema de Telemetría e Inventario de Combustible (Gasoil)...",
        extra={"extra_data": {"environment": settings.ENVIRONMENT}},
    )
    try:
        await init_database_and_seed()
        storage_service.ensure_bucket_exists()
    except Exception as exc:
        logger.warning(
            "PostgreSQL aún no accesible durante el arranque inicial; las tablas se verificarán al conectar.",
            extra={"extra_data": {"reason": str(exc)}},
        )
    yield
    await redis_store.close()
    await engine.dispose()
    logger.info("Recursos de infraestructura cerrados correctamente.")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    openapi_version="3.1.0",
    description=(
        "API RESTful de misión crítica para telemetría manual, control de inventario "
        "volumétrico de Gasoil, validación criptográfica de evidencias fotográficas WebP "
        "en S3 y sincronización Offline-First con idempotencia garantizada."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# 1. Middleware de Idempotencia Redis (24h TTL)
app.add_middleware(RedisIdempotencyMiddleware)

# 2. Middleware de Rate Limiting Redis (30 req/min/IP en transacciones)
app.add_middleware(RedisRateLimitMiddleware)

# 3. Middleware de Guardia de Tamaño de Payload (Máximo 5MB)
app.add_middleware(PayloadSizeGuardMiddleware)

# 4. Middleware de Trace ID (Correlation ID) y Cabeceras de Seguridad OWASP
app.add_middleware(CorrelationAndSecurityHeadersMiddleware)

# 5. Política Estricta de CORS (Orígenes locales + Credenciales HttpOnly permitidas)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-Trace-ID",
        "X-Idempotency-Key",
        "X-Idempotency-Replayed",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    ],
)

app.include_router(api_v1_router)


@app.get("/health", tags=["Observabilidad y Salud"])
async def healthcheck() -> dict[str, str]:
    """Endpoint de liveness/readiness para orquestadores Docker y Kubernetes."""
    return {
        "status": "healthy",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "openapi_version": app.openapi_version,
        "trace_id": get_trace_id(),
    }
