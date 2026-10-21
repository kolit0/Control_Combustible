# ⛽ Sistema de Telemetría Manual e Inventario de Combustible (Gasoil)

Arquitectura de **Monolito Modular (DDD)** con **Backend FastAPI + SQLAlchemy 2.0 (Async) + Pydantic v2** y **Frontend PWA Offline-First en Next.js 14 (App Router) + Tailwind CSS + Dexie.js + Zod**.

---

## 🏗️ Cumplimiento de las 4 Fases y Mejoras de Nivel Producción

### 📌 Fase 1: Arquitectura de Datos y Modelado (DDD, ACID, 3NF)
- **UUIDv7 Monotónico (RFC 9562 Sección 6.2)**: Generación thread-safe tanto en Python (`backend/app/core/uuid7.py`) como en TypeScript (`frontend/src/lib/uuid7.ts`) y en PostgreSQL (`uuid_generate_v7()` en `infra/postgres/init.sql`) con contador sub-milisegundo para garantizar ordenamiento lexicográfico estricto en ráfagas sin fragmentación de índices B-Tree.
- **Restricciones de Integridad en PostgreSQL 15+ (`fuel_transactions`)**:
  - `ck_fuel_transactions_vehicle_plate_required`: `CHECK (operator_type = 'OPERADOR_INTERNO' OR (vehicle_plate IS NOT NULL AND length(trim(vehicle_plate)) > 0))`
  - `ck_fuel_transactions_volume_positive`: `CHECK (volume_liters > 0)`
  - `ck_fuel_transactions_purpose_on_discharge`: `CHECK (transaction_type = 'CARGA' OR (purpose IS NOT NULL AND length(trim(purpose)) > 0))`
  - `uq_fuel_transactions_idempotency_key`: Índice único B-Tree sobre `idempotency_key`.

### 📌 Fase 2: Backend RESTful API (OpenAPI 3.1.0) y Procesamiento Multimedia
- **`POST /api/v1/transactions`**: Recibe `multipart/form-data` (JSON estructurado o campos individuales + archivo binario `evidence_photo`).
- **`GET /api/v1/transactions`**: Paginación basada en Cursor compuesto `(timestamp DESC, id DESC)` codificado en Base64 URL-safe con complejidad $O(1)$ y filtros de rango de fechas, tipo de transacción y operador.
- **`GET /api/v1/analytics/balance`**: Cálculo en tiempo real en PostgreSQL mediante funciones de agregación `SUM(CASE WHEN transaction_type = 'CARGA' THEN volume_liters ELSE 0 END)`.
- **Validación Multimedia Endurecida**:
  - Límite de 5MB en middleware (`PayloadSizeGuardMiddleware`) y lectura acotada.
  - Validación estricta de MIME type (`image/jpeg`, `image/png`, `image/webp`) + inspección de **Magic Bytes** binarios.
  - Protección contra **Decompression Bombs** (`Image.MAX_IMAGE_PIXELS = 25_000_000`), corrección de rotación EXIF móvil (`ImageOps.exif_transpose`), cálculo de hash **SHA-256** y almacenamiento en bucket S3/MinIO bajo `YYYY/MM/DD/<uuid>.webp`.

### 📌 Fase 3: Frontend PWA & Offline-First
- **Service Worker (`public/sw.js`) & App Shell**: Cacheo resiliente de recursos y soporte nativo para la API `Background Sync` (`fuel-sync-queue`).
- **IndexedDB vía Dexie.js (`frontend/src/lib/db.ts`)**: Tabla `sync_queue` para almacenar transacciones y Blobs WebP cuando `navigator.onLine === false` o ante caídas de red en el área de tanques.
- **Motor de Sincronización con Exponential Backoff + Full Jitter (`frontend/src/lib/sync-engine.ts`)**: Drena la cola en orden FIFO al recuperar red, diferenciando errores transitorios (`5xx`, `409`, `429`, red) de rechazos permanentes (`4xx` -> `DEAD_LETTER`).
- **Formulario Reactivo (`react-hook-form` + `Zod`)**:
  - Renderizado condicional estricto en el DOM: `"Placa del camión"` solo se monta cuando `operator_type === 'CHOFER'`; `"Motivo de uso"` solo se monta cuando `transaction_type === 'DESCARGA'`.
  - Captura con cámara trasera (`<input type="file" accept="image/*" capture="environment">`) y compresión en el Edge mediante `<canvas>` a formato **WebP < 500KB**.

### 📌 Fase 4: Seguridad Zero-Trust (OWASP Top 10) y Observabilidad
- **JWT Asimétrico (RS256) en Cookies HttpOnly**: Par de claves RSA-2048. Tokens entregados exclusivamente en cookies `HttpOnly`, `Secure`, `SameSite=Strict` (cero tokens en `localStorage`).
- **Silent Refresh con Rotación y Revocación JTI en Redis**: `POST /api/v1/auth/refresh` rota los tokens silenciosamente y revoca el `jti` anterior en Redis para impedir ataques de Replay.
- **Idempotencia 24h + Bloqueo Distribuido en Vuelo (`SET NX EX`)**: `X-Idempotency-Key` almacenado en Redis por 24 horas (`86400s`) con bloqueo atómico en vuelo (`409 Conflict`) para evitar condiciones de carrera concurrentes.
- **Rate Limiting en Redis**: 30 peticiones / minuto / IP en endpoints de transacciones con cabeceras `X-RateLimit-*`.
- **Observabilidad JSON & Trace ID**: Logs estructurados en JSON para ELK / Grafana Loki con propagación de `X-Trace-ID` desde el PWA hasta los comentarios SQL ejecutados por SQLAlchemy en PostgreSQL.

---

## 🚀 Ejecución Rápida

### 1. Con Docker Compose (Stack Completo: PostgreSQL 15 + Redis 7 + MinIO S3 + Backend + Frontend)
```bash
docker compose up --build -d
```

### 2. Ejecutar Pruebas Modulares del Backend (Pytest)
```bash
cd backend
./.venv/Scripts/pytest -v
```

