-- ============================================================================
-- Esquema PostgreSQL para cPanel (phpPgAdmin / psql) - Control de Combustible
-- Base de datos objetivo: vencatal_gasoil_db
-- Usuario cPanel:         vencatal_gasoil_user
--
-- NOTA: No requiere permisos de superusuario ni extensiones externas.
-- El backend Python tambien crea/verifica estas tablas automaticamente al iniciar.
-- ============================================================================

CREATE TABLE IF NOT EXISTS operator_accounts (
    id VARCHAR(36) PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    full_name VARCHAR(100) NOT NULL,
    role VARCHAR(32) NOT NULL DEFAULT 'OPERADOR_INTERNO',
    hashed_password VARCHAR(255) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_operator_role CHECK (role IN ('OPERADOR_INTERNO', 'CHOFER', 'ADMINISTRADOR'))
);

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
    trace_id VARCHAR(64) NULL,
    CONSTRAINT ck_tx_type CHECK (transaction_type IN ('CARGA', 'DESCARGA')),
    CONSTRAINT ck_tx_operator_type CHECK (operator_type IN ('OPERADOR_INTERNO', 'CHOFER', 'ADMINISTRADOR')),
    CONSTRAINT ck_tx_volume_positive CHECK (volume_liters > 0),
    CONSTRAINT ck_tx_tank_non_negative CHECK (tank_final_level >= 0)
);

CREATE TABLE IF NOT EXISTS system_kv_cache (
    key VARCHAR(255) PRIMARY KEY,
    value TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

-- Migracion automatica idempotente si la base `vencatal_gasoil_db` tenia tablas previas con tipos UUID / ENUM
DO $$
DECLARE
    fk_rec RECORD;
BEGIN
    FOR fk_rec IN
        SELECT constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = current_schema()
          AND table_name = 'fuel_transactions'
          AND constraint_type = 'FOREIGN KEY'
    LOOP
        EXECUTE format('ALTER TABLE fuel_transactions DROP CONSTRAINT IF EXISTS %I', fk_rec.constraint_name);
    END LOOP;

    ALTER TABLE fuel_transactions DROP CONSTRAINT IF EXISTS ck_fuel_transactions_vehicle_plate_required;
    ALTER TABLE fuel_transactions DROP CONSTRAINT IF EXISTS ck_fuel_transactions_purpose_on_discharge;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'operator_accounts'
          AND column_name = 'id' AND data_type = 'uuid'
    ) THEN
        ALTER TABLE operator_accounts ALTER COLUMN id DROP DEFAULT;
        ALTER TABLE operator_accounts ALTER COLUMN id TYPE VARCHAR(36) USING id::text;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'operator_accounts'
          AND column_name = 'role' AND data_type = 'USER-DEFINED'
    ) THEN
        ALTER TABLE operator_accounts ALTER COLUMN role DROP DEFAULT;
        ALTER TABLE operator_accounts ALTER COLUMN role TYPE VARCHAR(32) USING role::text;
        ALTER TABLE operator_accounts ALTER COLUMN role SET DEFAULT 'OPERADOR_INTERNO';
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'fuel_transactions'
          AND column_name = 'id' AND data_type = 'uuid'
    ) THEN
        ALTER TABLE fuel_transactions ALTER COLUMN id DROP DEFAULT;
        ALTER TABLE fuel_transactions ALTER COLUMN id TYPE VARCHAR(36) USING id::text;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'fuel_transactions'
          AND column_name = 'transaction_type' AND data_type = 'USER-DEFINED'
    ) THEN
        ALTER TABLE fuel_transactions ALTER COLUMN transaction_type TYPE VARCHAR(16) USING transaction_type::text;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'fuel_transactions'
          AND column_name = 'operator_type' AND data_type = 'USER-DEFINED'
    ) THEN
        ALTER TABLE fuel_transactions ALTER COLUMN operator_type TYPE VARCHAR(32) USING operator_type::text;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'fuel_transactions'
          AND column_name = 'idempotency_key' AND data_type = 'uuid'
    ) THEN
        ALTER TABLE fuel_transactions ALTER COLUMN idempotency_key TYPE VARCHAR(36) USING idempotency_key::text;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'fuel_transactions'
          AND column_name = 'created_by_account_id' AND data_type = 'uuid'
    ) THEN
        ALTER TABLE fuel_transactions ALTER COLUMN created_by_account_id TYPE VARCHAR(36) USING created_by_account_id::text;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'fuel_transactions'
          AND column_name = 'tank_id'
    ) THEN
        ALTER TABLE fuel_transactions ADD COLUMN tank_id VARCHAR(32) NOT NULL DEFAULT 'TANQUE_1';
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_fuel_tx_ts_desc ON fuel_transactions (timestamp DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_fuel_tx_type ON fuel_transactions (transaction_type);
CREATE INDEX IF NOT EXISTS idx_fuel_tx_op_type ON fuel_transactions (operator_type);
CREATE INDEX IF NOT EXISTS idx_kv_expires_at ON system_kv_cache (expires_at);

-- Cuentas semilla iniciales (PBKDF2-HMAC-SHA256, 260.000 iteraciones):
--   1) admin_general  / GasoilAdmin#2026! (ADMINISTRADOR)
--   2) operador_patio / GasoilPatio#2026! (OPERADOR_INTERNO)
INSERT INTO operator_accounts (id, username, full_name, role, hashed_password, is_active, created_at)
VALUES
    (
        '01a19c64-12a5-7acb-a58a-565f452d6cb1',
        'admin_general',
        'Administrador General de Telemetría',
        'ADMINISTRADOR',
        'pbkdf2_sha256$260000$5fd1fe200015aedae9d4e7236a0bd0ba$c955b633e0100c9592d9df9b949c5bbd8cc09e3c637828a630c017c9dd404984',
        TRUE,
        CURRENT_TIMESTAMP
    ),
    (
        '01a19c64-1302-7f75-93ca-fab2015ad804',
        'operador_patio',
        'Carlos Mendoza (Supervisor Patio)',
        'OPERADOR_INTERNO',
        'pbkdf2_sha256$260000$2fc6dd327179f89e46888d9c77057322$40c5e3365494fa295b9936266d5dbc3a3eecae927e2054f97413dcff1d1105b7',
        TRUE,
        CURRENT_TIMESTAMP
    )
ON CONFLICT (username) DO UPDATE
SET hashed_password = EXCLUDED.hashed_password
WHERE operator_accounts.hashed_password LIKE '$argon2%';


