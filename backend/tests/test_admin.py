"""Pruebas de integración para endpoints administrativos (RBAC - ADMINISTRADOR)."""

from collections.abc import AsyncGenerator
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.core.security import create_asymmetric_jwt, hash_password
from app.domain.enums import OperatorType
from app.domain.models import Base, OperatorAccount
from app.infrastructure.database import get_db_session
from app.infrastructure.redis import redis_store
from app.infrastructure.storage import storage_service
from app.main import app


@pytest_asyncio.fixture()
async def admin_test_client() -> AsyncGenerator[AsyncClient, None]:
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
                username=settings.DEFAULT_ADMIN_USERNAME,
                full_name=settings.DEFAULT_ADMIN_FULL_NAME,
                role=OperatorType.ADMINISTRADOR,
                hashed_password=hash_password(settings.DEFAULT_ADMIN_PASSWORD),
                is_active=True,
            )
        )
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
        yield client

    app.dependency_overrides.clear()
    await test_engine.dispose()


@pytest.mark.asyncio
async def test_admin_rbac_and_operator_crud_management(admin_test_client: AsyncClient):
    client = admin_test_client

    # 1. Sin autenticación -> 401
    res_unauth = await client.get("/api/v1/admin/operators")
    assert res_unauth.status_code == 401

    # 2. Con rol OPERADOR_INTERNO -> 403 Forbidden
    operator_token = create_asymmetric_jwt(
        subject="operador_patio",
        full_name="Carlos Mendoza",
        role=OperatorType.OPERADOR_INTERNO.value,
        token_type="access",
    )
    client.cookies.set("gasoil_access_token", operator_token)
    res_op = await client.get("/api/v1/admin/operators")
    assert res_op.status_code == 403

    # 3. Con rol ADMINISTRADOR -> 200 OK
    admin_token = create_asymmetric_jwt(
        subject="admin_general",
        full_name="Administrador General",
        role=OperatorType.ADMINISTRADOR.value,
        token_type="access",
    )
    client.cookies.set("gasoil_access_token", admin_token)
    res_admin = await client.get("/api/v1/admin/operators")
    assert res_admin.status_code == 200
    operators = res_admin.json()
    assert len(operators) >= 2

    # 4. Registrar un nuevo chofer desde Admin -> 201 Created
    create_payload = {
        "username": "chofer_gonzalez",
        "password": "PasswordChofer#2026",
        "full_name": "Luis González",
        "role": "CHOFER",
    }
    res_create = await client.post("/api/v1/admin/operators", json=create_payload)
    assert res_create.status_code == 201
    created_chofer = res_create.json()
    assert created_chofer["username"] == "chofer_gonzalez"
    assert created_chofer["role"] == "CHOFER"
    chofer_id = created_chofer["id"]

    # 5. Actualizar datos y rol del usuario -> 200 OK
    res_update = await client.put(
        f"/api/v1/admin/operators/{chofer_id}",
        json={"full_name": "Luis Alberto González", "role": "OPERADOR_INTERNO"},
    )
    assert res_update.status_code == 200
    assert res_update.json()["full_name"] == "Luis Alberto González"
    assert res_update.json()["role"] == "OPERADOR_INTERNO"

    # 6. Desactivar / Activar cuenta -> 200 OK
    res_toggle = await client.patch(f"/api/v1/admin/operators/{chofer_id}/toggle-active")
    assert res_toggle.status_code == 200
    assert res_toggle.json()["is_active"] is False

    # 7. Eliminar cuenta -> 204 No Content
    res_delete = await client.delete(f"/api/v1/admin/operators/{chofer_id}")
    assert res_delete.status_code == 204
