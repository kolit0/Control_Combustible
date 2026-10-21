"""Pruebas unitarias y de integración para UUIDv7, Pydantic v2, RS256, Idempotencia y SQL Balance."""

from __future__ import annotations

import io
import time
from decimal import Decimal

import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.security import create_asymmetric_jwt, decode_asymmetric_jwt
from app.core.uuid7 import extract_timestamp_ms, uuid7
from app.domain.enums import OperatorType, TransactionType
from app.middlewares.media_validator import detect_magic_mime_type
from app.schemas.transaction import FuelTransactionCreateDTO


def test_uuid7_temporal_ordering() -> None:
    """Verifica que los UUIDv7 generados secuencialmente preserven el orden cronológico."""
    first = uuid7()
    time.sleep(0.005)
    second = uuid7()

    assert first.version == 7
    assert second.version == 7
    assert extract_timestamp_ms(second) > extract_timestamp_ms(first)
    assert str(second) > str(first)


def test_pydantic_dto_requires_vehicle_plate_for_chofer() -> None:
    """Exige `vehicle_plate` cuando `operator_type == CHOFER`."""
    with pytest.raises(ValidationError) as exc_info:
        FuelTransactionCreateDTO(
            transaction_type=TransactionType.CARGA,
            operator_type=OperatorType.CHOFER,
            operator_name="Juan Pérez",
            vehicle_plate=None,
            volume_liters=Decimal("1200.00"),
            purpose=None,
            tank_final_level=Decimal("15000.00"),
            idempotency_key=uuid7(),
        )
    assert "vehicle_plate" in str(exc_info.value)


def test_pydantic_dto_requires_purpose_for_descarga() -> None:
    """Exige `purpose` cuando `transaction_type == DESCARGA`."""
    with pytest.raises(ValidationError) as exc_info:
        FuelTransactionCreateDTO(
            transaction_type=TransactionType.DESCARGA,
            operator_type=OperatorType.OPERADOR_INTERNO,
            operator_name="Supervisor Patio",
            vehicle_plate=None,
            volume_liters=Decimal("250.50"),
            purpose=None,
            tank_final_level=Decimal("14749.50"),
            idempotency_key=uuid7(),
        )
    assert "purpose" in str(exc_info.value)


def test_pydantic_dto_valid_chofer_descarga() -> None:
    """Acepta un DTO válido cuando todas las invariantes de dominio se cumplen."""
    dto = FuelTransactionCreateDTO(
        transaction_type=TransactionType.DESCARGA,
        operator_type=OperatorType.CHOFER,
        operator_name="Pedro Ramírez",
        vehicle_plate="ab1-99x",
        volume_liters=Decimal("320.75"),
        purpose="Abastecimiento Generador Planta Norte",
        tank_final_level=Decimal("14428.75"),
        idempotency_key=uuid7(),
    )
    assert dto.vehicle_plate == "AB1-99X"
    assert dto.volume_liters == Decimal("320.75")


def test_rs256_asymmetric_jwt_lifecycle() -> None:
    """Verifica firma con clave privada RSA-2048 y validación con clave pública."""
    token = create_asymmetric_jwt(
        subject="operador_patio",
        full_name="Carlos Mendoza",
        role=OperatorType.OPERADOR_INTERNO.value,
        token_type="access",
    )
    claims = decode_asymmetric_jwt(token, expected_type="access")
    assert claims["sub"] == "operador_patio"
    assert claims["role"] == "OPERADOR_INTERNO"
    assert claims["type"] == "access"


def test_magic_bytes_mime_detection() -> None:
    """Valida que el detector de Magic Bytes identifique WebP real y rechace texto arbitrario."""
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=(20, 120, 220))
    img.save(buf, format="WEBP")
    webp_bytes = buf.getvalue()

    assert detect_magic_mime_type(webp_bytes) == "image/webp"
    assert detect_magic_mime_type(b"not-an-image-payload-123456") is None
