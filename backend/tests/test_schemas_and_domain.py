"""Pruebas unitarias modulares para UUIDv7 Monotónico (RFC 9562), Pydantic v2, RS256 y Magic Bytes."""

from __future__ import annotations

import io
from decimal import Decimal

import jwt
import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.security import create_asymmetric_jwt, decode_asymmetric_jwt
from app.core.uuid7 import extract_timestamp_ms, uuid7
from app.domain.enums import OperatorType, TransactionType
from app.middlewares.media_validator import detect_magic_mime_type
from app.schemas.transaction import FuelTransactionCreateDTO


def test_uuid7_burst_strict_monotonic_ordering() -> None:
    """Verifica que 1,000 UUIDv7 generados en ráfaga sin espera sean estrictamente crecientes."""
    generated = [uuid7() for _ in range(1000)]

    for idx in range(len(generated)):
        assert generated[idx].version == 7

    for i in range(1, len(generated)):
        prev_u = generated[i - 1]
        curr_u = generated[i]
        assert curr_u.int > prev_u.int, f"Fallo de monotonicidad en índice {i}: {prev_u} >= {curr_u}"
        assert str(curr_u) > str(prev_u)
        assert extract_timestamp_ms(curr_u) >= extract_timestamp_ms(prev_u)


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


def test_pydantic_dto_clears_vehicle_plate_for_operador_interno() -> None:
    """Limpia `vehicle_plate` a None si el rol es `OPERADOR_INTERNO`."""
    dto = FuelTransactionCreateDTO(
        transaction_type=TransactionType.CARGA,
        operator_type=OperatorType.OPERADOR_INTERNO,
        operator_name="Supervisor Interno",
        vehicle_plate="ABC-123",
        volume_liters=Decimal("5000.00"),
        purpose=None,
        tank_final_level=Decimal("25000.00"),
        idempotency_key=uuid7(),
    )
    assert dto.vehicle_plate is None


def test_pydantic_dto_requires_purpose_for_descarga() -> None:
    """Exige `purpose` cuando `transaction_type == DESCARGA`."""
    with pytest.raises(ValidationError) as exc_info:
        FuelTransactionCreateDTO(
            transaction_type=TransactionType.DESCARGA,
            operator_type=OperatorType.OPERADOR_INTERNO,
            operator_name="Supervisor Patio",
            vehicle_plate=None,
            volume_liters=Decimal("250.50"),
            purpose="  ",
            tank_final_level=Decimal("14749.50"),
            idempotency_key=uuid7(),
        )
    assert "purpose" in str(exc_info.value)


def test_pydantic_dto_rejects_non_positive_volume() -> None:
    """Rechaza volúmenes iguales o menores a cero."""
    with pytest.raises(ValidationError):
        FuelTransactionCreateDTO(
            transaction_type=TransactionType.CARGA,
            operator_type=OperatorType.OPERADOR_INTERNO,
            operator_name="Supervisor Patio",
            vehicle_plate=None,
            volume_liters=Decimal("0.00"),
            purpose=None,
            tank_final_level=Decimal("10000.00"),
            idempotency_key=uuid7(),
        )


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


def test_rs256_asymmetric_jwt_lifecycle_and_type_check() -> None:
    """Verifica firma con clave privada RSA-2048, validación con clave pública y rechazo de tipo cruzado."""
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

    with pytest.raises(jwt.InvalidTokenError):
        decode_asymmetric_jwt(token, expected_type="refresh")


def test_magic_bytes_mime_detection_all_formats() -> None:
    """Valida que el detector de Magic Bytes identifique JPEG, PNG y WebP reales y rechace binarios falsos."""
    for fmt, expected_mime in (
        ("WEBP", "image/webp"),
        ("PNG", "image/png"),
        ("JPEG", "image/jpeg"),
    ):
        buf = io.BytesIO()
        img = Image.new("RGB", (24, 24), color=(20, 120, 220))
        img.save(buf, format=fmt)
        assert detect_magic_mime_type(buf.getvalue()) == expected_mime

    assert detect_magic_mime_type(b"PLAIN_TEXT_DATA_NOT_AN_IMAGE_123456") is None
