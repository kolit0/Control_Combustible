"""Middleware de Idempotencia Respaldado en Redis (TTL 24 Horas + Distributed In-Flight Lock).

Cumple el requisito de la Fase 4 e incorpora el patrón industrial de Stripe / GitHub:
1. Exige el header `X-Idempotency-Key` (un UUID válido) en todo `POST /api/v1/transactions`.
2. Si la clave ya fue completada dentro de las últimas 24 horas (86400s), retorna
   inmediatamente el estado 200/201 y el cuerpo JSON almacenado previamente con
   `X-Idempotency-Replayed: true` sin duplicar la inserción en PostgreSQL ni subir a S3.
3. Adquiere un bloqueo atómico en vuelo (`SET NX EX 60`) en `idempotency:lock:<uuid>`.
   Si llega una petición concurrente idéntica mientras la primera sigue procesando,
   responde `409 Conflict (IDEMPOTENCY_REQUEST_IN_FLIGHT)` evitando condiciones de carrera.
"""

from __future__ import annotations

import json
import uuid
from typing import Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.logging import get_trace_id, logger
from app.infrastructure.redis import redis_store


class RedisIdempotencyMiddleware(BaseHTTPMiddleware):
    """Intercepta peticiones POST mutables para garantizar semántica Exactly-Once y concurrencia segura."""

    TARGET_PATH = "/api/v1/transactions"
    IN_FLIGHT_LOCK_TTL_SECONDS = 60

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if request.method != "POST" or request.url.path.rstrip("/") != self.TARGET_PATH:
            return await call_next(request)

        raw_key = request.headers.get("X-Idempotency-Key")
        if not raw_key:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "code": "MISSING_IDEMPOTENCY_KEY",
                    "message": "El header 'X-Idempotency-Key' (UUID) es obligatorio para registrar transacciones.",
                    "trace_id": get_trace_id(),
                },
                headers={"X-Trace-ID": get_trace_id()},
            )

        try:
            normalized_uuid = str(uuid.UUID(raw_key.strip()))
        except ValueError:
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content={
                    "code": "INVALID_IDEMPOTENCY_KEY",
                    "message": "El header 'X-Idempotency-Key' debe ser un UUID válido.",
                    "trace_id": get_trace_id(),
                },
                headers={"X-Trace-ID": get_trace_id()},
            )

        redis_cache_key = f"idempotency:tx:{normalized_uuid}"
        redis_lock_key = f"idempotency:lock:{normalized_uuid}"

        # 1. Verificar si la transacción ya fue completada previamente (TTL 24h)
        cached_payload = await redis_store.get(redis_cache_key)
        if cached_payload is not None:
            cached_data = json.loads(cached_payload)
            logger.info(
                "Transacción idempotente detectada en Redis; retornando respuesta en caché sin tocar SQL.",
                extra={
                    "extra_data": {
                        "idempotency_key": normalized_uuid,
                        "cached_status": cached_data.get("status_code", 201),
                    }
                },
            )
            return JSONResponse(
                status_code=cached_data.get("status_code", status.HTTP_201_CREATED),
                content=cached_data.get("body"),
                headers={
                    "X-Idempotency-Key": normalized_uuid,
                    "X-Idempotency-Replayed": "true",
                    "X-Trace-ID": get_trace_id(),
                },
            )

        # 2. Adquirir bloqueo atómico en vuelo (SET NX EX) para prevenir condiciones de carrera
        lock_acquired = await redis_store.set_nx_ex(
            key=redis_lock_key,
            ttl_seconds=self.IN_FLIGHT_LOCK_TTL_SECONDS,
            value=get_trace_id(),
        )
        if not lock_acquired:
            logger.warning(
                "Colisión concurrente en vuelo detectada para X-Idempotency-Key.",
                extra={"extra_data": {"idempotency_key": normalized_uuid}},
            )
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "code": "IDEMPOTENCY_REQUEST_IN_FLIGHT",
                    "message": (
                        "Una petición con la misma clave X-Idempotency-Key se encuentra "
                        "actualmente en procesamiento. Reintente en unos segundos."
                    ),
                    "trace_id": get_trace_id(),
                },
                headers={
                    "Retry-After": "2",
                    "X-Idempotency-Key": normalized_uuid,
                    "X-Trace-ID": get_trace_id(),
                },
            )

        try:
            response: Response = await call_next(request)

            if response.status_code in (status.HTTP_200_OK, status.HTTP_201_CREATED):
                body_chunks = [chunk async for chunk in response.body_iterator]
                raw_body = b"".join(body_chunks)
                try:
                    parsed_body = json.loads(raw_body.decode("utf-8"))
                    cache_entry = json.dumps(
                        {
                            "status_code": response.status_code,
                            "body": parsed_body,
                        }
                    )
                    await redis_store.setex(
                        key=redis_cache_key,
                        ttl_seconds=settings.IDEMPOTENCY_TTL_SECONDS,
                        value=cache_entry,
                    )
                except Exception as exc:
                    logger.warning(
                        "No se pudo almacenar respuesta idempotente en Redis.",
                        extra={"extra_data": {"error": str(exc)}},
                    )

                headers = dict(response.headers)
                headers["X-Idempotency-Key"] = normalized_uuid
                headers["X-Idempotency-Replayed"] = "false"
                return Response(
                    content=raw_body,
                    status_code=response.status_code,
                    headers=headers,
                    media_type=response.media_type,
                )

            return response
        finally:
            await redis_store.delete(redis_lock_key)
