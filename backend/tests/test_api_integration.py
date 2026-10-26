"""Pruebas de Integración End-to-End del Backend (Auth RS256, Idempotencia, Cálculo Automático, Cursor Pagination y Balance SQL)."""

from __future__ import annotations

import io
import json
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.core.security import create_asymmetric_jwt, hash_password
from app.core.uuid7 import uuid7
from app.domain.enums import OperatorType
from app.domain.models import Base, OperatorAccount
from app.infrastructure.database import get_db_session
from app.infrastructure.redis import redis_store
from app.infrastructure.storage import storage_service
from app.main import app


def _make_sample_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (64, 64), color=(227, 27, 35))
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest_asyncio.fixture()
async def test_client() -> AsyncGenerator[AsyncClient, None]:
    """Configura una base de datos SQLite en memoria y almacén Redis/S3 local aislados para cada test."""
    redis_store.enable_memory_only_mode(True)
    redis_store.clear_memory_store()
    storage_service.enable_local_fallback_mode(True)

    test_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
        future=True,
    )
    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestSessionLocal() as session:
        session.add(
            OperatorAccount(
                username=settings.DEFAULT_OPERATOR_USERNAME,
                full_name=settings.DEFAULT_OPERATOR_FULL_NAME,
                role=OperatorType.OPERADOR_INTERNO,
                hashed_password=hash_password(settings.DEFAULT_OPERATOR_PASSWORD),
                is_active=True,
            )
        )
        await session.commit()

    async def _override_get_db_session() -> AsyncGenerator[AsyncSession, None]:
        async with TestSessionLocal() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_get_db_session

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Inyectar cookie de sesión autenticada por defecto para las pruebas operativas
        default_token = create_asymmetric_jwt(
            subject=settings.DEFAULT_OPERATOR_USERNAME,
            full_name=settings.DEFAULT_OPERATOR_FULL_NAME,
            role=OperatorType.OPERADOR_INTERNO.value,
            token_type="access",
        )
        client.cookies.set("gasoil_access_token", default_token)
        yield client

    app.dependency_overrides.clear()
    await test_engine.dispose()


@pytest.mark.asyncio
async def test_unauthenticated_requests_are_blocked(
    test_client: AsyncClient,
) -> None:
    """Verifica que no se pueda acceder a transacciones ni balance sin iniciar sesión primero."""
    test_client.cookies.clear()

    res_list = await test_client.get("/api/v1/transactions")
    assert res_list.status_code == 401

    res_bal = await test_client.get("/api/v1/analytics/balance")
    assert res_bal.status_code == 401

    res_post = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": str(uuid7())},
        data={"payload": json.dumps({"transaction_type": "CARGA"})},
        files={"evidence_photo": ("ev.png", _make_sample_png_bytes(), "image/png")},
    )
    assert res_post.status_code == 401


@pytest.mark.asyncio
async def test_auth_login_silent_refresh_and_jti_revocation(
    test_client: AsyncClient,
) -> None:
    """Verifica Login RS256 en cookies HttpOnly, Silent Refresh y bloqueo de Replay del Refresh Token."""
    test_client.cookies.clear()
    login_resp = await test_client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.DEFAULT_OPERATOR_USERNAME,
            "password": settings.DEFAULT_OPERATOR_PASSWORD,
        },
        headers={"X-Trace-ID": str(uuid7())},
    )
    assert login_resp.status_code == 200
    assert "gasoil_access_token" in login_resp.cookies
    assert "gasoil_refresh_token" in login_resp.cookies
    old_refresh_token = login_resp.cookies.get("gasoil_refresh_token")
    assert old_refresh_token is not None

    # Consultar perfil autenticado (/api/v1/auth/me)
    me_resp = await test_client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["username"] == settings.DEFAULT_OPERATOR_USERNAME

    # Ejecutar Silent Refresh (/api/v1/auth/refresh)
    refresh_resp = await test_client.post("/api/v1/auth/refresh")
    assert refresh_resp.status_code == 200

    # Intentar reutilizar el Refresh Token antiguo ya rotado -> debe ser rechazado (401 REFRESH_TOKEN_REVOKED)
    test_client.cookies.set("gasoil_refresh_token", old_refresh_token)
    replay_resp = await test_client.post("/api/v1/auth/refresh")
    assert replay_resp.status_code == 401
    assert replay_resp.json()["detail"]["code"] == "REFRESH_TOKEN_REVOKED"


@pytest.mark.asyncio
async def test_transaction_creation_auto_tank_calc_evidence_and_sql_balance(
    test_client: AsyncClient,
) -> None:
    """Verifica cálculo automático de suma/resta en tanque, descarga de imagen de evidencia y balance."""
    png_bytes = _make_sample_png_bytes()
    idem_key_1 = str(uuid7())

    # 1. Crear transacción de CARGA (5,000.00 L) sin enviar tank_final_level -> Suma automática (5000.00 L)
    payload_carga = {
        "transaction_type": "CARGA",
        "operator_type": "OPERADOR_INTERNO",
        "operator_name": "Carlos Mendoza",
        "vehicle_plate": None,
        "volume_liters": "5000.00",
        "purpose": None,
        "tank_final_level": None,
    }
    resp_1 = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": idem_key_1, "X-Trace-ID": str(uuid7())},
        data={"payload": json.dumps(payload_carga)},
        files={"evidence_photo": ("medidor.png", png_bytes, "image/png")},
    )
    assert resp_1.status_code == 201
    assert resp_1.headers["X-Idempotency-Replayed"] == "false"
    body_1 = resp_1.json()
    assert body_1["tank_final_level"] == 5000.0
    assert body_1["evidence_photo_url"].endswith(".webp")
    assert len(body_1["evidence_sha256"]) == 64

    # Verificar que la imagen de evidencia se puede visualizar correctamente desde /api/v1/evidence/...
    object_key = body_1["evidence_photo_url"].split("/gasoil-evidence-bucket/")[1]
    ev_resp = await test_client.get(f"/api/v1/evidence/{object_key}")
    assert ev_resp.status_code == 200
    assert ev_resp.headers["content-type"] == "image/webp"
    assert ev_resp.headers["cross-origin-resource-policy"] == "cross-origin"
    assert len(ev_resp.content) > 20

    # 2. Reenviar la misma petición con el mismo X-Idempotency-Key -> Idempotency Replay desde Redis
    resp_replay = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": idem_key_1},
        data={"payload": json.dumps(payload_carga)},
        files={"evidence_photo": ("medidor.png", png_bytes, "image/png")},
    )
    assert resp_replay.status_code == 201
    assert resp_replay.headers["X-Idempotency-Replayed"] == "true"
    assert resp_replay.json()["id"] == body_1["id"]

    # 3. Crear dos transacciones de DESCARGA por CHOFER (450.50 L y 549.50 L) sin tank_final_level -> Resta automática
    idem_key_2 = str(uuid7())
    payload_descarga_1 = {
        "transaction_type": "DESCARGA",
        "operator_type": "CHOFER",
        "operator_name": "Roberto Gómez",
        "vehicle_plate": "a89-bc1g",
        "volume_liters": "450.50",
        "purpose": "Ruta Logística Centro #14",
        "tank_final_level": None,
    }
    resp_2 = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": idem_key_2},
        data={"payload": json.dumps(payload_descarga_1)},
        files={"evidence_photo": ("evidencia2.png", png_bytes, "image/png")},
    )
    assert resp_2.status_code == 201
    assert resp_2.json()["tank_final_level"] == 4549.5

    idem_key_3 = str(uuid7())
    payload_descarga_2 = {
        "transaction_type": "DESCARGA",
        "operator_type": "CHOFER",
        "operator_name": "Luis Herrera",
        "vehicle_plate": "X10-ZZ9",
        "volume_liters": "549.50",
        "purpose": "Planta Eléctrica Respaldo Sur",
        "tank_final_level": None,
    }
    resp_3 = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": idem_key_3},
        data={"payload": json.dumps(payload_descarga_2)},
        files={"evidence_photo": ("evidencia3.png", png_bytes, "image/png")},
    )
    assert resp_3.status_code == 201
    assert resp_3.json()["tank_final_level"] == 4000.0

    # 4. Probar Paginación basada en Cursor (limit=2)
    page_1_resp = await test_client.get("/api/v1/transactions?limit=2")
    assert page_1_resp.status_code == 200
    page_1 = page_1_resp.json()
    assert len(page_1["items"]) == 2
    assert page_1["has_more"] is True
    assert page_1["next_cursor"] is not None

    page_2_resp = await test_client.get(
        f"/api/v1/transactions?limit=2&cursor={page_1['next_cursor']}"
    )
    assert page_2_resp.status_code == 200
    page_2 = page_2_resp.json()
    assert len(page_2["items"]) == 1
    assert page_2["has_more"] is False
    assert page_2["items"][0]["id"] == body_1["id"]

    # 5. Probar Analítica de Balance Volumétrico en Tiempo Real (`SUM(CASE...)`)
    balance_resp = await test_client.get("/api/v1/analytics/balance")
    assert balance_resp.status_code == 200
    balance = balance_resp.json()
    assert balance["total_loaded_liters"] == 5000.0
    assert balance["total_discharged_liters"] == 1000.0
    assert balance["theoretical_balance_liters"] == 4000.0
    assert balance["last_reported_tank_level_liters"] == 4000.0
    assert balance["discrepancy_liters"] == 0.0
    assert balance["total_transactions_count"] == 3
    assert balance["load_transactions_count"] == 1
    assert balance["discharge_transactions_count"] == 2


@pytest.mark.asyncio
async def test_in_flight_idempotency_lock_returns_409_conflict(
    test_client: AsyncClient,
) -> None:
    """Verifica que si existe un lock activo en vuelo (`idempotency:lock:<uuid>`), retorne 409 Conflict."""
    locked_uuid = str(uuid7())
    await redis_store.set_nx_ex(f"idempotency:lock:{locked_uuid}", 60, "active-trace")

    png_bytes = _make_sample_png_bytes()
    payload = {
        "transaction_type": "CARGA",
        "operator_type": "OPERADOR_INTERNO",
        "operator_name": "Carlos Mendoza",
        "volume_liters": "100.00",
    }
    resp = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": locked_uuid},
        data={"payload": json.dumps(payload)},
        files={"evidence_photo": ("ev.png", png_bytes, "image/png")},
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "IDEMPOTENCY_REQUEST_IN_FLIGHT"


@pytest.mark.asyncio
async def test_rejects_disguised_non_image_file_and_rate_limiting(
    test_client: AsyncClient,
) -> None:
    """Verifica rechazo 415 de archivos no-imagen renombrados como .webp y bloqueo 429 al superar Rate Limit."""
    payload = {
        "transaction_type": "CARGA",
        "operator_type": "OPERADOR_INTERNO",
        "operator_name": "Carlos Mendoza",
        "volume_liters": "100.00",
    }
    resp = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": str(uuid7())},
        data={"payload": json.dumps(payload)},
        files={
            "evidence_photo": (
                "fake_image.webp",
                b"PLAIN_TEXT_CONTENT_WITH_FAKE_WEBP_EXTENSION_123456",
                "image/webp",
            )
        },
    )
    assert resp.status_code == 415
    assert "X-RateLimit-Limit" in resp.headers
    assert "X-Trace-ID" in resp.headers

    # Simular que la IP alcanzó el tope de 30 req/min en Redis
    await redis_store.setex("ratelimit:transactions:127.0.0.1", 60, "30")
    resp_429 = await test_client.get("/api/v1/transactions")
    assert resp_429.status_code == 429
    assert resp_429.json()["code"] == "RATE_LIMIT_EXCEEDED"


@pytest.mark.asyncio
async def test_filters_and_invalid_cursor_handling(
    test_client: AsyncClient,
) -> None:
    """Verifica filtros por tipo/operador, campos form-data individuales y rechazo 400 de cursor corrupto."""
    png_bytes = _make_sample_png_bytes()

    # Envío usando campos form-data individuales (sin JSON `payload`)
    resp_form = await test_client.post(
        "/api/v1/transactions",
        headers={"X-Idempotency-Key": str(uuid7())},
        data={
            "transaction_type": "DESCARGA",
            "operator_type": "CHOFER",
            "operator_name": "Marcos Villalba",
            "vehicle_plate": "TRK-778",
            "volume_liters": "180.25",
            "purpose": "Recarga Retroexcavadora Sector B",
        },
        files={"evidence_photo": ("camion.png", png_bytes, "image/png")},
    )
    assert resp_form.status_code == 201
    assert resp_form.json()["vehicle_plate"] == "TRK-778"

    # Filtrado por operator_name y transaction_type
    filtered_resp = await test_client.get(
        "/api/v1/transactions?transaction_type=DESCARGA&operator_type=CHOFER&operator_name=Villalba"
    )
    assert filtered_resp.status_code == 200
    items = filtered_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["operator_name"] == "Marcos Villalba"

    # Cursor inválido -> 400 Bad Request
    bad_cursor_resp = await test_client.get(
        "/api/v1/transactions?cursor=cursor_corrupto_no_base64"
    )
    assert bad_cursor_resp.status_code == 400
    assert bad_cursor_resp.json()["detail"]["code"] == "INVALID_PAGINATION_CURSOR"


@pytest.mark.asyncio
async def test_payload_size_guard_rejects_over_5mb(
    test_client: AsyncClient,
) -> None:
    """Verifica que el middleware PayloadSizeGuardMiddleware rechace peticiones > 5MB con HTTP 413."""
    resp_413 = await test_client.post(
        "/api/v1/transactions",
        headers={
            "X-Idempotency-Key": str(uuid7()),
            "Content-Length": str(6 * 1024 * 1024),
        },
        content=b"x",
    )
    assert resp_413.status_code == 413
    assert resp_413.json()["code"] == "PAYLOAD_TOO_LARGE"
