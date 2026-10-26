"""Gestión asíncrona de base de datos con SQLAlchemy 2.0 y propagación de Trace ID.

Incluye instrumentación de eventos SQL para inyectar el Correlation ID (`trace_id`)
en los logs estructurados y conmutación automática de contingencia a SQLite local
si PostgreSQL 15+ no está disponible en entornos de desarrollo aislados.
"""

from __future__ import annotations

import time
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.core.logging import get_trace_id, logger
from app.core.security import hash_password
from app.domain.enums import OperatorType
from app.domain.models import Base, OperatorAccount

BACKEND_ROOT_DIR = Path(__file__).resolve().parents[2]


def build_async_engine(db_url: str) -> AsyncEngine:
    """Construye un AsyncEngine con parámetros optimizados según el dialecto."""
    kwargs: dict[str, Any] = {"echo": False, "future": True}
    if not db_url.startswith("sqlite"):
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 20
        kwargs["max_overflow"] = 10
    return create_async_engine(db_url, **kwargs)


engine: AsyncEngine = build_async_engine(settings.DATABASE_URL)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


def _attach_engine_listeners(target_engine: AsyncEngine) -> None:
    @event.listens_for(target_engine.sync_engine, "before_cursor_execute", retval=True)
    def _before_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> tuple[str, Any]:
        conn.info.setdefault("query_start_time", []).append(time.perf_counter())
        trace_id = get_trace_id()
        annotated_statement = f"/* trace_id={trace_id} */ {statement}"
        return annotated_statement, parameters

    @event.listens_for(target_engine.sync_engine, "after_cursor_execute")
    def _after_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        start_times = conn.info.get("query_start_time", [])
        elapsed_ms = (
            round((time.perf_counter() - start_times.pop(-1)) * 1000, 2)
            if start_times
            else 0.0
        )
        logger.debug(
            "SQL query executed",
            extra={
                "extra_data": {
                    "trace_id": get_trace_id(),
                    "duration_ms": elapsed_ms,
                    "rowcount": getattr(cursor, "rowcount", -1),
                    "statement_preview": statement[:180],
                }
            },
        )


_attach_engine_listeners(engine)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Proveedor de dependencias FastAPI para sesiones transaccionales ACID."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def _migrate_sqlite_enum_constraints_if_needed(target_engine: AsyncEngine) -> None:
    """Actualiza tablas SQLite heredadas si la restricción CHECK no incluía el rol ADMINISTRADOR."""
    async with target_engine.begin() as conn:
        res = await conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='operator_accounts'")
        )
        ddl = res.scalar_one_or_none()
        if ddl and "ADMINISTRADOR" not in ddl:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, username, full_name, role, hashed_password, is_active, created_at FROM operator_accounts"
                    )
                )
            ).mappings().all()
            await conn.execute(text("DROP TABLE operator_accounts"))
            await conn.run_sync(Base.metadata.create_all)
            for row in rows:
                await conn.execute(
                    text(
                        "INSERT INTO operator_accounts (id, username, full_name, role, hashed_password, is_active, created_at) "
                        "VALUES (:id, :username, :full_name, :role, :hashed_password, :is_active, :created_at)"
                    ),
                    dict(row),
                )

        res_tx = await conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='fuel_transactions'")
        )
        ddl_tx = res_tx.scalar_one_or_none()
        if ddl_tx and "ADMINISTRADOR" not in ddl_tx:
            tx_rows = (
                await conn.execute(
                    text(
                        "SELECT id, timestamp, transaction_type, operator_type, operator_name, "
                        "vehicle_plate, volume_liters, purpose, tank_final_level, evidence_photo_url, evidence_sha256, "
                        "idempotency_key, created_by_account_id, trace_id FROM fuel_transactions"
                    )
                )
            ).mappings().all()
            await conn.execute(text("DROP TABLE fuel_transactions"))
            await conn.run_sync(Base.metadata.create_all)
            for row in tx_rows:
                await conn.execute(
                    text(
                        "INSERT INTO fuel_transactions (id, timestamp, transaction_type, operator_type, operator_name, "
                        "vehicle_plate, volume_liters, purpose, tank_final_level, evidence_photo_url, evidence_sha256, "
                        "idempotency_key, created_by_account_id, trace_id) "
                        "VALUES (:id, :timestamp, :transaction_type, :operator_type, :operator_name, "
                        ":vehicle_plate, :volume_liters, :purpose, :tank_final_level, :evidence_photo_url, :evidence_sha256, "
                        ":idempotency_key, :created_by_account_id, :trace_id)"
                    ),
                    dict(row),
                )


async def init_database_and_seed() -> None:
    """Inicializa tablas (si no existen) y asegura las cuentas iniciales de administrador y operador.

    Si PostgreSQL no responde o hay conflicto de credenciales en desarrollo local,
    conmuta automáticamente a SQLite (`sqlite+aiosqlite:///.../gasoil_local.db`).
    """
    global engine, AsyncSessionLocal

    try:
        if not str(engine.url).startswith("sqlite"):
            try:
                async with engine.begin() as conn:
                    await conn.execute(
                        text("ALTER TYPE operator_type_enum ADD VALUE IF NOT EXISTS 'ADMINISTRADOR';")
                    )
                    await conn.execute(
                        text(
                            "ALTER TABLE fuel_transactions DROP CONSTRAINT IF EXISTS ck_fuel_transactions_vehicle_plate_required;"
                        )
                    )
                    await conn.execute(
                        text(
                            "ALTER TABLE fuel_transactions ADD CONSTRAINT ck_fuel_transactions_vehicle_plate_required "
                            "CHECK (operator_type != 'CHOFER' OR (vehicle_plate IS NOT NULL AND length(trim(vehicle_plate)) > 0));"
                        )
                    )
            except Exception:
                pass
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        if str(engine.url).startswith("sqlite"):
            await _migrate_sqlite_enum_constraints_if_needed(engine)
    except Exception as exc:
        logger.warning(
            "PostgreSQL no disponible o rechazó conexión; activando SQLite local de contingencia.",
            extra={"extra_data": {"reason": str(exc)}},
        )
        sqlite_db_path = (BACKEND_ROOT_DIR / "gasoil_local.db").as_posix()
        engine = build_async_engine(f"sqlite+aiosqlite:///{sqlite_db_path}")
        _attach_engine_listeners(engine)
        AsyncSessionLocal = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await _migrate_sqlite_enum_constraints_if_needed(engine)

    async with AsyncSessionLocal() as session:
        # 1. Asegurar cuenta del Administrador General
        stmt_admin = select(OperatorAccount).where(
            OperatorAccount.username == settings.DEFAULT_ADMIN_USERNAME
        )
        res_admin = await session.execute(stmt_admin)
        existing_admin = res_admin.scalar_one_or_none()

        if existing_admin is None:
            admin_account = OperatorAccount(
                username=settings.DEFAULT_ADMIN_USERNAME,
                full_name=settings.DEFAULT_ADMIN_FULL_NAME,
                role=OperatorType.ADMINISTRADOR,
                hashed_password=hash_password(settings.DEFAULT_ADMIN_PASSWORD),
                is_active=True,
            )
            session.add(admin_account)
            await session.commit()
            logger.info(
                "Cuenta de administrador general aprovisionada en base de datos.",
                extra={
                    "extra_data": {
                        "username": settings.DEFAULT_ADMIN_USERNAME,
                        "role": OperatorType.ADMINISTRADOR.value,
                    }
                },
            )

        # 2. Asegurar cuenta de Operador de Patio
        stmt = select(OperatorAccount).where(
            OperatorAccount.username == settings.DEFAULT_OPERATOR_USERNAME
        )
        result = await session.execute(stmt)
        existing_operator = result.scalar_one_or_none()

        if existing_operator is None:
            default_account = OperatorAccount(
                username=settings.DEFAULT_OPERATOR_USERNAME,
                full_name=settings.DEFAULT_OPERATOR_FULL_NAME,
                role=OperatorType.OPERADOR_INTERNO,
                hashed_password=hash_password(settings.DEFAULT_OPERATOR_PASSWORD),
                is_active=True,
            )
            session.add(default_account)
            await session.commit()
            logger.info(
                "Cuenta de operador por defecto aprovisionada en base de datos.",
                extra={
                    "extra_data": {
                        "username": settings.DEFAULT_OPERATOR_USERNAME,
                        "role": OperatorType.OPERADOR_INTERNO.value,
                    }
                },
            )

