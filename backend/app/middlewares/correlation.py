"""Middleware de Correlación (Trace ID) y Cabeceras de Seguridad OWASP Top 10."""

from __future__ import annotations

import time
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.logging import get_trace_id, logger, set_client_ip, set_trace_id
from app.core.uuid7 import uuid7


class CorrelationAndSecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Propaga el Trace ID desde el PWA hasta PostgreSQL y aplica cabeceras OWASP."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        incoming_trace = (
            request.headers.get("X-Trace-ID")
            or request.headers.get("X-Correlation-ID")
            or str(uuid7())
        )
        set_trace_id(incoming_trace)

        forwarded_for = request.headers.get("X-Forwarded-For")
        client_ip = (
            forwarded_for.split(",")[0].strip()
            if forwarded_for
            else (request.client.host if request.client else "127.0.0.1")
        )
        set_client_ip(client_ip)

        start_time = time.perf_counter()
        logger.info(
            "HTTP request received",
            extra={
                "extra_data": {
                    "method": request.method,
                    "path": request.url.path,
                    "query": str(request.url.query),
                    "user_agent": request.headers.get("user-agent", "unknown"),
                }
            },
        )

        response: Response = await call_next(request)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

        # Cabeceras de trazabilidad y mitigación OWASP Top 10
        response.headers["X-Trace-ID"] = get_trace_id()
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(self), geolocation=()"
        response.headers["X-Process-Time-Ms"] = str(duration_ms)

        logger.info(
            "HTTP request completed",
            extra={
                "extra_data": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                }
            },
        )
        return response
