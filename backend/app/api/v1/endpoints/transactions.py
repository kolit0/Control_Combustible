"""Endpoints de Transacciones Volumétricas de Gasoil (`POST` y `GET` con Cursor Pagination)."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Optional
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import ValidationError

from app.api.deps import TransactionServiceDep, get_current_operator
from app.core.logging import get_trace_id
from app.domain.enums import OperatorType, TransactionType
from app.infrastructure.storage import storage_service
from app.middlewares.media_validator import (
    detect_magic_mime_type,
    validate_and_read_evidence_image,
)
from app.schemas.auth import OperatorProfileDTO
from app.schemas.transaction import (
    CursorPaginatedTransactionsDTO,
    FuelTransactionCreateDTO,
    FuelTransactionResponseDTO,
)

router = APIRouter(prefix="/transactions", tags=["Transacciones de Gasoil"])


@router.post(
    "",
    response_model=FuelTransactionResponseDTO,
    status_code=status.HTTP_201_CREATED,
    summary="Registra una transacción de CARGA o DESCARGA con evidencia fotográfica (Multipart Form-Data)",
    description=(
        "Recibe `multipart/form-data` con un JSON estructurado (`payload`) o campos individuales "
        "junto al archivo binario de evidencia (`evidence_photo`). Exige autenticación previa y cabecera `X-Idempotency-Key` (UUID)."
    ),
)
async def create_fuel_transaction(
    response: Response,
    service: TransactionServiceDep,
    current_operator: Annotated[OperatorProfileDTO, Depends(get_current_operator)],
    x_idempotency_key: Annotated[
        UUID,
        Header(
            alias="X-Idempotency-Key",
            description="UUID único de idempotencia generado por el PWA para evitar duplicados en reintentos.",
        ),
    ],
    evidence_photo: Annotated[
        UploadFile,
        File(
            description="Archivo de imagen (image/jpeg, image/png, image/webp) con tamaño máximo de 5MB."
        ),
    ],
    payload: Annotated[
        Optional[str],
        Form(
            description=(
                "JSON estructurado opcional con los campos de FuelTransactionCreateDTO. "
                "Si no se envía `payload`, se leen los campos individuales del form-data."
            ),
        ),
    ] = None,
    transaction_type: Annotated[Optional[TransactionType], Form()] = None,
    operator_type: Annotated[Optional[OperatorType], Form()] = None,
    operator_name: Annotated[Optional[str], Form()] = None,
    vehicle_plate: Annotated[Optional[str], Form()] = None,
    volume_liters: Annotated[Optional[Decimal], Form()] = None,
    purpose: Annotated[Optional[str], Form()] = None,
    tank_final_level: Annotated[Optional[Decimal], Form()] = None,
    client_timestamp: Annotated[Optional[datetime], Form()] = None,
) -> FuelTransactionResponseDTO:
    """Procesa, valida con Pydantic v2, convierte a WebP en S3 y persiste en PostgreSQL."""
    # 1. Validar MIME type estricto, firma binaria (Magic Bytes) y tamaño <= 5MB
    validated_image_bytes = await validate_and_read_evidence_image(evidence_photo)

    # 2. Construir diccionario de entrada desde JSON `payload` o campos form-data individuales
    raw_dto_dict: dict[str, Any]
    if payload is not None and payload.strip():
        try:
            parsed_json = json.loads(payload)
            if not isinstance(parsed_json, dict):
                raise ValueError("El campo 'payload' debe ser un objeto JSON válido.")
            raw_dto_dict = parsed_json
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "INVALID_JSON_PAYLOAD",
                    "message": f"Error al decodificar el JSON estructurado en 'payload': {exc}",
                    "trace_id": get_trace_id(),
                },
            ) from exc
    else:
        raw_dto_dict = {
            "transaction_type": transaction_type,
            "operator_type": operator_type,
            "operator_name": operator_name,
            "vehicle_plate": vehicle_plate,
            "volume_liters": volume_liters,
            "purpose": purpose,
            "tank_final_level": tank_final_level,
            "client_timestamp": client_timestamp,
        }

    # Sincronizar `idempotency_key` con el header obligatorio `X-Idempotency-Key`
    raw_dto_dict["idempotency_key"] = x_idempotency_key

    # 3. Validación estricta mediante el DTO de Pydantic v2
    try:
        dto = FuelTransactionCreateDTO.model_validate(raw_dto_dict)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "DOMAIN_VALIDATION_ERROR",
                "message": "Los datos de la transacción no cumplen las reglas de validación de dominio.",
                "details": exc.errors(include_url=False),
                "trace_id": get_trace_id(),
            },
        ) from exc

    # 4. Ejecutar servicio de aplicación (Idempotencia SQL + S3 SHA-256 WebP + ACID Commit)
    tx_dto, is_duplicate = await service.register_transaction(
        dto=dto,
        validated_image_bytes=validated_image_bytes,
        created_by_account_id=current_operator.id,
    )

    if is_duplicate:
        response.status_code = status.HTTP_200_OK

    return tx_dto


@router.get(
    "",
    response_model=CursorPaginatedTransactionsDTO,
    status_code=status.HTTP_200_OK,
    summary="Retorna historial paginado mediante Cursor (Keyset Pagination) con filtros",
)
async def list_fuel_transactions(
    service: TransactionServiceDep,
    _: Annotated[OperatorProfileDTO, Depends(get_current_operator)],
    cursor: Annotated[
        Optional[str],
        Query(description="Cursor opaco en Base64 devuelto en `next_cursor` de la página previa."),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Cantidad máxima de registros a retornar por página."),
    ] = 20,
    date_from: Annotated[
        Optional[datetime],
        Query(description="Filtro de fecha/hora inicial en formato ISO-8601 UTC."),
    ] = None,
    date_to: Annotated[
        Optional[datetime],
        Query(description="Filtro de fecha/hora final en formato ISO-8601 UTC."),
    ] = None,
    transaction_type: Annotated[
        Optional[TransactionType],
        Query(description="Filtrar por tipo de movimiento: 'CARGA' o 'DESCARGA'."),
    ] = None,
    operator_type: Annotated[
        Optional[OperatorType],
        Query(description="Filtrar por rol de operador: 'OPERADOR_INTERNO' o 'CHOFER'."),
    ] = None,
    operator_name: Annotated[
        Optional[str],
        Query(max_length=100, description="Búsqueda parcial insensible a mayúsculas por nombre de operador."),
    ] = None,
) -> CursorPaginatedTransactionsDTO:
    """Consulta paginada por cursor con índices B-Tree sobre fecha, tipo y operador."""
    return await service.list_transactions(
        limit=limit,
        cursor=cursor,
        date_from=date_from,
        date_to=date_to,
        transaction_type=transaction_type,
        operator_type=operator_type,
        operator_name=operator_name,
    )


@router.get(
    "/evidence/{file_path:path}",
    summary="Entrega la evidencia fotográfica WebP directamente desde MinIO S3 o contingencia local",
)
async def get_evidence_image(file_path: str) -> Response:
    """Sirve la imagen de evidencia fotográfica con cabeceras de caché HTTP para el frontend."""
    clean_path = file_path.replace("\\", "/").lstrip("/")
    if clean_path.startswith("gasoil-evidence-bucket/"):
        clean_path = clean_path.split("gasoil-evidence-bucket/", 1)[1]

    image_bytes = await storage_service.get_evidence_bytes(clean_path)
    if not image_bytes:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "EVIDENCE_NOT_FOUND",
                "message": f"No se encontró la evidencia fotográfica: {clean_path}",
                "trace_id": get_trace_id(),
            },
        )

    detected_mime = detect_magic_mime_type(image_bytes) or "image/webp"

    return Response(
        content=image_bytes,
        media_type=detected_mime,
        headers={
            "Cache-Control": "public, max-age=86400, immutable",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Access-Control-Allow-Origin": "*",
            "Content-Disposition": f'inline; filename="{clean_path.split("/")[-1]}"',
        },
    )
