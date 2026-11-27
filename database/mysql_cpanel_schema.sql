-- ============================================================================
-- Esquema MySQL / MariaDB para cPanel (phpMyAdmin) - Control de Combustible
-- Alternativa opcional compatible si se configura DB_ENGINE=mysql en api/.env
-- ============================================================================

SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS operator_accounts (
    id VARCHAR(36) PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    full_name VARCHAR(100) NOT NULL,
    role VARCHAR(32) NOT NULL DEFAULT 'OPERADOR_INTERNO',
    hashed_password VARCHAR(255) NOT NULL,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS system_kv_cache (
    `key` VARCHAR(255) PRIMARY KEY,
    `value` TEXT NOT NULL,
    expires_at VARCHAR(40) NOT NULL,
    INDEX idx_kv_expires_at (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Cuentas semilla iniciales:
--   1) admin_general  / GasoilAdmin#2026! (ADMINISTRADOR)
--   2) operador_patio / GasoilPatio#2026! (OPERADOR_INTERNO)
INSERT IGNORE INTO operator_accounts (id, username, full_name, role, hashed_password, is_active, created_at)
VALUES
    (
        '01a19c64-12a5-7acb-a58a-565f452d6cb1',
        'admin_general',
        'Administrador General de Telemetría',
        'ADMINISTRADOR',
        'pbkdf2_sha256$260000$5fd1fe200015aedae9d4e7236a0bd0ba$c955b633e0100c9592d9df9b949c5bbd8cc09e3c637828a630c017c9dd404984',
        1,
        '2026-01-01T00:00:00.000000+00:00'
    ),
    (
        '01a19c64-1302-7f75-93ca-fab2015ad804',
        'operador_patio',
        'Carlos Mendoza (Supervisor Patio)',
        'OPERADOR_INTERNO',
        'pbkdf2_sha256$260000$2fc6dd327179f89e46888d9c77057322$40c5e3365494fa295b9936266d5dbc3a3eecae927e2054f97413dcff1d1105b7',
        1,
        '2026-01-01T00:00:00.000000+00:00'
    );

INSERT IGNORE INTO system_kv_cache (`key`, `value`, expires_at)
VALUES ('__tank_mutex__', '1', '9999-12-31T23:59:59.999999+00:00');


