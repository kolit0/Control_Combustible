"""Observabilidad y Logging Estructurado en JSON (ELK / Grafana Loki).

Propaga un Trace ID (Correlation ID) mediante `contextvars` desde el Request HTTP
entrante del PWA, a través de todos los middlewares y servicios, hasta las
consultas ejecutadas por SQLAlchemy en PostgreSQL.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from app.core.config import settings
from app.core.uuid7 import uuid7

# ContextVar global por corrutina para mantener el Correlation / Trace ID
trace_id_ctx_var: ContextVar[str] = ContextVar("trace_id", default="")
client_ip_ctx_var: ContextVar[str] = ContextVar("client_ip", default="unknown")


def get_trace_id() -> str:
    """Obtiene el Trace ID activo en el contexto asíncrono o genera un UUIDv7."""
    current = trace_id_ctx_var.get()
    if not current:
        current = str(uuid7())
        trace_id_ctx_var.set(current)
    return current


def set_trace_id(trace_id: str) -> None:
    """Asigna el Trace ID activo para la petición HTTP en curso."""
    trace_id_ctx_var.set(trace_id)


def get_client_ip() -> str:
    """Obtiene la IP del cliente asociada al contexto actual."""
    return client_ip_ctx_var.get()


def set_client_ip(ip_address: str) -> None:
    """Asigna la IP del cliente al contexto actual."""
    client_ip_ctx_var.set(ip_address)


class StructuredJsonFormatter(logging.Formatter):
    """Formateador JSON estricto compatible con Elasticsearch/Logstash/Kibana y Loki."""

    def format(self, record: logging.LogRecord) -> str:
        """Serializa un registro de log a una línea JSON con metadatos de trazabilidad."""
        log_payload: dict[str, Any] = {
            "@timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "environment": settings.ENVIRONMENT,
            "trace_id": get_trace_id(),
            "client_ip": get_client_ip(),
            "logger": record.name,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.getMessage(),
        }

        if hasattr(record, "extra_data") and isinstance(record.extra_data, dict):
            log_payload["context"] = record.extra_data

        if record.exc_info:
            log_payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_payload, ensure_ascii=False, default=str)


def configure_logging() -> logging.Logger:
    """Inicializa el logger raíz para emitir exclusivamente JSON estructurado en stdout."""
    root_logger = logging.getLogger("gasoil_telemetry")
    root_logger.setLevel(logging.DEBUG if settings.DEBUG else logging.INFO)
    root_logger.handlers.clear()

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(StructuredJsonFormatter())
    root_logger.addHandler(stream_handler)
    root_logger.propagate = False

    return root_logger


logger = configure_logging()
