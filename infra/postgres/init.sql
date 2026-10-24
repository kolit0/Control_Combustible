-- ============================================================================
-- FASE 1: ARQUITECTURA DE DATOS Y MODELADO (DDD - 3NF - ACID)
-- Motor: PostgreSQL 15+
-- ============================================================================

-- Extensión para soporte criptográfico en base de datos
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Función generadora de UUIDv7 (RFC 9562 - Ordenamiento secuencial temporal)
CREATE OR REPLACE FUNCTION uuid_generate_v7()
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
AS $$
DECLARE
    unix_ts_ms bytea;
    uuid_bytes bytea;
BEGIN
    unix_ts_ms := substring(int8send(floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint) FROM 3 FOR 6);
    uuid_bytes := unix_ts_ms || gen_random_bytes(10);
    -- Set version 7 (0111 in bits 48..51)
    uuid_bytes := set_byte(uuid_bytes, 6, (get_byte(uuid_bytes, 6) & 15) | 112);
    -- Set variant RFC 4122 / RFC 9562 (10 in bits 64..65)
    uuid_bytes := set_byte(uuid_bytes, 8, (get_byte(uuid_bytes, 8) & 63) | 128);
    RETURN encode(uuid_bytes, 'hex')::uuid;
END;
$$;

-- Tipos ENUM estrictos de Dominio
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'transaction_type_enum') THEN
        CREATE TYPE transaction_type_enum AS ENUM ('CARGA', 'DESCARGA');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'operator_type_enum') THEN
        CREATE TYPE operator_type_enum AS ENUM ('OPERADOR_INTERNO', 'CHOFER', 'ADMINISTRADOR');
    END IF;
END$$;

-- Tabla de Cuentas de Operadores Autorizados (3NF - Autenticación Zero-Trust)
CREATE TABLE IF NOT EXISTS operator_accounts (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v7(),
    username VARCHAR(64) NOT NULL UNIQUE,
    full_name VARCHAR(100) NOT NULL,
    role operator_type_enum NOT NULL DEFAULT 'OPERADOR_INTERNO',
    hashed_password VARCHAR(255) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() AT TIME ZONE 'utc')
);

CREATE INDEX IF NOT EXISTS idx_operator_accounts_username ON operator_accounts USING btree (username);
CREATE INDEX IF NOT EXISTS idx_operator_accounts_role ON operator_accounts USING btree (role);

-- Entidad Principal: FuelTransaction (Tabla fuel_transactions)
CREATE TABLE IF NOT EXISTS fuel_transactions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v7(),
    timestamp TIMESTAMPTZ NOT NULL DEFAULT (NOW() AT TIME ZONE 'utc'),
    transaction_type transaction_type_enum NOT NULL,
    operator_type operator_type_enum NOT NULL,
    operator_name VARCHAR(100) NOT NULL,
    vehicle_plate VARCHAR(20) NULL,
    volume_liters NUMERIC(10, 2) NOT NULL,
    purpose VARCHAR(255) NULL,
    tank_final_level NUMERIC(10, 2) NOT NULL,
    evidence_photo_url VARCHAR(512) NOT NULL,
    evidence_sha256 VARCHAR(64) NOT NULL,
    idempotency_key UUID NOT NULL,
    created_by_account_id UUID NULL REFERENCES operator_accounts(id) ON DELETE SET NULL,
    trace_id VARCHAR(64) NULL,

    -- Restricciones de Integridad de Dominio (CHECK CONSTRAINTS)
    CONSTRAINT ck_fuel_transactions_vehicle_plate_required
        CHECK (operator_type != 'CHOFER' OR (vehicle_plate IS NOT NULL AND length(trim(vehicle_plate)) > 0)),
    CONSTRAINT ck_fuel_transactions_volume_positive
        CHECK (volume_liters > 0),
    CONSTRAINT ck_fuel_transactions_purpose_on_discharge
        CHECK (transaction_type = 'CARGA' OR (purpose IS NOT NULL AND length(trim(purpose)) > 0)),
    CONSTRAINT ck_fuel_transactions_tank_final_level_non_negative
        CHECK (tank_final_level >= 0)
);

-- Índices B-Tree para búsquedas frecuentes, paginación por cursor y analítica
CREATE UNIQUE INDEX IF NOT EXISTS uq_fuel_transactions_idempotency_key
    ON fuel_transactions USING btree (idempotency_key);

CREATE INDEX IF NOT EXISTS idx_fuel_transactions_timestamp_desc
    ON fuel_transactions USING btree (timestamp DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_fuel_transactions_transaction_type
    ON fuel_transactions USING btree (transaction_type);

CREATE INDEX IF NOT EXISTS idx_fuel_transactions_operator_type
    ON fuel_transactions USING btree (operator_type);

CREATE INDEX IF NOT EXISTS idx_fuel_transactions_operator_name
    ON fuel_transactions USING btree (operator_name);
