# Control de Combustible Vencatalyst (Edición Nativa cPanel)

Sistema corporativo de telemetría, inventario volumétrico, auditoría fotográfica inmutable y operación Offline-First (PWA) para recepción y despacho de Gasoil, reestructurado desde cero siguiendo la arquitectura probada en producción para **CloudLinux Phusion Passenger + LiteSpeed Web Server en cPanel**.

---

## 1. Estructura del Proyecto (Lista para comprimir y subir a cPanel)

Todo el sistema se aloja directamente dentro del **Document Root** del subdominio (`/home/vencatal/combustible.vencatalyst.com.ve`):

```text
Control_Combustible/
├── .htaccess                     # Reglas Apache/LiteSpeed (seguridad, caché, PWA y respeto de /api y /media)
├── .cpanelignore                 # Exclusiones para despliegues limpios en cPanel
├── index.html                    # Aplicación Web Corporativa (Login, Patio y Panel Admin RBAC)
├── manifest.json                 # Manifiesto PWA instalable
├── sw.js                         # Service Worker Offline-First (App Shell sin CDN externo)
├── assets/
│   ├── css/styles.css            # Hoja de estilos compilada y minificada (cero dependencias externas)
│   ├── images/                   # Logo corporativo Vencatalyst e íconos vectoriales PWA
│   └── js/
│       ├── offline.js            # UUIDv7, compresión WebP (< 500 KB), IndexedDB y cola FIFO Backoff
│       ├── api.js                # Cliente HTTP con cookies HttpOnly y refresco automático en 401
│       └── app.js                # Controlador de vistas, cálculo de tanque y panel administrativo
├── media/
│   └── .htaccess                 # Almacén estático de evidencias fotográficas (ejecución de scripts bloqueada)
├── api/                          # Aplicación Python WSGI pura (montada en /api en Setup Python App)
│   ├── .htaccess                 # Protección de código fuente (sin PassengerPython manual)
│   ├── .env.example              # Plantilla de configuración de base de datos y secretos
│   ├── passenger_wsgi.py         # Punto de entrada WSGI sin recursividad
│   ├── wsgi_app.py               # Enrutador síncrono PEP-3333 (Auth, Transacciones, Balance y Admin RBAC)
│   ├── config.py                 # Lector .env UTF-8 en memoria (inmune a locales ASCII) y bitácora segura
│   ├── auth.py                   # PBKDF2-HMAC-SHA256 + Tokens firmados HMAC-SHA256 en cookies HttpOnly
│   ├── db.py                     # Conexiones cortas por petición (PostgreSQL pg8000 / MySQL PyMySQL / SQLite3)
│   ├── media_utils.py            # Inspección de Magic Bytes, WebP con Pillow y hash SHA-256
│   ├── uuid7.py                  # Generador monotónico UUIDv7 RFC 9562 (fork-safe)
│   └── requirements.txt          # 3 paquetes ligeros en Python puro + Pillow (sin compilación Rust)
└── database/
    ├── .htaccess                 # Bloqueo de descarga HTTP de esquemas SQL
    ├── postgresql_cpanel_schema.sql  # Esquema PostgreSQL para phpPgAdmin (sin superusuario)
    └── mysql_cpanel_schema.sql       # Esquema alternativo MySQL/MariaDB para phpMyAdmin
```

> **Importante al comprimir para subir a cPanel:** Comprima e incluya únicamente los archivos de producción anteriores (`index.html`, `manifest.json`, `sw.js`, `.htaccess`, `assets/`, `media/`, `api/`, `database/`). **No incluya** las carpetas locales `grupo_nouma/` (referencia), `tests/` ni `cli.py`.

---

## 2. Errores Previos de cPanel Resueltos de Raíz

1. **Cero `RecursionError` en `passenger_wsgi.py`:** Eliminado `importlib.util` / `load_source`; `api/passenger_wsgi.py` importa directamente `from wsgi_app import application`.
2. **Cero `UnicodeEncodeError` (`'ascii' codec can't encode character`):** `api/config.py` lee `api/.env` en UTF-8 hacia un diccionario en memoria sin escribir cadenas con tildes en `os.environ` y registra bitácoras en UTF-8 en `api/data/gasoil_api.log` sin escribir caracteres no-ASCII en `sys.stderr`.
3. **Cero conflicto de contexto LiteSpeed (`Unexpected, App BaseUri: /api/`):** Al ubicar `api/` **dentro** del Document Root (`combustible.vencatalyst.com.ve/api`), el `App Root` y el `App BaseUri` coinciden exactamente con el VirtualHost de LiteSpeed.
4. **Cero error `lswsgi_wrapper` por versión de Python:** `api/.htaccess` no fija rutas manuales de `virtualenv`; cPanel `Setup Python App` inyecta automáticamente el entorno virtual exacto seleccionado.
5. **Cero `ImportError` entre archivos WSGI:** Punto de entrada claro y único (`passenger_wsgi.py` -> `wsgi_app.py`).
6. **Cero `Request Timeout` ni bloqueos tras `signal: 15` (`SIGTERM`):** Eliminados `FastAPI` asíncrono, puentes `a2wsgi`, hilos `asyncio` persistentes y pools de sockets colgados tras `os.fork()`. El backend es 100% WSGI síncrono y abre/cierra la conexión SQL de forma determinista en cada petición (`timeout=5s`).

---

## 3. Pasos de Despliegue desde Cero en cPanel

### Paso 1: Subir los archivos al Document Root
1. En **Administrador de Archivos (File Manager)** de cPanel, abra `/home/vencatal/combustible.vencatalyst.com.ve` (limpiando restos de despliegues anteriores).
2. Suba y extraiga los archivos del proyecto de modo que `index.html`, `.htaccess`, `assets/`, `media/` y `api/` queden directamente dentro de `/home/vencatal/combustible.vencatalyst.com.ve/`.

### Paso 2: Configurar Variables de Entorno (`api/.env`)
1. Dentro de `/home/vencatal/combustible.vencatalyst.com.ve/api/`, copie `.env.example` con el nombre `.env`.
2. Edite `api/.env` con los datos de su base de datos en cPanel:
   - **Para PostgreSQL (recomendado, ya creado en cPanel):**
     ```env
     DB_ENGINE=postgresql
     DB_HOST=localhost
     DB_PORT=5432
     DB_NAME=vencatal_gasoil_db
     DB_USER=vencatal_gasoil_user
     DB_PASSWORD=SU_CLAVE_POSTGRESQL
     GASOIL_SECRET_KEY=
     COOKIE_SECURE=true
     ```
     *(Si deja `GASOIL_SECRET_KEY=` vacío, el sistema genera y persiste automáticamente una clave criptográfica aleatoria de 256 bits en `api/data/.secret_key`).*
   - *(Opcional)* Si prefiere MySQL (`DB_ENGINE=mysql`) o SQLite inmediato sin servidor externo (`DB_ENGINE=sqlite`), basta con cambiar `DB_ENGINE`.
   - *(Opcional)* Puede ejecutar `database/postgresql_cpanel_schema.sql` en **phpPgAdmin**, o dejar que el propio backend cree/migre e inicialice las tablas y usuarios semilla automáticamente en la primera petición.

### Paso 3: Crear la Aplicación Python en cPanel (`Setup Python App`)
1. En cPanel, abra **Setup Python App** y pulse **Create Application**:
   - **Python version:** `3.11` o `3.12` (cualquiera disponible en su servidor; el código soporta 3.9 a 3.13+).
   - **Application root:** `combustible.vencatalyst.com.ve/api`
   - **Application URL:** Seleccione `combustible.vencatalyst.com.ve` y escriba `api` en la subruta (`combustible.vencatalyst.com.ve/api`).
   - **Application startup file:** `passenger_wsgi.py`
   - **Application Entry point:** `application`
2. Pulse **Create**.
3. En la sección **Configuration files**, escriba `requirements.txt`, pulse **Add** y luego **Run Pip Install** (instalará únicamente `pg8000`, `PyMySQL` y `Pillow`, sin compiladores C/Rust).
4. Pulse **Restart**.

### Paso 4: Verificación Inmediata
1. Visite `https://combustible.vencatalyst.com.ve/api/health` &rarr; debe responder JSON `"status": "healthy"`.
2. Visite `https://combustible.vencatalyst.com.ve/` e inicie sesión con las credenciales iniciales (recuerde cambiarlas desde el Panel Administrativo tras el primer ingreso):
   - **Administrador:** `admin_general` / `GasoilAdmin#2026!`
   - **Operador de Patio:** `operador_patio` / `GasoilPatio#2026!`

---

## 4. Ejecución y Pruebas en Entorno Local

```bash
# Levantar servidor integrado local (Web estática + API en http://127.0.0.1:8000 con SQLite automático)
python api/wsgi_app.py

# Ejecutar suite completa de pruebas automatizadas
python -m pytest tests/ -v
```
