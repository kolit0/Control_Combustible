"""Capa Unificada de Base de Datos para Control de Combustible (cPanel Ready).

Inspirada directamente en `grupo_nouma/api/db.py` y optimizada para LiteSpeed / Passenger:
- Conexiones cortas por peticion (`with DBConnection() as db:`), cerradas de inmediato
  al finalizar cada respuesta HTTP: CERO sockets colgados tras inactividad, CERO hilos
  en segundo plano y 100% inmune a `os.fork()` y `SIGTERM` (signal 15) de LiteSpeed.
- Soporta 3 motores configurables mediante `DB_ENGINE`:
    1. `postgresql` -> PostgreSQL de cPanel (`pg8000` puro en Python o `psycopg2`).
    2. `mysql`      -> MySQL / MariaDB de cPanel (`PyMySQL` puro en Python).
    3. `sqlite`     -> SQLite3 nativo integrado en Python (cero configuracion externa).
"""

import base64
import datetime
from decimal import Decimal, ROUND_HALF_UP
import os
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from auth import hash_password, verify_password
from config import DATA_DIR, get_env, get_env_bool, get_env_int, get_env_float, safe_log
from uuid7 import uuid7_str

import re

VALID_ROLES = ("OPERADOR_INTERNO", "CHOFER", "ADMINISTRADOR")
VALID_TX_TYPES = ("CARGA", "DESCARGA", "TRASLADO")
VALID_TANKS = ("TANQUE_1", "TANQUE_2")
TRANSFER_T2_TO_T1_TAG = "[TRASLADO T2->T1]"
MAX_NUMERIC_10_2 = Decimal("99999999.99")
TANK_MUTEX_KEY = "__tank_mutex__"


def _is_transfer_purpose(purpose: Optional[str]) -> bool:
    return TRANSFER_T2_TO_T1_TAG in str(purpose or "")

_ACTIVE_ENGINE_OVERRIDE: Optional[str] = None
_PG_UUID_COLS: Set[Tuple[str, str]] = set()
_PG_ENUM_COLS: Dict[Tuple[str, str], str] = {}
_DB_INITIALIZED_PID: Optional[int] = None
_KV_OP_COUNTER: int = 0
_SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def format_utc_iso(dt: Optional[Any]) -> Optional[str]:
    """Normaliza cualquier datetime o cadena ISO a formato fijo UTC con microsegundos."""
    if dt is None:
        return None
    if isinstance(dt, str):
        raw = dt.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.datetime.fromisoformat(raw)
        except ValueError:
            return raw
        dt = parsed
    if isinstance(dt, datetime.datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        else:
            dt = dt.astimezone(datetime.timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")
    if isinstance(dt, datetime.date):
        return dt.isoformat()
    return str(dt)


def parse_utc_datetime(raw: Optional[str]) -> Optional[datetime.datetime]:
    if not raw or not str(raw).strip():
        return None
    val = str(raw).strip()
    if val.endswith("Z"):
        val = val[:-1] + "+00:00"
    dt = datetime.datetime.fromisoformat(val)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    else:
        dt = dt.astimezone(datetime.timezone.utc)
    return dt


def _db_ts(engine: str, dt: datetime.datetime) -> Any:
    utc_dt = dt.astimezone(datetime.timezone.utc) if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    if engine == "postgresql":
        return utc_dt
    return format_utc_iso(utc_dt)


def to_decimal_2(val: Any) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def get_configured_db_engine() -> str:
    if _ACTIVE_ENGINE_OVERRIDE:
        return _ACTIVE_ENGINE_OVERRIDE
    raw = get_env("DB_ENGINE", "sqlite").lower()
    if raw in ("postgres", "postgresql", "pgsql"):
        return "postgresql"
    if raw in ("mysql", "mariadb"):
        return "mysql"
    return "sqlite"


def reset_db_init_state() -> None:
    """Reinicia el estado de inicializacion (util para pruebas automatizadas)."""
    global _ACTIVE_ENGINE_OVERRIDE, _PG_UUID_COLS, _PG_ENUM_COLS, _DB_INITIALIZED_PID, _KV_OP_COUNTER
    _ACTIVE_ENGINE_OVERRIDE = None
    _PG_UUID_COLS = set()
    _PG_ENUM_COLS = {}
    _DB_INITIALIZED_PID = None
    _KV_OP_COUNTER = 0


def _pg_id(engine: str, table: str, column: str, val: Optional[str]) -> Any:
    """Adapta un identificador solo cuando una columna PostgreSQL heredada sigue siendo de tipo nativo UUID."""
    if val is None:
        return None
    s = str(val)
    if engine == "postgresql" and (table, column) in _PG_UUID_COLS:
        try:
            return uuid.UUID(s)
        except ValueError:
            return s
    return s


def _pg_enum_placeholder(engine: str, table: str, column: str) -> str:
    """Retorna placeholder seguro con CAST solo si una columna PostgreSQL heredada conserva un ENUM."""
    if engine == "postgresql":
        udt = _PG_ENUM_COLS.get((table, column))
        if udt and _SAFE_IDENT_RE.match(udt):
            return f"CAST(? AS {udt})"
    return "?"


def _connect_postgresql():
    host = get_env("DB_HOST", "") or get_env("POSTGRES_HOST", "localhost")
    port = get_env_int("DB_PORT", 0) or get_env_int("POSTGRES_PORT", 5432)
    user = get_env("DB_USER", "") or get_env("POSTGRES_USER", "vencatal_gasoil_user")
    password = get_env("DB_PASSWORD", "") or get_env("POSTGRES_PASSWORD", "")
    database = get_env("DB_NAME", "") or get_env("POSTGRES_DB", "vencatal_gasoil_db")
    timeout = max(2, get_env_int("DB_CONNECT_TIMEOUT", 5))

    try:
        import pg8000.dbapi  # type: ignore

        try:
            conn = pg8000.dbapi.connect(
                user=user,
                password=password,
                host=host,
                port=port,
                database=database,
                timeout=timeout,
            )
            conn.autocommit = False
            return conn, "pg8000"
        except Exception as tcp_exc:
            if host in ("localhost", "127.0.0.1"):
                for sock_dir in ("/var/run/postgresql", "/tmp"):
                    sock_path = f"{sock_dir}/.s.PGSQL.{port}"
                    if os.path.exists(sock_path):
                        conn = pg8000.dbapi.connect(
                            user=user,
                            password=password,
                            unix_sock=sock_path,
                            database=database,
                            timeout=timeout,
                        )
                        conn.autocommit = False
                        return conn, "pg8000"
            raise tcp_exc
    except ImportError:
        import psycopg2  # type: ignore
        try:
            import psycopg2.extras  # type: ignore

            psycopg2.extras.register_uuid()
        except Exception:
            pass

        conn = psycopg2.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            dbname=database,
            connect_timeout=timeout,
        )
        conn.autocommit = False
        return conn, "psycopg2"


class DBConnection:
    """Envoltorio unificado con cierre determinista para PostgreSQL, MySQL y SQLite3."""

    def __init__(self, engine_override: Optional[str] = None) -> None:
        self.engine = engine_override or get_configured_db_engine()
        self.driver = self.engine
        self.conn: Any = None

    def __enter__(self) -> "DBConnection":
        if self.engine == "postgresql":
            self.conn, self.driver = _connect_postgresql()
        elif self.engine == "mysql":
            import pymysql  # type: ignore
            import pymysql.cursors  # type: ignore

            host = get_env("DB_HOST", "localhost")
            port = get_env_int("DB_PORT", 3306)
            user = get_env("DB_USER", "vencatal_gasoil_user")
            password = get_env("DB_PASSWORD", "")
            database = get_env("DB_NAME", "vencatal_gasoil_db")
            timeout = max(2, get_env_int("DB_CONNECT_TIMEOUT", 5))

            self.conn = pymysql.connect(
                host=host,
                port=port,
                user=user,
                password=password,
                database=database,
                charset="utf8mb4",
                cursorclass=pymysql.cursors.DictCursor,
                connect_timeout=timeout,
                read_timeout=10,
                write_timeout=10,
                autocommit=False,
            )
            self.driver = "pymysql"
        else:
            os.makedirs(DATA_DIR, exist_ok=True)
            default_sqlite = os.path.join(DATA_DIR, "gasoil.sqlite3")
            sqlite_path = get_env("SQLITE_PATH", default_sqlite)
            if not os.path.isabs(sqlite_path):
                sqlite_path = os.path.abspath(os.path.join(DATA_DIR, sqlite_path))
            os.makedirs(os.path.dirname(sqlite_path), exist_ok=True)
            self.conn = sqlite3.connect(sqlite_path, timeout=10)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA foreign_keys=ON;")
            self.conn.execute("PRAGMA busy_timeout=10000;")
            self.driver = "sqlite3"
        return self

    def begin_write_lock(self, lock_tank: bool = False) -> None:
        """Adquiere bloqueo de escritura transaccional compatible con multi-hilo y multi-proceso."""
        if self.engine == "sqlite":
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("BEGIN IMMEDIATE")
        elif lock_tank and self.engine == "postgresql":
            self.execute("SELECT pg_advisory_xact_lock(74829103)")
        elif lock_tank and self.engine == "mysql":
            self.execute(
                "SELECT `value` FROM system_kv_cache WHERE `key` = ? FOR UPDATE",
                (TANK_MUTEX_KEY,),
            )

    def execute(self, sql: str, params: Tuple[Any, ...] = ()) -> Any:
        cur = self.conn.cursor()
        if self.engine in ("postgresql", "mysql"):
            adapted_sql = sql.replace("?", "%s")
            cur.execute(adapted_sql, params)
        else:
            cur.execute(sql, params)
        return cur

    def fetchall(self, sql: str, params: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
        cur = self.execute(sql, params)
        try:
            rows = cur.fetchall()
            if not rows:
                return []
            if self.engine == "mysql":
                return [dict(r) for r in rows]
            if self.engine == "sqlite":
                return [dict(r) for r in rows]
            cols = [desc[0] for desc in (cur.description or [])]
            return [dict(zip(cols, r)) for r in rows]
        finally:
            cur.close()

    def fetchone(self, sql: str, params: Tuple[Any, ...] = ()) -> Optional[Dict[str, Any]]:
        cur = self.execute(sql, params)
        try:
            row = cur.fetchone()
            if row is None:
                return None
            if self.engine in ("mysql", "sqlite"):
                return dict(row)
            cols = [desc[0] for desc in (cur.description or [])]
            return dict(zip(cols, row))
        finally:
            cur.close()

    def commit(self) -> None:
        if self.conn is not None:
            self.conn.commit()

    def rollback(self) -> None:
        if self.conn is not None:
            try:
                self.conn.rollback()
            except Exception:
                pass

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self.conn is not None:
            if exc_type is not None:
                self.rollback()
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None


def _inspect_pg_legacy_columns(db: DBConnection) -> Tuple[Set[Tuple[str, str]], Dict[Tuple[str, str], str]]:
    uuid_cols: Set[Tuple[str, str]] = set()
    enum_cols: Dict[Tuple[str, str], str] = {}
    try:
        rows = db.fetchall(
            """
            SELECT table_name, column_name, data_type, udt_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name IN ('operator_accounts', 'fuel_transactions')
            """
        )
        for r in rows:
            tname = str(r.get("table_name", ""))
            cname = str(r.get("column_name", ""))
            dtype = str(r.get("data_type", "")).lower()
            udt = str(r.get("udt_name", ""))
            if dtype == "uuid":
                uuid_cols.add((tname, cname))
            elif dtype == "user-defined" and udt:
                enum_cols[(tname, cname)] = udt
    except Exception:
        db.rollback()
    return uuid_cols, enum_cols


def _is_pg_table_owner(db: DBConnection, table_name: str) -> bool:
    """Verifica si el usuario actual de PostgreSQL es propietario de la tabla para operaciones DDL."""
    if db.engine != "postgresql":
        return True
    try:
        row = db.fetchone(
            """
            SELECT pg_has_role(current_user, tableowner, 'MEMBER') AS is_owner
            FROM pg_tables
            WHERE schemaname = current_schema() AND tablename = ?
            """,
            (table_name,),
        )
        if row and bool(row.get("is_owner")):
            return True
        return False
    except Exception:
        db.rollback()
        return False


def _has_column(db: DBConnection, table_name: str, column_name: str) -> bool:
    """Verifica si una columna existe en la tabla de forma compatible entre SQLite, MySQL y PostgreSQL."""
    try:
        if db.engine == "sqlite":
            rows = db.fetchall(f"PRAGMA table_info({table_name})")
            return any(str(r.get("name", "")) == column_name for r in rows)
        elif db.engine == "postgresql":
            row = db.fetchone(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = ?
                  AND column_name = ?
                """,
                (table_name, column_name),
            )
            return bool(row)
        elif db.engine == "mysql":
            row = db.fetchone(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = DATABASE()
                  AND table_name = ?
                  AND column_name = ?
                """,
                (table_name, column_name),
            )
            return bool(row)
    except Exception:
        db.rollback()
    return False


def _migrate_pg_legacy_schema_if_needed(db: DBConnection) -> None:
    """Migra tablas PostgreSQL heredadas (UUID / ENUM de init.sql previo) a VARCHAR estandar si el usuario tiene permisos DDL."""
    uuid_cols, enum_cols = _inspect_pg_legacy_columns(db)
    if not uuid_cols and not enum_cols:
        return

    # Si el usuario no es propietario DDL de las tablas, no intentar ALTER TABLE; operar con adaptadores en memoria
    if not _is_pg_table_owner(db, "fuel_transactions") or not _is_pg_table_owner(db, "operator_accounts"):
        safe_log(
            "INFO",
            "Tablas PostgreSQL heredadas detectadas pero el usuario actual no es propietario DDL; operando con adaptadores en memoria.",
        )
        return

    db.execute("SAVEPOINT legacy_pg_migrate")
    try:
        fk_rows = db.fetchall(
            """
            SELECT constraint_name
            FROM information_schema.table_constraints
            WHERE table_schema = current_schema()
              AND table_name = 'fuel_transactions'
              AND constraint_type = 'FOREIGN KEY'
            """
        )
        for fk in fk_rows:
            cname = str(fk.get("constraint_name", ""))
            if _SAFE_IDENT_RE.match(cname):
                db.execute(f"ALTER TABLE fuel_transactions DROP CONSTRAINT IF EXISTS {cname}")

        for ck_name in (
            "ck_fuel_transactions_vehicle_plate_required",
            "ck_fuel_transactions_purpose_on_discharge",
        ):
            db.execute(f"ALTER TABLE fuel_transactions DROP CONSTRAINT IF EXISTS {ck_name}")

        if ("operator_accounts", "id") in uuid_cols:
            db.execute("ALTER TABLE operator_accounts ALTER COLUMN id DROP DEFAULT")
            db.execute("ALTER TABLE operator_accounts ALTER COLUMN id TYPE VARCHAR(36) USING id::text")

        if ("operator_accounts", "role") in enum_cols:
            db.execute("ALTER TABLE operator_accounts ALTER COLUMN role DROP DEFAULT")
            db.execute("ALTER TABLE operator_accounts ALTER COLUMN role TYPE VARCHAR(32) USING role::text")
            db.execute("ALTER TABLE operator_accounts ALTER COLUMN role SET DEFAULT 'OPERADOR_INTERNO'")

        if ("fuel_transactions", "id") in uuid_cols:
            db.execute("ALTER TABLE fuel_transactions ALTER COLUMN id DROP DEFAULT")
            db.execute("ALTER TABLE fuel_transactions ALTER COLUMN id TYPE VARCHAR(36) USING id::text")

        if ("fuel_transactions", "transaction_type") in enum_cols:
            db.execute(
                "ALTER TABLE fuel_transactions ALTER COLUMN transaction_type TYPE VARCHAR(16) USING transaction_type::text"
            )

        if ("fuel_transactions", "operator_type") in enum_cols:
            db.execute(
                "ALTER TABLE fuel_transactions ALTER COLUMN operator_type TYPE VARCHAR(32) USING operator_type::text"
            )

        if ("fuel_transactions", "idempotency_key") in uuid_cols:
            db.execute(
                "ALTER TABLE fuel_transactions ALTER COLUMN idempotency_key TYPE VARCHAR(36) USING idempotency_key::text"
            )

        if ("fuel_transactions", "created_by_account_id") in uuid_cols:
            db.execute(
                "ALTER TABLE fuel_transactions ALTER COLUMN created_by_account_id TYPE VARCHAR(36) USING created_by_account_id::text"
            )

        db.execute("RELEASE SAVEPOINT legacy_pg_migrate")
    except Exception as exc:
        db.execute("ROLLBACK TO SAVEPOINT legacy_pg_migrate")
        safe_log(
            "WARNING",
            "Esquema PostgreSQL heredado sin privilegios ALTER TABLE; activando adaptacion por columna en memoria.",
            {"error": str(exc)},
        )


def _init_schema_for_connection(db: DBConnection) -> None:
    global _PG_UUID_COLS, _PG_ENUM_COLS

    if db.engine == "postgresql":
        try:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS operator_accounts (
                    id VARCHAR(36) PRIMARY KEY,
                    username VARCHAR(64) NOT NULL UNIQUE,
                    full_name VARCHAR(100) NOT NULL,
                    role VARCHAR(32) NOT NULL DEFAULT 'OPERADOR_INTERNO',
                    hashed_password VARCHAR(255) NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        except Exception as exc:
            db.rollback()
            safe_log("INFO", "CREATE TABLE operator_accounts omitido o existente", {"error": str(exc)})

        try:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS fuel_transactions (
                    id VARCHAR(36) PRIMARY KEY,
                    timestamp TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    transaction_type VARCHAR(16) NOT NULL,
                    operator_type VARCHAR(32) NOT NULL,
                    operator_name VARCHAR(100) NOT NULL,
                    vehicle_plate VARCHAR(20) NULL,
                    volume_liters NUMERIC(10, 2) NOT NULL,
                    purpose VARCHAR(255) NULL,
                    tank_final_level NUMERIC(10, 2) NOT NULL,
                    tank_id VARCHAR(32) NOT NULL DEFAULT 'TANQUE_1',
                    evidence_photo_url VARCHAR(512) NOT NULL,
                    evidence_sha256 VARCHAR(64) NOT NULL,
                    idempotency_key VARCHAR(36) NOT NULL UNIQUE,
                    created_by_account_id VARCHAR(36) NULL,
                    trace_id VARCHAR(64) NULL
                )
                """
            )
        except Exception as exc:
            db.rollback()
            safe_log("INFO", "CREATE TABLE fuel_transactions omitido o existente", {"error": str(exc)})

        try:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS system_kv_cache (
                    key VARCHAR(255) PRIMARY KEY,
                    value TEXT NOT NULL,
                    expires_at TIMESTAMPTZ NOT NULL
                )
                """
            )
        except Exception as exc:
            db.rollback()
            safe_log("INFO", "CREATE TABLE system_kv_cache omitido o existente", {"error": str(exc)})

        _migrate_pg_legacy_schema_if_needed(db)
        _PG_UUID_COLS, _PG_ENUM_COLS = _inspect_pg_legacy_columns(db)

        if not _has_column(db, "fuel_transactions", "tank_id"):
            if _is_pg_table_owner(db, "fuel_transactions"):
                try:
                    db.execute(
                        "ALTER TABLE fuel_transactions ADD COLUMN IF NOT EXISTS tank_id VARCHAR(32) NOT NULL DEFAULT 'TANQUE_1'"
                    )
                except Exception as exc:
                    db.rollback()
                    safe_log("INFO", "ALTER TABLE ADD COLUMN tank_id omitido", {"error": str(exc)})

        if _is_pg_table_owner(db, "fuel_transactions"):
            try:
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_fuel_tx_ts_desc ON fuel_transactions (timestamp DESC, id DESC)"
                )
            except Exception as exc:
                db.rollback()
                safe_log("INFO", "CREATE INDEX idx_fuel_tx_ts_desc omitido", {"error": str(exc)})

        if _is_pg_table_owner(db, "system_kv_cache"):
            try:
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_kv_expires_at ON system_kv_cache (expires_at)"
                )
            except Exception as exc:
                db.rollback()
                safe_log("INFO", "CREATE INDEX idx_kv_expires_at omitido", {"error": str(exc)})

    elif db.engine == "mysql":
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS operator_accounts (
                id VARCHAR(36) PRIMARY KEY,
                username VARCHAR(64) NOT NULL UNIQUE,
                full_name VARCHAR(100) NOT NULL,
                role VARCHAR(32) NOT NULL DEFAULT 'OPERADOR_INTERNO',
                hashed_password VARCHAR(255) NOT NULL,
                is_active TINYINT(1) NOT NULL DEFAULT 1,
                created_at VARCHAR(40) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS fuel_transactions (
                id VARCHAR(36) PRIMARY KEY,
                timestamp VARCHAR(40) NOT NULL,
                transaction_type VARCHAR(16) NOT NULL,
                operator_type VARCHAR(32) NOT NULL,
                operator_name VARCHAR(100) NOT NULL,
                vehicle_plate VARCHAR(20) NULL,
                volume_liters DECIMAL(10, 2) NOT NULL,
                purpose VARCHAR(255) NULL,
                tank_final_level DECIMAL(10, 2) NOT NULL,
                tank_id VARCHAR(32) NOT NULL DEFAULT 'TANQUE_1',
                evidence_photo_url VARCHAR(512) NOT NULL,
                evidence_sha256 VARCHAR(64) NOT NULL,
                idempotency_key VARCHAR(36) NOT NULL UNIQUE,
                created_by_account_id VARCHAR(36) NULL,
                trace_id VARCHAR(64) NULL,
                INDEX idx_fuel_tx_ts_desc (timestamp, id),
                INDEX idx_fuel_tx_type (transaction_type),
                INDEX idx_fuel_tx_op_type (operator_type)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        if not _has_column(db, "fuel_transactions", "tank_id"):
            try:
                db.execute(
                    "ALTER TABLE fuel_transactions ADD COLUMN tank_id VARCHAR(32) NOT NULL DEFAULT 'TANQUE_1'"
                )
            except Exception:
                db.rollback()

        db.execute(
            """
            CREATE TABLE IF NOT EXISTS system_kv_cache (
                `key` VARCHAR(255) PRIMARY KEY,
                `value` TEXT NOT NULL,
                expires_at VARCHAR(40) NOT NULL,
                INDEX idx_kv_expires_at (expires_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        db.execute(
            "INSERT IGNORE INTO system_kv_cache (`key`, `value`, expires_at) VALUES (?, ?, ?)",
            (TANK_MUTEX_KEY, "1", "9999-12-31T23:59:59.999999+00:00"),
        )
    else:
        db.begin_write_lock()
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS operator_accounts (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'OPERADOR_INTERNO',
                hashed_password TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS fuel_transactions (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                transaction_type TEXT NOT NULL,
                operator_type TEXT NOT NULL,
                operator_name TEXT NOT NULL,
                vehicle_plate TEXT NULL,
                volume_liters NUMERIC NOT NULL,
                purpose TEXT NULL,
                tank_final_level NUMERIC NOT NULL,
                tank_id TEXT NOT NULL DEFAULT 'TANQUE_1',
                evidence_photo_url TEXT NOT NULL,
                evidence_sha256 TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                created_by_account_id TEXT NULL,
                trace_id TEXT NULL
            )
            """
        )
        if not _has_column(db, "fuel_transactions", "tank_id"):
            try:
                db.execute(
                    "ALTER TABLE fuel_transactions ADD COLUMN tank_id TEXT NOT NULL DEFAULT 'TANQUE_1'"
                )
            except Exception:
                db.rollback()

        db.execute(
            """
            CREATE TABLE IF NOT EXISTS system_kv_cache (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_fuel_tx_ts_desc ON fuel_transactions (timestamp DESC, id DESC)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_kv_expires_at ON system_kv_cache (expires_at)"
        )

    # Semilla de cuentas iniciales autorizadas
    default_accounts = [
        (
            get_env("DEFAULT_ADMIN_USERNAME", "admin_general"),
            get_env("DEFAULT_ADMIN_FULL_NAME", "Administrador General de Telemetría"),
            "ADMINISTRADOR",
            get_env("DEFAULT_ADMIN_PASSWORD", "GasoilAdmin#2026!"),
        ),
        (
            get_env("DEFAULT_OPERATOR_USERNAME", "operador_patio"),
            get_env("DEFAULT_OPERATOR_FULL_NAME", "Carlos Mendoza (Supervisor Patio)"),
            "OPERADOR_INTERNO",
            get_env("DEFAULT_OPERATOR_PASSWORD", "GasoilPatio#2026!"),
        ),
    ]

    now_param = _db_ts(db.engine, _utc_now())
    role_ph = _pg_enum_placeholder(db.engine, "operator_accounts", "role")
    for usr, fname, role, raw_pw in default_accounts:
        clean_usr = usr.strip().lower()
        existing = db.fetchone(
            "SELECT id, hashed_password FROM operator_accounts WHERE username = ?",
            (clean_usr,),
        )
        if not existing:
            active_val: Any = True if db.engine == "postgresql" else 1
            seed_id = _pg_id(db.engine, "operator_accounts", "id", uuid7_str())
            cur = db.execute(
                f"""
                INSERT INTO operator_accounts (id, username, full_name, role, hashed_password, is_active, created_at)
                VALUES (?, ?, ?, {role_ph}, ?, ?, ?)
                """,
                (seed_id, clean_usr, fname, role, hash_password(raw_pw), active_val, now_param),
            )
            cur.close()
        else:
            stored_pw = str(existing.get("hashed_password", ""))
            if stored_pw.startswith("$argon2") and not verify_password(raw_pw, stored_pw):
                cur = db.execute(
                    "UPDATE operator_accounts SET hashed_password = ? WHERE username = ?",
                    (hash_password(raw_pw), clean_usr),
                )
                cur.close()

    db.commit()


def ensure_db() -> str:
    """Inicializa esquema y cuentas semilla una vez por proceso worker (fork-safe)."""
    global _ACTIVE_ENGINE_OVERRIDE, _DB_INITIALIZED_PID

    current_pid = os.getpid()
    if _DB_INITIALIZED_PID == current_pid:
        return get_configured_db_engine()

    target_engine = get_configured_db_engine()
    try:
        with DBConnection(engine_override=target_engine) as db:
            _init_schema_for_connection(db)
        _DB_INITIALIZED_PID = current_pid
        return target_engine
    except Exception as exc:
        if target_engine != "sqlite" and get_env_bool("ALLOW_SQLITE_FALLBACK", False):
            safe_log(
                "WARNING",
                "Motor principal no disponible; activando SQLite local de contingencia.",
                {"engine": target_engine, "error": str(exc)},
            )
            _ACTIVE_ENGINE_OVERRIDE = "sqlite"
            with DBConnection(engine_override="sqlite") as db:
                _init_schema_for_connection(db)
            _DB_INITIALIZED_PID = current_pid
            return "sqlite"
        raise


# ============================================================================
# Almacen Key-Value en SQL con TTL (Reemplazo ligero de Redis para cPanel)
# ============================================================================
def _key_col(engine: str) -> str:
    return "`key`" if engine == "mysql" else "key"


def _val_col(engine: str) -> str:
    return "`value`" if engine == "mysql" else "value"


def _maybe_purge_expired_kv(db: DBConnection, now_param: Any) -> None:
    global _KV_OP_COUNTER
    _KV_OP_COUNTER += 1
    if _KV_OP_COUNTER % 40 != 0:
        return
    kcol = _key_col(db.engine)
    cur = db.execute(
        f"DELETE FROM system_kv_cache WHERE expires_at <= ? AND {kcol} != ?",
        (now_param, TANK_MUTEX_KEY),
    )
    cur.close()


def kv_get(key: str) -> Optional[str]:
    now_iso = format_utc_iso(_utc_now())
    with DBConnection() as db:
        kcol = _key_col(db.engine)
        vcol = _val_col(db.engine)
        row = db.fetchone(
            f"SELECT {vcol} AS val, expires_at FROM system_kv_cache WHERE {kcol} = ?",
            (key,),
        )
        if not row:
            return None
        exp_iso = format_utc_iso(row["expires_at"]) or ""
        if exp_iso <= (now_iso or ""):
            cur = db.execute(f"DELETE FROM system_kv_cache WHERE {kcol} = ?", (key,))
            cur.close()
            db.commit()
            return None
        return str(row["val"])


def kv_set(key: str, value: str, ttl_seconds: int) -> None:
    now_dt = _utc_now()
    exp_dt = now_dt + datetime.timedelta(seconds=max(1, ttl_seconds))
    with DBConnection() as db:
        kcol = _key_col(db.engine)
        vcol = _val_col(db.engine)
        now_param = _db_ts(db.engine, now_dt)
        exp_param = _db_ts(db.engine, exp_dt)
        if db.engine == "sqlite":
            db.begin_write_lock()
            cur = db.execute(
                f"INSERT OR REPLACE INTO system_kv_cache ({kcol}, {vcol}, expires_at) VALUES (?, ?, ?)",
                (key, value, exp_param),
            )
            cur.close()
        elif db.engine == "postgresql":
            cur = db.execute(
                """
                INSERT INTO system_kv_cache (key, value, expires_at) VALUES (?, ?, ?)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at
                """,
                (key, value, exp_param),
            )
            cur.close()
        else:
            cur = db.execute(
                """
                INSERT INTO system_kv_cache (`key`, `value`, expires_at) VALUES (?, ?, ?)
                ON DUPLICATE KEY UPDATE `value` = VALUES(`value`), expires_at = VALUES(expires_at)
                """,
                (key, value, exp_param),
            )
            cur.close()
        _maybe_purge_expired_kv(db, now_param)
        db.commit()


def kv_set_nx(key: str, value: str, ttl_seconds: int) -> bool:
    now_dt = _utc_now()
    exp_dt = now_dt + datetime.timedelta(seconds=max(1, ttl_seconds))
    with DBConnection() as db:
        kcol = _key_col(db.engine)
        vcol = _val_col(db.engine)
        now_param = _db_ts(db.engine, now_dt)
        exp_param = _db_ts(db.engine, exp_dt)

        if db.engine == "sqlite":
            db.begin_write_lock()
            cur = db.execute(
                f"DELETE FROM system_kv_cache WHERE {kcol} = ? AND expires_at <= ?",
                (key, now_param),
            )
            cur.close()
            existing = db.fetchone(f"SELECT 1 AS ok FROM system_kv_cache WHERE {kcol} = ?", (key,))
            if existing:
                db.commit()
                return False
            cur = db.execute(
                f"INSERT INTO system_kv_cache ({kcol}, {vcol}, expires_at) VALUES (?, ?, ?)",
                (key, value, exp_param),
            )
            cur.close()
            _maybe_purge_expired_kv(db, now_param)
            db.commit()
            return True

        if db.engine == "postgresql":
            cur = db.execute(
                "DELETE FROM system_kv_cache WHERE key = ? AND expires_at <= ?",
                (key, now_param),
            )
            cur.close()
            inserted = db.fetchone(
                """
                INSERT INTO system_kv_cache (key, value, expires_at) VALUES (?, ?, ?)
                ON CONFLICT (key) DO NOTHING
                RETURNING key
                """,
                (key, value, exp_param),
            )
            _maybe_purge_expired_kv(db, now_param)
            db.commit()
            return inserted is not None

        cur = db.execute(
            "DELETE FROM system_kv_cache WHERE `key` = ? AND expires_at <= ?",
            (key, now_param),
        )
        cur.close()
        cur = db.execute(
            "INSERT IGNORE INTO system_kv_cache (`key`, `value`, expires_at) VALUES (?, ?, ?)",
            (key, value, exp_param),
        )
        inserted_ok = bool(getattr(cur, "rowcount", 0) and cur.rowcount > 0)
        cur.close()
        _maybe_purge_expired_kv(db, now_param)
        db.commit()
        return inserted_ok


def kv_delete(key: str) -> None:
    if key == TANK_MUTEX_KEY:
        return
    with DBConnection() as db:
        if db.engine == "sqlite":
            db.begin_write_lock()
        kcol = _key_col(db.engine)
        cur = db.execute(f"DELETE FROM system_kv_cache WHERE {kcol} = ?", (key,))
        cur.close()
        db.commit()


def kv_incr_window(key: str, window_seconds: int) -> Tuple[int, int]:
    ttl_secs = max(1, window_seconds)
    for attempt in range(3):
        now = _utc_now()
        now_iso = format_utc_iso(now) or ""
        try:
            with DBConnection() as db:
                now_param = _db_ts(db.engine, now)
                kcol = _key_col(db.engine)
                vcol = _val_col(db.engine)
                for_update = " FOR UPDATE" if db.engine in ("postgresql", "mysql") else ""
                if db.engine == "sqlite":
                    db.begin_write_lock()

                row = db.fetchone(
                    f"SELECT {vcol} AS val, expires_at FROM system_kv_cache WHERE {kcol} = ?{for_update}",
                    (key,),
                )
                if not row or (format_utc_iso(row["expires_at"]) or "") <= now_iso:
                    exp_dt = now + datetime.timedelta(seconds=ttl_secs)
                    exp_param = _db_ts(db.engine, exp_dt)
                    if db.engine == "sqlite":
                        cur = db.execute(
                            f"INSERT OR REPLACE INTO system_kv_cache ({kcol}, {vcol}, expires_at) VALUES (?, ?, ?)",
                            (key, "1", exp_param),
                        )
                    else:
                        cur = db.execute(f"DELETE FROM system_kv_cache WHERE {kcol} = ?", (key,))
                        cur.close()
                        cur = db.execute(
                            f"INSERT INTO system_kv_cache ({kcol}, {vcol}, expires_at) VALUES (?, ?, ?)",
                            (key, "1", exp_param),
                        )
                    cur.close()
                    _maybe_purge_expired_kv(db, now_param)
                    db.commit()
                    return 1, ttl_secs

                try:
                    new_count = int(row["val"]) + 1
                except ValueError:
                    new_count = 1
                cur = db.execute(
                    f"UPDATE system_kv_cache SET {vcol} = ? WHERE {kcol} = ?",
                    (str(new_count), key),
                )
                cur.close()
                _maybe_purge_expired_kv(db, now_param)
                db.commit()
                exp_dt = parse_utc_datetime(format_utc_iso(row["expires_at"])) or now
                rem = max(1, int((exp_dt - now).total_seconds()))
                return new_count, rem
        except Exception:
            if attempt == 2:
                raise
    return 1, ttl_secs


def is_jti_revoked(jti: str) -> bool:
    return kv_get(f"revoked_jti:{jti}") is not None


def revoke_jti(jti: str, exp_timestamp: int) -> None:
    ttl = max(60, int(exp_timestamp) - int(time.time()))
    kv_set(f"revoked_jti:{jti}", "1", ttl)


# ============================================================================
# Gestion de Operadores y Administradores (RBAC)
# ============================================================================
def _serialize_operator(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(row["id"]),
        "username": str(row["username"]),
        "full_name": str(row["full_name"]),
        "role": str(row["role"]),
        "is_active": bool(row["is_active"]),
        "created_at": format_utc_iso(row["created_at"]) or format_utc_iso(_utc_now()),
    }


def authenticate_operator(username: str, password: str) -> Optional[Dict[str, Any]]:
    clean_user = username.strip().lower()
    with DBConnection() as db:
        row = db.fetchone(
            "SELECT * FROM operator_accounts WHERE username = ?",
            (clean_user,),
        )
    if not row or not bool(row.get("is_active")):
        return None
    if not verify_password(password, str(row.get("hashed_password", ""))):
        return None
    return _serialize_operator(row)


def get_active_operator_by_username(username: str) -> Optional[Dict[str, Any]]:
    with DBConnection() as db:
        row = db.fetchone(
            "SELECT * FROM operator_accounts WHERE username = ?",
            (username.strip().lower(),),
        )
    if not row or not bool(row.get("is_active")):
        return None
    return _serialize_operator(row)


def list_all_operators() -> List[Dict[str, Any]]:
    with DBConnection() as db:
        rows = db.fetchall("SELECT * FROM operator_accounts ORDER BY created_at DESC, username ASC")
    return [_serialize_operator(r) for r in rows]


def create_operator_account(username: str, password: str, full_name: str, role: str) -> Dict[str, Any]:
    clean_user = username.strip().lower()
    with DBConnection() as db:
        if db.engine == "sqlite":
            db.begin_write_lock()
        existing = db.fetchone(
            "SELECT id FROM operator_accounts WHERE username = ?",
            (clean_user,),
        )
        if existing:
            raise ValueError("USERNAME_ALREADY_EXISTS")

        new_id = uuid7_str()
        id_param = _pg_id(db.engine, "operator_accounts", "id", new_id)
        role_ph = _pg_enum_placeholder(db.engine, "operator_accounts", "role")
        now_param = _db_ts(db.engine, _utc_now())
        active_val: Any = True if db.engine == "postgresql" else 1
        cur = db.execute(
            f"""
            INSERT INTO operator_accounts (id, username, full_name, role, hashed_password, is_active, created_at)
            VALUES (?, ?, ?, {role_ph}, ?, ?, ?)
            """,
            (id_param, clean_user, full_name.strip(), role, hash_password(password), active_val, now_param),
        )
        cur.close()
        db.commit()
        created = db.fetchone("SELECT * FROM operator_accounts WHERE id = ?", (id_param,))
    return _serialize_operator(created or {})


def update_operator_account(
    operator_id: str,
    full_name: Optional[str] = None,
    role: Optional[str] = None,
    password: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with DBConnection() as db:
        if db.engine == "sqlite":
            db.begin_write_lock()
        id_param = _pg_id(db.engine, "operator_accounts", "id", operator_id)
        existing = db.fetchone("SELECT * FROM operator_accounts WHERE id = ?", (id_param,))
        if not existing:
            return None

        next_name = full_name.strip() if full_name is not None else str(existing["full_name"])
        next_role = role if role is not None else str(existing["role"])
        next_hash = (
            hash_password(password)
            if (password is not None and password.strip())
            else str(existing["hashed_password"])
        )
        role_ph = _pg_enum_placeholder(db.engine, "operator_accounts", "role")

        cur = db.execute(
            f"UPDATE operator_accounts SET full_name = ?, role = {role_ph}, hashed_password = ? WHERE id = ?",
            (next_name, next_role, next_hash, id_param),
        )
        cur.close()
        db.commit()
        updated = db.fetchone("SELECT * FROM operator_accounts WHERE id = ?", (id_param,))
    return _serialize_operator(updated) if updated else None


def toggle_operator_account(operator_id: str) -> Optional[Dict[str, Any]]:
    with DBConnection() as db:
        if db.engine == "sqlite":
            db.begin_write_lock()
        id_param = _pg_id(db.engine, "operator_accounts", "id", operator_id)
        existing = db.fetchone("SELECT * FROM operator_accounts WHERE id = ?", (id_param,))
        if not existing:
            return None
        new_bool = not bool(existing["is_active"])
        active_val: Any = new_bool if db.engine == "postgresql" else (1 if new_bool else 0)
        cur = db.execute(
            "UPDATE operator_accounts SET is_active = ? WHERE id = ?",
            (active_val, id_param),
        )
        cur.close()
        db.commit()
        updated = db.fetchone("SELECT * FROM operator_accounts WHERE id = ?", (id_param,))
    return _serialize_operator(updated) if updated else None


def delete_operator_account(operator_id: str) -> bool:
    with DBConnection() as db:
        if db.engine == "sqlite":
            db.begin_write_lock()
        op_id_param = _pg_id(db.engine, "operator_accounts", "id", operator_id)
        existing = db.fetchone("SELECT id FROM operator_accounts WHERE id = ?", (op_id_param,))
        if not existing:
            return False
        fk_id_param = _pg_id(db.engine, "fuel_transactions", "created_by_account_id", operator_id)
        cur = db.execute(
            "UPDATE fuel_transactions SET created_by_account_id = NULL WHERE created_by_account_id = ?",
            (fk_id_param,),
        )
        cur.close()
        cur = db.execute("DELETE FROM operator_accounts WHERE id = ?", (op_id_param,))
        cur.close()
        db.commit()
    return True


# ============================================================================
# Transacciones Volumetricas, Cursor Pagination y Balance SQL en Tiempo Real
# ============================================================================
def _serialize_transaction(row: Dict[str, Any]) -> Dict[str, Any]:
    raw_tank = str(row.get("tank_id") or "").strip().upper()
    purpose_val = str(row.get("purpose") or "")
    if not raw_tank:
        if purpose_val.startswith("[TANQUE_2]"):
            raw_tank = "TANQUE_2"
        else:
            raw_tank = "TANQUE_1"
    if raw_tank not in ("TANQUE_1", "TANQUE_2"):
        raw_tank = "TANQUE_1"

    is_transfer = _is_transfer_purpose(purpose_val)
    return {
        "id": str(row["id"]),
        "timestamp": format_utc_iso(row["timestamp"]) or format_utc_iso(_utc_now()),
        "transaction_type": str(row["transaction_type"]),
        "effective_operation_type": "TRASLADO" if is_transfer else str(row["transaction_type"]),
        "is_transfer": is_transfer,
        "transfer_direction": "TANQUE_2 -> TANQUE_1" if is_transfer else None,
        "operator_type": str(row["operator_type"]),
        "operator_name": str(row["operator_name"]),
        "vehicle_plate": str(row["vehicle_plate"]) if row.get("vehicle_plate") is not None else None,
        "volume_liters": float(round(Decimal(str(row["volume_liters"])), 2)),
        "purpose": str(row["purpose"]) if row.get("purpose") is not None else None,
        "tank_final_level": float(round(Decimal(str(row["tank_final_level"])), 2)),
        "tank_id": raw_tank,
        "tank_name": "Tanque 1 (1.500 L)" if raw_tank == "TANQUE_1" else "Tanque 2 (1.500 L)",
        "evidence_photo_url": str(row["evidence_photo_url"]),
        "evidence_sha256": str(row["evidence_sha256"]),
        "idempotency_key": str(row["idempotency_key"]),
        "trace_id": str(row["trace_id"]) if row.get("trace_id") is not None else None,
    }


def encode_cursor(timestamp_iso: str, record_id: str) -> str:
    raw = f"{timestamp_iso}|{record_id}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def decode_cursor(cursor_str: str) -> Tuple[str, str]:
    try:
        decoded = base64.urlsafe_b64decode(cursor_str.encode("ascii")).decode("utf-8")
        ts_part, id_part = decoded.split("|", 1)
        dt = parse_utc_datetime(ts_part)
        if dt is None:
            raise ValueError("Invalid timestamp")
        parsed_uuid = str(uuid.UUID(id_part))
        return format_utc_iso(dt) or ts_part, parsed_uuid
    except Exception as exc:
        raise ValueError("El cursor de paginación proporcionado es inválido o está corrupto.") from exc


def get_transaction_by_idempotency(idempotency_key: str) -> Optional[Dict[str, Any]]:
    with DBConnection() as db:
        idem_param = _pg_id(db.engine, "fuel_transactions", "idempotency_key", str(idempotency_key))
        row = db.fetchone(
            "SELECT * FROM fuel_transactions WHERE idempotency_key = ?",
            (idem_param,),
        )
    return _serialize_transaction(row) if row else None


def _get_latest_tank_level_locked(db: DBConnection, has_tank_col: bool, clean_tank_id: str) -> Decimal:
    """Obtiene el último nivel registrado de un tanque específico dentro de una transacción bloqueada."""
    if has_tank_col:
        latest_row = db.fetchone(
            "SELECT tank_final_level FROM fuel_transactions WHERE tank_id = ? ORDER BY timestamp DESC, id DESC LIMIT 1",
            (clean_tank_id,),
        )
    else:
        recent_rows = db.fetchall(
            "SELECT tank_final_level, purpose FROM fuel_transactions ORDER BY timestamp DESC, id DESC LIMIT 100"
        )
        latest_row = None
        for r in (recent_rows or []):
            r_pur = str(r.get("purpose") or "")
            r_tank = "TANQUE_2" if r_pur.startswith("[TANQUE_2]") else "TANQUE_1"
            if r_tank == clean_tank_id:
                latest_row = r
                break

    if latest_row and latest_row.get("tank_final_level") is not None:
        return to_decimal_2(latest_row["tank_final_level"])
    return Decimal("0.00")


def _insert_fuel_row_locked(
    db: DBConnection,
    *,
    has_tank_col: bool,
    tx_id: str,
    tx_ts: datetime.datetime,
    row_tx_type: str,
    operator_type: str,
    operator_name: str,
    vehicle_plate: Optional[str],
    vol_dec: Decimal,
    final_purpose: Optional[str],
    effective_level: Decimal,
    clean_tank_id: str,
    evidence_photo_url: str,
    evidence_sha256: str,
    idem_param: Any,
    created_by_account_id: Optional[str],
    trace_id: str,
) -> Any:
    """Ejecuta el INSERT SQL de una fila en fuel_transactions respetando tipos estrictos de cada motor."""
    tx_id_param = _pg_id(db.engine, "fuel_transactions", "id", tx_id)
    acct_id_param = _pg_id(db.engine, "fuel_transactions", "created_by_account_id", created_by_account_id)
    tx_type_ph = _pg_enum_placeholder(db.engine, "fuel_transactions", "transaction_type")
    op_type_ph = _pg_enum_placeholder(db.engine, "fuel_transactions", "operator_type")
    ts_param = _db_ts(db.engine, tx_ts)
    vol_param: Any = vol_dec if db.engine == "postgresql" else float(vol_dec)
    lvl_param: Any = effective_level if db.engine == "postgresql" else float(effective_level)

    if has_tank_col:
        cur = db.execute(
            f"""
            INSERT INTO fuel_transactions (
                id, timestamp, transaction_type, operator_type, operator_name,
                vehicle_plate, volume_liters, purpose, tank_final_level, tank_id,
                evidence_photo_url, evidence_sha256, idempotency_key,
                created_by_account_id, trace_id
            ) VALUES (?, ?, {tx_type_ph}, {op_type_ph}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tx_id_param,
                ts_param,
                row_tx_type,
                operator_type,
                operator_name,
                vehicle_plate,
                vol_param,
                final_purpose,
                lvl_param,
                clean_tank_id,
                evidence_photo_url,
                evidence_sha256,
                idem_param,
                acct_id_param,
                str(trace_id),
            ),
        )
    else:
        cur = db.execute(
            f"""
            INSERT INTO fuel_transactions (
                id, timestamp, transaction_type, operator_type, operator_name,
                vehicle_plate, volume_liters, purpose, tank_final_level,
                evidence_photo_url, evidence_sha256, idempotency_key,
                created_by_account_id, trace_id
            ) VALUES (?, ?, {tx_type_ph}, {op_type_ph}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tx_id_param,
                ts_param,
                row_tx_type,
                operator_type,
                operator_name,
                vehicle_plate,
                vol_param,
                final_purpose,
                lvl_param,
                evidence_photo_url,
                evidence_sha256,
                idem_param,
                acct_id_param,
                str(trace_id),
            ),
        )
    cur.close()
    return tx_id_param


def insert_fuel_transaction(
    *,
    transaction_type: str,
    operator_type: str,
    operator_name: str,
    vehicle_plate: Optional[str],
    volume_liters: Decimal,
    purpose: Optional[str],
    tank_final_level: Optional[Decimal],
    evidence_photo_url: str,
    evidence_sha256: str,
    idempotency_key: str,
    created_by_account_id: Optional[str],
    client_timestamp: Optional[datetime.datetime],
    trace_id: str,
    tank_id: str = "TANQUE_1",
) -> Tuple[Dict[str, Any], bool]:
    """Inserta una transaccion de forma atomica y serializada calculando el nivel resultante del tanque o traslados T2->T1."""
    clean_tx_type = str(transaction_type or "").strip().upper()
    clean_tank_id = "TANQUE_2" if str(tank_id or "").strip().upper() in ("TANQUE_2", "2", "TANQUE 2") else "TANQUE_1"
    vol_dec = to_decimal_2(volume_liters)

    with DBConnection() as db:
        db.begin_write_lock(lock_tank=True)

        idem_param = _pg_id(db.engine, "fuel_transactions", "idempotency_key", idempotency_key)
        existing = db.fetchone(
            "SELECT * FROM fuel_transactions WHERE idempotency_key = ?",
            (idem_param,),
        )
        if existing:
            db.commit()
            return _serialize_transaction(existing), True

        has_tank_col = _has_column(db, "fuel_transactions", "tank_id")
        base_ts = client_timestamp or _utc_now()

        if clean_tx_type == "TRASLADO":
            t2_current = _get_latest_tank_level_locked(db, has_tank_col, "TANQUE_2")
            t1_current = _get_latest_tank_level_locked(db, has_tank_col, "TANQUE_1")
            cap_t1 = to_decimal_2(get_env_float("TANK_1_CAPACITY_LITERS", 1500.0))

            if vol_dec > t2_current:
                raise ValueError(
                    f"Saldo insuficiente en Tanque 2 para trasladar {vol_dec} L (disponible actual: {t2_current} L)."
                )
            t2_final = to_decimal_2(t2_current - vol_dec)
            t1_final = to_decimal_2(t1_current + vol_dec)
            if t1_final > cap_t1 or t1_final > MAX_NUMERIC_10_2:
                raise ValueError(
                    f"El traslado de {vol_dec} L excedería la capacidad máxima del Tanque 1 ({cap_t1} L; nivel actual: {t1_current} L)."
                )

            raw_note = (purpose or "Traslado interno para suplir Tanque 1").replace(TRANSFER_T2_TO_T1_TAG, "").strip()
            origin_prefix = "[TANQUE_2] " if not has_tank_col else ""
            origin_purpose = f"{origin_prefix}{TRANSFER_T2_TO_T1_TAG} {raw_note}".strip()[:255]
            dest_purpose = f"{TRANSFER_T2_TO_T1_TAG} {raw_note}".strip()[:255]

            origin_idem_str = str(uuid.uuid5(uuid.NAMESPACE_URL, f"traslado-origen:{idempotency_key}"))
            origin_idem_param = _pg_id(db.engine, "fuel_transactions", "idempotency_key", origin_idem_str)
            origin_tx_id = uuid7_str()
            dest_tx_id = uuid7_str()
            # Ensure destination leg orders deterministically after origin leg while preserving chronology
            dest_ts = base_ts + datetime.timedelta(milliseconds=1)

            try:
                _insert_fuel_row_locked(
                    db,
                    has_tank_col=has_tank_col,
                    tx_id=origin_tx_id,
                    tx_ts=base_ts,
                    row_tx_type="DESCARGA",
                    operator_type=operator_type,
                    operator_name=operator_name,
                    vehicle_plate=vehicle_plate,
                    vol_dec=vol_dec,
                    final_purpose=origin_purpose,
                    effective_level=t2_final,
                    clean_tank_id="TANQUE_2",
                    evidence_photo_url=evidence_photo_url,
                    evidence_sha256=evidence_sha256,
                    idem_param=origin_idem_param,
                    created_by_account_id=created_by_account_id,
                    trace_id=trace_id,
                )
                dest_id_param = _insert_fuel_row_locked(
                    db,
                    has_tank_col=has_tank_col,
                    tx_id=dest_tx_id,
                    tx_ts=dest_ts,
                    row_tx_type="CARGA",
                    operator_type=operator_type,
                    operator_name=operator_name,
                    vehicle_plate=vehicle_plate,
                    vol_dec=vol_dec,
                    final_purpose=dest_purpose,
                    effective_level=t1_final,
                    clean_tank_id="TANQUE_1",
                    evidence_photo_url=evidence_photo_url,
                    evidence_sha256=evidence_sha256,
                    idem_param=idem_param,
                    created_by_account_id=created_by_account_id,
                    trace_id=trace_id,
                )
                db.commit()
            except Exception:
                db.rollback()
                concurrent = db.fetchone(
                    "SELECT * FROM fuel_transactions WHERE idempotency_key = ?",
                    (idem_param,),
                )
                if concurrent:
                    return _serialize_transaction(concurrent), True
                raise

            saved = db.fetchone("SELECT * FROM fuel_transactions WHERE id = ?", (dest_id_param,))
            payload = _serialize_transaction(saved or {})
            payload["source_tank_id"] = "TANQUE_2"
            payload["source_tank_final_level"] = float(t2_final)
            payload["destination_tank_id"] = "TANQUE_1"
            payload["destination_tank_final_level"] = float(t1_final)
            return payload, False

        current_level = _get_latest_tank_level_locked(db, has_tank_col, clean_tank_id)

        if tank_final_level is not None:
            effective_level = to_decimal_2(tank_final_level)
        elif clean_tx_type == "CARGA":
            effective_level = to_decimal_2(current_level + vol_dec)
        else:
            effective_level = to_decimal_2(max(Decimal("0.00"), current_level - vol_dec))

        if effective_level > MAX_NUMERIC_10_2:
            raise ValueError(
                "El nivel resultante del tanque excede la capacidad máxima soportada (99,999,999.99 L)."
            )

        final_purpose = purpose
        if not has_tank_col:
            prefix = f"[{clean_tank_id}]"
            if purpose and not purpose.startswith("[TANQUE_"):
                final_purpose = f"{prefix} {purpose}"
            elif not purpose:
                final_purpose = prefix

        tx_id = uuid7_str()
        try:
            tx_id_param = _insert_fuel_row_locked(
                db,
                has_tank_col=has_tank_col,
                tx_id=tx_id,
                tx_ts=base_ts,
                row_tx_type=clean_tx_type,
                operator_type=operator_type,
                operator_name=operator_name,
                vehicle_plate=vehicle_plate,
                vol_dec=vol_dec,
                final_purpose=final_purpose,
                effective_level=effective_level,
                clean_tank_id=clean_tank_id,
                evidence_photo_url=evidence_photo_url,
                evidence_sha256=evidence_sha256,
                idem_param=idem_param,
                created_by_account_id=created_by_account_id,
                trace_id=trace_id,
            )
            db.commit()
        except Exception:
            db.rollback()
            concurrent = db.fetchone(
                "SELECT * FROM fuel_transactions WHERE idempotency_key = ?",
                (idem_param,),
            )
            if concurrent:
                return _serialize_transaction(concurrent), True
            raise

        saved = db.fetchone("SELECT * FROM fuel_transactions WHERE id = ?", (tx_id_param,))
    return _serialize_transaction(saved or {}), False


def list_transactions_paginated(
    *,
    limit: int = 20,
    cursor: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    transaction_type: Optional[str] = None,
    operator_type: Optional[str] = None,
    operator_name: Optional[str] = None,
    tank_id: Optional[str] = None,
) -> Dict[str, Any]:
    limit = max(1, min(int(limit), 100))

    # Validar cursor antes de abrir conexion para fallar rapido ante cursores corruptos
    decoded_cursor: Optional[Tuple[datetime.datetime, str]] = None
    if cursor:
        cur_ts, cur_id = decode_cursor(cursor)
        cur_dt = parse_utc_datetime(cur_ts)
        if cur_dt is None:
            raise ValueError("El cursor de paginación proporcionado es inválido o está corrupto.")
        decoded_cursor = (cur_dt, cur_id)

    parsed_from = parse_utc_datetime(date_from) if date_from else None
    parsed_to = parse_utc_datetime(date_to) if date_to else None

    with DBConnection() as db:
        clauses: List[str] = []
        params: List[Any] = []
        has_tank_col = _has_column(db, "fuel_transactions", "tank_id")

        if parsed_from:
            clauses.append("timestamp >= ?")
            params.append(_db_ts(db.engine, parsed_from))

        if parsed_to:
            clauses.append("timestamp <= ?")
            params.append(_db_ts(db.engine, parsed_to))

        if transaction_type:
            clean_filter_tx = str(transaction_type).strip().upper()
            if clean_filter_tx == "TRASLADO":
                clauses.append("purpose LIKE ?")
                params.append(f"%{TRANSFER_T2_TO_T1_TAG}%")
            else:
                tx_ph = _pg_enum_placeholder(db.engine, "fuel_transactions", "transaction_type")
                clauses.append(f"transaction_type = {tx_ph}")
                params.append(clean_filter_tx)
                clauses.append("(purpose NOT LIKE ? OR purpose IS NULL)")
                params.append(f"%{TRANSFER_T2_TO_T1_TAG}%")

        if operator_type:
            op_ph = _pg_enum_placeholder(db.engine, "fuel_transactions", "operator_type")
            clauses.append(f"operator_type = {op_ph}")
            params.append(operator_type)

        if operator_name and operator_name.strip():
            clauses.append("LOWER(operator_name) LIKE ?")
            params.append(f"%{operator_name.strip().lower()}%")

        if tank_id and str(tank_id).strip().upper() in ("TANQUE_1", "TANQUE_2"):
            clean_tid = str(tank_id).strip().upper()
            if has_tank_col:
                clauses.append("tank_id = ?")
                params.append(clean_tid)
            else:
                if clean_tid == "TANQUE_2":
                    clauses.append("purpose LIKE '[TANQUE_2]%'")
                else:
                    clauses.append("(purpose NOT LIKE '[TANQUE_2]%' OR purpose IS NULL)")

        if decoded_cursor is not None:
            cur_ts_param = _db_ts(db.engine, decoded_cursor[0])
            cur_id_param = _pg_id(db.engine, "fuel_transactions", "id", decoded_cursor[1])
            clauses.append("(timestamp < ? OR (timestamp = ? AND id < ?))")
            params.extend([cur_ts_param, cur_ts_param, cur_id_param])

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        fetch_limit = limit + 1
        sql = (
            f"SELECT * FROM fuel_transactions {where_sql} "
            f"ORDER BY timestamp DESC, id DESC LIMIT {fetch_limit}"
        )
        rows = db.fetchall(sql, tuple(params))

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [_serialize_transaction(r) for r in page_rows]

    next_cursor: Optional[str] = None
    if has_more and items:
        last_item = items[-1]
        next_cursor = encode_cursor(last_item["timestamp"], last_item["id"])

    return {
        "items": items,
        "next_cursor": next_cursor,
        "has_more": has_more,
        "limit": limit,
    }


def list_all_transactions_for_admin(limit: int = 250) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 500))
    with DBConnection() as db:
        rows = db.fetchall(
            f"SELECT * FROM fuel_transactions ORDER BY timestamp DESC, id DESC LIMIT {limit}"
        )
    return [_serialize_transaction(r) for r in rows]


def get_realtime_volumetric_balance() -> Dict[str, Any]:
    cap_t1 = Decimal(str(get_env_float("TANK_1_CAPACITY_LITERS", 1500.0)))
    cap_t2 = Decimal(str(get_env_float("TANK_2_CAPACITY_LITERS", 1500.0)))
    total_cap = cap_t1 + cap_t2

    with DBConnection() as db:
        has_tank_col = _has_column(db, "fuel_transactions", "tank_id")

        if has_tank_col:
            rows = db.fetchall(
                """
                SELECT
                    tank_id,
                    transaction_type,
                    volume_liters,
                    purpose
                FROM fuel_transactions
                """
            )
            t1_latest = db.fetchone(
                "SELECT tank_final_level FROM fuel_transactions WHERE tank_id = 'TANQUE_1' ORDER BY timestamp DESC, id DESC LIMIT 1"
            )
            t2_latest = db.fetchone(
                "SELECT tank_final_level FROM fuel_transactions WHERE tank_id = 'TANQUE_2' ORDER BY timestamp DESC, id DESC LIMIT 1"
            )
        else:
            rows = db.fetchall(
                """
                SELECT
                    purpose,
                    transaction_type,
                    volume_liters
                FROM fuel_transactions
                """
            )
            all_recent = db.fetchall(
                "SELECT tank_final_level, purpose FROM fuel_transactions ORDER BY timestamp DESC, id DESC LIMIT 100"
            )
            t1_latest = None
            t2_latest = None
            for r in (all_recent or []):
                pur = str(r.get("purpose") or "")
                is_t2 = pur.startswith("[TANQUE_2]")
                if is_t2 and t2_latest is None:
                    t2_latest = r
                elif not is_t2 and t1_latest is None:
                    t1_latest = r
                if t1_latest is not None and t2_latest is not None:
                    break

        meta = db.fetchone(
            """
            SELECT
                COUNT(id) AS total_count,
                MAX(timestamp) AS last_tx_at
            FROM fuel_transactions
            """
        ) or {}

    t1_loaded = Decimal("0.00")
    t1_discharged = Decimal("0.00")
    t2_loaded = Decimal("0.00")
    t2_discharged = Decimal("0.00")
    ext_loaded = Decimal("0.00")
    ext_discharged = Decimal("0.00")
    ext_load_count = 0
    ext_discharge_count = 0
    transfer_count = 0

    for r in (rows or []):
        ttype = str(r.get("transaction_type", "")).upper()
        vol = to_decimal_2(r.get("volume_liters", "0.00"))
        pur = str(r.get("purpose") or "")
        is_transfer = _is_transfer_purpose(pur)
        if has_tank_col:
            tid = str(r.get("tank_id", "")).upper()
        else:
            tid = "TANQUE_2" if pur.startswith("[TANQUE_2]") else "TANQUE_1"

        if tid == "TANQUE_2":
            if ttype == "CARGA":
                t2_loaded += vol
            elif ttype == "DESCARGA":
                t2_discharged += vol
        else:
            if ttype == "CARGA":
                t1_loaded += vol
            elif ttype == "DESCARGA":
                t1_discharged += vol

        if is_transfer:
            if ttype == "CARGA":
                transfer_count += 1
        else:
            if ttype == "CARGA":
                ext_loaded += vol
                ext_load_count += 1
            elif ttype == "DESCARGA":
                ext_discharged += vol
                ext_discharge_count += 1

    t1_theo = to_decimal_2(t1_loaded - t1_discharged)
    t2_theo = to_decimal_2(t2_loaded - t2_discharged)

    t1_level = (
        to_decimal_2(t1_latest["tank_final_level"])
        if t1_latest and t1_latest.get("tank_final_level") is not None
        else Decimal("0.00")
    )
    t2_level = (
        to_decimal_2(t2_latest["tank_final_level"])
        if t2_latest and t2_latest.get("tank_final_level") is not None
        else Decimal("0.00")
    )

    t1_disc = to_decimal_2(t1_level - t1_theo)
    t2_disc = to_decimal_2(t2_level - t2_theo)

    tot_loaded = to_decimal_2(ext_loaded)
    tot_discharged = to_decimal_2(ext_discharged)
    tot_theo = to_decimal_2(t1_theo + t2_theo)
    tot_level = to_decimal_2(t1_level + t2_level)
    tot_disc = to_decimal_2(tot_level - tot_theo)

    t1_pct = round(min(100.0, max(0.0, (float(t1_level) / float(cap_t1)) * 100)), 1) if cap_t1 > 0 else 0.0
    t2_pct = round(min(100.0, max(0.0, (float(t2_level) / float(cap_t2)) * 100)), 1) if cap_t2 > 0 else 0.0
    tot_pct = round(min(100.0, max(0.0, (float(tot_level) / float(total_cap)) * 100)), 1) if total_cap > 0 else 0.0

    return {
        "total_capacity_liters": float(total_cap),
        "total_current_level_liters": float(tot_level),
        "total_loaded_liters": float(tot_loaded),
        "total_discharged_liters": float(tot_discharged),
        "theoretical_balance_liters": float(tot_theo),
        "last_reported_tank_level_liters": float(tot_level),
        "discrepancy_liters": float(tot_disc),
        "total_occupancy_percentage": tot_pct,
        "total_transactions_count": int(meta.get("total_count") or 0),
        "load_transactions_count": int(ext_load_count),
        "discharge_transactions_count": int(ext_discharge_count),
        "transfer_transactions_count": int(transfer_count),
        "last_transaction_at": format_utc_iso(meta.get("last_tx_at")),
        "calculated_at": format_utc_iso(_utc_now()),
        "tanks": {
            "TANQUE_1": {
                "id": "TANQUE_1",
                "name": "Tanque 1",
                "capacity_liters": float(cap_t1),
                "current_level_liters": float(t1_level),
                "total_loaded_liters": float(t1_loaded),
                "total_discharged_liters": float(t1_discharged),
                "theoretical_balance_liters": float(t1_theo),
                "discrepancy_liters": float(t1_disc),
                "occupancy_percentage": t1_pct,
            },
            "TANQUE_2": {
                "id": "TANQUE_2",
                "name": "Tanque 2",
                "capacity_liters": float(cap_t2),
                "current_level_liters": float(t2_level),
                "total_loaded_liters": float(t2_loaded),
                "total_discharged_liters": float(t2_discharged),
                "theoretical_balance_liters": float(t2_theo),
                "discrepancy_liters": float(t2_disc),
                "occupancy_percentage": t2_pct,
            },
        },
    }
