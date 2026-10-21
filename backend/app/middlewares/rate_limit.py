"""Middleware de Rate Limiting respaldado por Redis (Protección DDoS / Fuerza Bruta).

Aplica un límite estricto de 30 peticiones por minuto por IP sobre los endpoints
de transacciones (`/api/v1/transactions`), exponiendo cabeceras estándar RFC 6585.
"""

from __future__ import annotations

from typing import Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.logging import get_client_ip, get_trace_id, logger
from app.infrastructure.redis import redis_store


class RedisRateLimitMiddleware(BaseHTTPMiddleware):
    """Controlador de tasa de peticiones por IP respaldado en Redis."""

    WINDOW_SECONDS = 60

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path
        if not path.startswith("/api/v1/transactions"):
            return await call_next(request)

        client_ip = get_client_ip()
        limit = settings.RATE_LIMIT_TRANSACTIONS_PER_MINUTE
        redis_key = f"ratelimit:transactions:{client_ip}"

        current_count, ttl_seconds = await redis_store.incr_with_window(
            key=redis_key,
            window_seconds=self.WINDOW_SECONDS,
        )
        remaining = max(0, limit - current_count)

        if current_count > limit:
            logger.warning(
                "Rate limit excedido para IP en endpoint de transacciones.",
                extra={
                    "extra_data": {
                        "client_ip": client_ip,
                        "current_count": current_count,
                        "limit": limit,
                        "retry_after_seconds": ttl_seconds,
                    }
                },
            )
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "code": "RATE_LIMIT_EXCEEDED",
                    "message": (
                        f"Se superó el límite de {limit} peticiones por minuto. "
                        f"Reintente en {ttl_seconds} segundos."
                    ),
                    "trace_id": get_trace_id(),
                },
                headers={
                    "Retry-After": str(ttl_seconds),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(ttl_seconds),
                    "X-Trace-ID": get_trace_id(),
                },
            )

        response: Response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(ttl_seconds)
        return response
