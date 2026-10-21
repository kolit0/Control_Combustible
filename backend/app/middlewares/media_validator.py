"""Middleware e Interceptor de Validación Estricta de Archivos Multimedia (Fase 2).

Reglas aplicadas:
1. Intercepta el payload en middleware verificando que `Content-Length` no supere 5MB.
2. Valida de forma estricta el MIME type permitido: exclusivamente `image/jpeg`,
   `image/png` o `image/webp`.
3. Inspecciona los Magic Bytes binarios del archivo para impedir archivos maliciosos
   renombrados con extensión de imagen.
"""

from __future__ import annotations

from typing import Callable

from fastapi import HTTPException, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.logging import get_trace_id, logger

ALLOWED_IMAGE_MIME_TYPES: frozenset[str] = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
    }
)


def detect_magic_mime_type(file_bytes: bytes) -> str | None:
    """Inspecciona la firma binaria (Magic Bytes) para confirmar el formato real."""
    if len(file_bytes) < 12:
        return None
    if file_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP":
        return "image/webp"
    return None


class PayloadSizeGuardMiddleware(BaseHTTPMiddleware):
    """Middleware que intercepta y rechaza payloads superiores a 5MB antes de procesarlos."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        content_length_header = request.headers.get("content-length")
        if content_length_header is not None:
            try:
                content_length = int(content_length_header)
                # Se otorga un margen de 64KB para los encabezados multipart/form-data alrededor del archivo de 5MB
                max_envelope_bytes = settings.MAX_UPLOAD_SIZE_BYTES + (64 * 1024)
                if content_length > max_envelope_bytes:
                    logger.warning(
                        "Payload rechazado por superar el límite máximo de 5MB.",
                        extra={
                            "extra_data": {
                                "content_length": content_length,
                                "max_allowed": settings.MAX_UPLOAD_SIZE_BYTES,
                            }
                        },
                    )
                    return JSONResponse(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        content={
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": "El tamaño del archivo supera el límite estricto de 5MB.",
                            "trace_id": get_trace_id(),
                        },
                        headers={"X-Trace-ID": get_trace_id()},
                    )
            except ValueError:
                pass

        return await call_next(request)


async def validate_and_read_evidence_image(evidence_file: UploadFile) -> bytes:
    """Valida el MIME type declarado, tamaño exacto (<= 5MB) y Magic Bytes de la foto.

    Args:
        evidence_file: Archivo binario recibido en `multipart/form-data`.

    Returns:
        bytes: Contenido binario verificado de la imagen.

    Raises:
        HTTPException: 415 si el MIME type o Magic Bytes no son JPEG/PNG/WebP;
                       413 si excede 5MB; 400 si está vacío.
    """
    declared_mime = (evidence_file.content_type or "").lower().strip()
    if declared_mime not in ALLOWED_IMAGE_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={
                "code": "UNSUPPORTED_MEDIA_TYPE",
                "message": (
                    f"Tipo MIME '{declared_mime}' no permitido. "
                    f"Solo se aceptan: {', '.join(sorted(ALLOWED_IMAGE_MIME_TYPES))}."
                ),
                "trace_id": get_trace_id(),
            },
        )

    raw_bytes = await evidence_file.read(settings.MAX_UPLOAD_SIZE_BYTES + 1)

    if len(raw_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "EMPTY_EVIDENCE_FILE",
                "message": "El archivo de evidencia fotográfica está vacío.",
                "trace_id": get_trace_id(),
            },
        )

    if len(raw_bytes) > settings.MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "code": "PAYLOAD_TOO_LARGE",
                "message": "La imagen de evidencia supera el límite máximo permitido de 5MB.",
                "trace_id": get_trace_id(),
            },
        )

    detected_mime = detect_magic_mime_type(raw_bytes)
    if detected_mime not in ALLOWED_IMAGE_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={
                "code": "INVALID_IMAGE_SIGNATURE",
                "message": "La firma binaria del archivo no corresponde a una imagen JPEG, PNG o WebP válida.",
                "trace_id": get_trace_id(),
            },
        )

    return raw_bytes
