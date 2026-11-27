"""Suite Integral de Pruebas Automatizadas para Control de Combustible (Edición cPanel WSGI).

Valida de extremo a extremo:
1. Ausencia de recursividad e importación limpia de `api/passenger_wsgi.py`.
2. Inmunidad ante `UnicodeEncodeError` bajo flujos ASCII estrictos (regresión de cPanel).
3. Ausencia total de archivos `.zip` y directivas `PassengerPython` forzadas.
4. Autenticación PBKDF2 + tokens HMAC HttpOnly, rotación, bloqueo de replay, logout y rate-limit.
5. Transacciones CARGA/DESCARGA, cálculo automático de tanque, invariantes de dominio e idempotencia.
6. Validación binaria de Magic Bytes (415), límite de 5 MB (413), conversión/almacenamiento y bloqueo de Path Traversal.
7. Paginación por Keyset Cursor determinista y filtros combinados.
8. RBAC Administrativo completo (verbos REST y subrutas POST compatibles con ModSecurity) y autoprotección.
9. Servidor HTTP en vivo + ejecución real por subproceso de `cli.py` + entrega de activos estáticos PWA.
"""

from __future__ import annotations

import base64
from decimal import Decimal
import io
import json
import os
from pathlib import Path
from socketserver import ThreadingMixIn
import subprocess
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError
from urllib.request import urlopen
import uuid
from wsgiref.simple_server import WSGIServer, make_server

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
API_DIR = PROJECT_ROOT / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

import config  # noqa: E402
import db  # noqa: E402
import passenger_wsgi  # noqa: E402
import wsgi_app  # noqa: E402

# PNG 16x16 válido real
VALID_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAI0lEQVR4nGP8Oo+bgRTARJJqhlENxAEmItXBwagGYgDJoQQAJekBvnP81TgAAAAASUVORK5CYII="
)

# WebP 16x16 válido real (compatible con Pillow y con validación de Magic Bytes)
VALID_WEBP_HEADER_BYTES = base64.b64decode(
    "UklGRj4AAABXRUJQVlA4IDIAAADQAQCdASoQABAAAUAiJaACdLoB+AADsAD+8Az//4rf8Vv+K3/8OU/9cB+cB+cB/KwAAA=="
)


class WSGITestClient:
    """Cliente de pruebas directo sobre PEP-3333 WSGI con soporte de cookies."""

    def __init__(self, app_callable=passenger_wsgi.application) -> None:
        self.app = app_callable
        self.cookies: Dict[str, str] = {}

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes = b"",
        json_body: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        https: bool = False,
        remote_addr: str = "127.0.0.1",
        use_request_uri_only: bool = False,
    ) -> Tuple[int, Dict[str, str], List[Tuple[str, str]], bytes]:
        if json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")

        if "?" in path:
            raw_path, query_string = path.split("?", 1)
        else:
            raw_path, query_string = path, ""

        req_headers = dict(headers or {})
        if json_body is not None and "Content-Type" not in req_headers:
            req_headers["Content-Type"] = "application/json; charset=utf-8"

        if self.cookies and "Cookie" not in req_headers:
            req_headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())

        environ: Dict[str, Any] = {
            "REQUEST_METHOD": method.upper(),
            "SCRIPT_NAME": "/api" if use_request_uri_only else "",
            "PATH_INFO": "" if use_request_uri_only else raw_path,
            "REQUEST_URI": path,
            "QUERY_STRING": query_string,
            "SERVER_NAME": "combustible.vencatalyst.com.ve",
            "SERVER_PORT": "443" if https else "80",
            "SERVER_PROTOCOL": "HTTP/1.1",
            "REMOTE_ADDR": remote_addr,
            "wsgi.version": (1, 0),
            "wsgi.url_scheme": "https" if https else "http",
            "wsgi.input": io.BytesIO(body),
            "wsgi.errors": io.StringIO(),
            "wsgi.multithread": True,
            "wsgi.multiprocess": True,
            "wsgi.run_once": False,
        }
        if body:
            environ["CONTENT_LENGTH"] = str(len(body))
        if https:
            environ["HTTPS"] = "on"

        for h_name, h_val in req_headers.items():
            upper = h_name.upper().replace("-", "_")
            if upper == "CONTENT_TYPE":
                environ["CONTENT_TYPE"] = h_val
            elif upper == "CONTENT_LENGTH":
                environ["CONTENT_LENGTH"] = h_val
            else:
                environ[f"HTTP_{upper}"] = h_val

        captured_status: List[str] = []
        captured_headers: List[Tuple[str, str]] = []

        def start_response(status: str, response_headers: List[Tuple[str, str]], exc_info=None):
            captured_status.append(status)
            captured_headers.extend(response_headers)
            return lambda _chunk: None

        chunks = list(self.app(environ, start_response))
        raw_resp = b"".join(chunks)
        status_code = int(captured_status[0].split(" ", 1)[0])

        # Actualizar jarra de cookies como haría un navegador real
        for k, v in captured_headers:
            if k.lower() == "set-cookie":
                first_pair = v.split(";", 1)[0].strip()
                if "=" in first_pair:
                    ck_name, ck_val = first_pair.split("=", 1)
                    if "Max-Age=0" in v or ck_val == "":
                        self.cookies.pop(ck_name, None)
                    else:
                        self.cookies[ck_name] = ck_val

        flat_headers = {k.lower(): v for k, v in captured_headers}
        return status_code, flat_headers, captured_headers, raw_resp

    def json(self, method: str, path: str, **kwargs) -> Tuple[int, Dict[str, str], Any]:
        code, flat_headers, _raw_h, raw = self.request(method, path, **kwargs)
        parsed = json.loads(raw.decode("utf-8")) if raw else None
        return code, flat_headers, parsed


def build_multipart_transaction(
    dto: Dict[str, Any],
    file_bytes: bytes = VALID_PNG_BYTES,
    filename: str = "contador.png",
    file_mime: str = "image/png",
) -> Tuple[bytes, str]:
    boundary = f"----TestBoundary{uuid.uuid4().hex}"
    buf = bytearray()
    buf.extend(f"--{boundary}\r\n".encode("ascii"))
    buf.extend(b'Content-Disposition: form-data; name="payload"\r\n\r\n')
    buf.extend(json.dumps(dto, ensure_ascii=False).encode("utf-8"))
    buf.extend(b"\r\n")

    buf.extend(f"--{boundary}\r\n".encode("ascii"))
    buf.extend(
        f'Content-Disposition: form-data; name="evidence_photo"; filename="{filename}"\r\n'.encode("utf-8")
    )
    buf.extend(f"Content-Type: {file_mime}\r\n\r\n".encode("ascii"))
    buf.extend(file_bytes)
    buf.extend(b"\r\n")
    buf.extend(f"--{boundary}--\r\n".encode("ascii"))
    return bytes(buf), f"multipart/form-data; boundary={boundary}"


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Aísla SQLite, media y .env por cada test sin contaminar archivos reales."""
    data_dir = tmp_path / "data"
    media_dir = tmp_path / "media"
    dotenv_file = tmp_path / ".env"
    data_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)

    dotenv_file.write_text(
        "\n".join(
            [
                "APP_ENV=testing",
                "DB_ENGINE=sqlite",
                f"SQLITE_PATH={data_dir / 'test_gasoil.sqlite3'}",
                f"LOCAL_MEDIA_PATH={media_dir / 'evidence'}",
                "SECRET_KEY=clave-secreta-de-prueba-corporativa-2026-segura",
                "LOGIN_RATE_LIMIT_PER_5MIN=4",
                "TX_RATE_LIMIT_PER_MIN=40",
                'DEFAULT_ADMIN_FULL_NAME="Administración General — Telemetría ÁÉÍÓÚ Ñ"',
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(config, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))

    config.load_dotenv_dict(str(dotenv_file), force=True)
    db.reset_db_init_state()
    yield {
        "tmp_path": tmp_path,
        "data_dir": data_dir,
        "media_dir": media_dir,
        "dotenv_file": dotenv_file,
    }
    db.reset_db_init_state()


# ============================================================================
# 1. Regresiones de Errores Históricos de cPanel y Estructura de Archivos
# ============================================================================
def test_workspace_cleanliness_no_zips_and_no_hardcoded_passenger_python():
    zip_files = [
        p
        for p in PROJECT_ROOT.rglob("*.zip")
        if ".git" not in p.parts
    ]
    assert zip_files == [], f"No deben existir archivos .zip en el proyecto: {zip_files}"

    api_htaccess = (PROJECT_ROOT / "api" / ".htaccess").read_text(encoding="utf-8")
    root_htaccess = (PROJECT_ROOT / ".htaccess").read_text(encoding="utf-8")
    assert "PassengerPython" not in api_htaccess
    assert "/home/vencatal/virtualenv" not in api_htaccess
    assert "PassengerPython" not in root_htaccess

    # Verificar que los artefactos obsoletos hayan sido eliminados o que la estructura nueva exista completa
    for required_rel in (
        "index.html",
        "manifest.json",
        "sw.js",
        ".htaccess",
        "assets/css/styles.css",
        "assets/js/offline.js",
        "assets/js/api.js",
        "assets/js/app.js",
        "api/passenger_wsgi.py",
        "api/wsgi_app.py",
        "database/postgresql_cpanel_schema.sql",
        "database/mysql_cpanel_schema.sql",
    ):
        assert (PROJECT_ROOT / required_rel).is_file(), f"Falta archivo esencial: {required_rel}"


def test_passenger_wsgi_no_recursion_and_litespeed_route_variants(isolated_env):
    client = WSGITestClient()

    for route in ("/health", "/api/health", "/api/v1/health", "/"):
        code, _h, data = client.json("GET", route)
        assert code == 200
        assert data["status"] == "healthy"
        assert data["database_backend"] == "sqlite"

    # Simular LiteSpeed pasando PATH_INFO vacío y ruta completa en REQUEST_URI
    code, _h, _raw_h, raw = client.request(
        "GET", "/api/v1/health", use_request_uri_only=True
    )
    assert code == 200
    assert json.loads(raw.decode("utf-8"))["status"] == "healthy"


def test_ascii_stderr_and_utf8_dotenv_never_raise_unicode_encode_error(isolated_env, monkeypatch):
    """Reproduce exactamente el locale ASCII estricto de CloudLinux/LiteSpeed."""
    strict_ascii_stderr = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    monkeypatch.setattr(sys, "stderr", strict_ascii_stderr)

    # Recargar .env con tildes, eñes y símbolos fuera de ASCII
    env_path = isolated_env["dotenv_file"]
    config.load_dotenv_dict(str(env_path), force=True)
    assert "Ñ" in config.get_env("DEFAULT_ADMIN_FULL_NAME")
    assert "DEFAULT_ADMIN_FULL_NAME" not in os.environ

    # Escribir log con caracteres no-ASCII mientras sys.stderr es estrictamente ASCII
    config.safe_log("ERROR", "Fallo simulado en camión #7: válvula crítica con presión áéíóú ñ", {"camión": "Ñ-01"})

    client = WSGITestClient()
    code, _h, profile = client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )
    assert code == 200
    assert "Ñ" in profile["full_name"]


# ============================================================================
# 2. Autenticación, Rotación de Refresh Token, Logout y Fuerza Bruta
# ============================================================================
def test_auth_lifecycle_refresh_replay_protection_and_logout(isolated_env):
    client = WSGITestClient()

    # Acceso sin sesión debe devolver 401
    code, _, _ = client.json("GET", "/api/v1/auth/me")
    assert code == 401

    # Login con HTTPS activo para verificar bandera Secure en cookies
    code, _flat, raw_headers, raw_body = client.request(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "operador_patio", "password": "GasoilPatio#2026!"},
        https=True,
    )
    assert code == 200
    profile = json.loads(raw_body.decode("utf-8"))
    assert profile["username"] == "operador_patio"
    assert profile["role"] == "OPERADOR_INTERNO"

    set_cookies = [v for k, v in raw_headers if k.lower() == "set-cookie"]
    assert len(set_cookies) == 2
    assert all("HttpOnly" in c and "SameSite=Lax" in c and "Secure" in c for c in set_cookies)

    first_refresh_token = client.cookies["gasoil_refresh_token"]

    # /auth/me autenticado por cookie
    code, _, me = client.json("GET", "/api/v1/auth/me")
    assert code == 200
    assert me["username"] == "operador_patio"

    # Rotación de Refresh Token
    code, _, refreshed = client.json("POST", "/api/v1/auth/refresh", https=True)
    assert code == 200
    assert refreshed["username"] == "operador_patio"
    second_refresh_token = client.cookies["gasoil_refresh_token"]
    assert second_refresh_token != first_refresh_token

    # Replay del primer refresh token ya rotado debe ser rechazado con 401
    replay_client = WSGITestClient()
    replay_client.cookies["gasoil_refresh_token"] = first_refresh_token
    code, _, err = replay_client.json("POST", "/api/v1/auth/refresh")
    assert code == 401
    assert err["code"] == "REFRESH_TOKEN_REVOKED"

    # Logout revoca JTI inmediatamente
    old_access = client.cookies["gasoil_access_token"]
    code, _, _ = client.json("POST", "/api/v1/auth/logout")
    assert code == 200

    stolen_client = WSGITestClient()
    code, _, _ = stolen_client.json(
        "GET",
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {old_access}"},
    )
    assert code == 401


def test_login_brute_force_rate_limit(isolated_env):
    client = WSGITestClient()
    for _ in range(4):
        code, _, _ = client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "admin_general", "password": "ClaveIncorrecta999"},
            remote_addr="10.20.30.40",
        )
        assert code == 401

    # El 5to intento supera LOGIN_RATE_LIMIT_PER_5MIN=4
    code, headers, err = client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "ClaveIncorrecta999"},
        remote_addr="10.20.30.40",
    )
    assert code == 429
    assert err["code"] == "LOGIN_RATE_LIMITED"
    assert int(headers["retry-after"]) > 0


# ============================================================================
# 3. Transacciones, Balance Volumétrico, Invariantes, Idempotencia y Seguridad Media
# ============================================================================
def test_transactions_volumetric_balance_invariants_and_idempotency(isolated_env):
    client = WSGITestClient()
    code, _, _ = client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )
    assert code == 200

    # Balance inicial en cero
    code, _, bal0 = client.json("GET", "/api/v1/analytics/balance")
    assert code == 200
    assert bal0["total_loaded_liters"] == 0.0
    assert bal0["last_reported_tank_level_liters"] == 0.0

    # 1) CARGA de 5000.50 L con cálculo automático de tanque
    idem_carga = str(uuid.uuid4())
    body, ctype = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": "5000.50",
            "purpose": "Recepción Cisterna Guía #9001",
        }
    )
    code, headers, tx1 = client.json(
        "POST",
        "/api/v1/transactions",
        body=body,
        headers={"Content-Type": ctype, "X-Idempotency-Key": idem_carga},
    )
    assert code == 201
    assert headers["x-idempotency-replayed"] == "false"
    assert tx1["volume_liters"] == 5000.5
    assert tx1["tank_final_level"] == 5000.5

    # Reintento con la misma X-Idempotency-Key NO duplica litros y devuelve 200
    code_rep, headers_rep, tx1_rep = client.json(
        "POST",
        "/api/v1/transactions",
        body=body,
        headers={"Content-Type": ctype, "X-Idempotency-Key": idem_carga},
    )
    assert code_rep == 200
    assert headers_rep["x-idempotency-replayed"] == "true"
    assert tx1_rep["id"] == tx1["id"]

    # 2) Validaciones de dominio: CHOFER sin placa -> 422; DESCARGA sin motivo -> 422; volumen <= 0 -> 422
    bad_cases = [
        {
            "transaction_type": "DESCARGA",
            "operator_type": "CHOFER",
            "operator_name": "Pedro Chofer",
            "volume_liters": 100,
            "purpose": "Ruta Valencia",
        },
        {
            "transaction_type": "DESCARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": 100,
        },
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": -5,
        },
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": "NaN",
        },
    ]
    for invalid_dto in bad_cases:
        b_bad, ct_bad = build_multipart_transaction(invalid_dto)
        c_bad, _, _ = client.json(
            "POST",
            "/api/v1/transactions",
            body=b_bad,
            headers={"Content-Type": ct_bad, "X-Idempotency-Key": str(uuid.uuid4())},
        )
        assert c_bad == 422

    # 3) DESCARGA válida de 1250.25 L por CHOFER con placa en minúsculas -> normalizada a mayúsculas
    b_desc, ct_desc = build_multipart_transaction(
        {
            "transaction_type": "DESCARGA",
            "operator_type": "CHOFER",
            "operator_name": "José Gregorio Pérez",
            "vehicle_plate": "a45-bc1d",
            "volume_liters": 1250.25,
            "purpose": "Despacho a Generador Eléctrico Planta Sur",
        },
        file_bytes=VALID_WEBP_HEADER_BYTES,
        filename="evidencia.webp",
        file_mime="image/webp",
    )
    code, _, tx2 = client.json(
        "POST",
        "/api/v1/transactions",
        body=b_desc,
        headers={"Content-Type": ct_desc, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert code == 201
    assert tx2["vehicle_plate"] == "A45-BC1D"
    assert tx2["tank_final_level"] == 3750.25

    # 4) Verificar Balance SQL exacto
    code, _, bal = client.json("GET", "/api/v1/analytics/balance")
    assert code == 200
    assert Decimal(str(bal["total_loaded_liters"])) == Decimal("5000.50")
    assert Decimal(str(bal["total_discharged_liters"])) == Decimal("1250.25")
    assert Decimal(str(bal["theoretical_balance_liters"])) == Decimal("3750.25")
    assert Decimal(str(bal["last_reported_tank_level_liters"])) == Decimal("3750.25")
    assert Decimal(str(bal["discrepancy_liters"])) == Decimal("0.00")
    assert bal["total_transactions_count"] == 2

    # 5) Bloqueo en vuelo (409 Conflict) cuando la clave está bloqueada concurrentemente
    inflight_key = str(uuid.uuid4())
    db.kv_set_nx(f"idempotency:lock:{inflight_key}", "worker-1", 60)
    code_lock, _, err_lock = client.json(
        "POST",
        "/api/v1/transactions",
        body=b_desc,
        headers={"Content-Type": ct_desc, "X-Idempotency-Key": inflight_key},
    )
    assert code_lock == 409
    assert err_lock["code"] == "IDEMPOTENCY_REQUEST_IN_FLIGHT"


def test_media_security_magic_bytes_size_cap_and_path_traversal(isolated_env):
    client = WSGITestClient()
    client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )

    # Archivo PHP/ejecutable disfrazado como JPEG -> 415 Unsupported Media Type
    fake_jpg, ctype = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Operador",
            "volume_liters": 50,
        },
        file_bytes=b"<?php system($_GET['cmd']); ?>",
        filename="trampa.jpg",
        file_mime="image/jpeg",
    )
    code, _, err = client.json(
        "POST",
        "/api/v1/transactions",
        body=fake_jpg,
        headers={"Content-Type": ctype, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert code == 415
    assert err["code"] == "UNSUPPORTED_MEDIA_TYPE"

    # Carga mayor a 5 MB -> 413 Payload Too Large
    oversized = b"x" * (5 * 1024 * 1024 + 256)
    code_big, _, err_big = client.json(
        "POST",
        "/api/v1/transactions",
        body=oversized,
        headers={"Content-Type": "multipart/form-data; boundary=abc", "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert code_big == 413
    assert err_big["code"] == "PAYLOAD_TOO_LARGE"

    # Subida JSON Base64 válida y lectura segura de evidencia
    code_ok, _, tx_ok = client.json(
        "POST",
        "/api/v1/transactions",
        json_body={
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Supervisor",
            "volume_liters": 250,
            "evidence_base64": "data:image/png;base64," + base64.b64encode(VALID_PNG_BYTES).decode("ascii"),
        },
        headers={"X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert code_ok == 201
    ev_code, ev_headers, _, ev_bytes = client.request("GET", tx_ok["evidence_photo_url"])
    assert ev_code == 200
    assert ev_headers["x-content-type-options"] == "nosniff"
    assert len(ev_bytes) > 16

    # Ataques de Path Traversal deben devolver 404
    for traversal in (
        "/api/v1/evidence/../../api/config.py",
        "/api/v1/transactions/evidence/..%2F..%2F.env",
        "/api/v1/evidence/..\\..\\api\\wsgi_app.py",
    ):
        tr_code, _, _ = client.json("GET", traversal)
        assert tr_code == 404


# ============================================================================
# 4. Paginación por Keyset Cursor y Administración Corporativa RBAC
# ============================================================================
def test_cursor_pagination_and_corrupt_cursor_handling(isolated_env):
    client = WSGITestClient()
    client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )

    # Insertar 5 transacciones (incluyendo 2 con el mismo client_timestamp para probar desempate por UUID)
    timestamps = [
        "2026-05-01T10:00:00Z",
        "2026-05-01T10:05:00Z",
        "2026-05-01T10:05:00Z",
        "2026-05-01T10:10:00Z",
        "2026-05-01T10:15:00Z",
    ]
    created_ids = []
    for idx, ts in enumerate(timestamps):
        b, ct = build_multipart_transaction(
            {
                "transaction_type": "CARGA",
                "operator_type": "OPERADOR_INTERNO",
                "operator_name": f"Operador {idx}",
                "volume_liters": 100 + idx,
                "client_timestamp": ts,
            }
        )
        c, _, tx = client.json(
            "POST",
            "/api/v1/transactions",
            body=b,
            headers={"Content-Type": ct, "X-Idempotency-Key": str(uuid.uuid4())},
        )
        assert c == 201
        created_ids.append(tx["id"])

    # Recorrer páginas de 2 en 2
    collected: List[str] = []
    cursor: Optional[str] = None
    for _ in range(4):
        qs = "?limit=2" + (f"&cursor={cursor}" if cursor else "")
        c, _, page = client.json("GET", f"/api/v1/transactions{qs}")
        assert c == 200
        collected.extend(item["id"] for item in page["items"])
        if not page["has_more"]:
            break
        cursor = page["next_cursor"]
        assert cursor is not None

    assert len(collected) == 5
    assert len(set(collected)) == 5

    # Cursor corrupto debe responder 400
    c_bad, _, err_bad = client.json("GET", "/api/v1/transactions?cursor=cursor_corrupto_123")
    assert c_bad == 400
    assert err_bad["code"] == "INVALID_PAGINATION_CURSOR"


def test_rbac_admin_endpoints_and_self_protection(isolated_env):
    op_client = WSGITestClient()
    op_client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "operador_patio", "password": "GasoilPatio#2026!"},
    )
    # Operador ordinario bloqueado con 403
    assert op_client.json("GET", "/api/v1/admin/operators")[0] == 403
    assert op_client.json("GET", "/api/v1/admin/transactions/all")[0] == 403

    admin_client = WSGITestClient()
    c, _, admin_me = admin_client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )
    assert c == 200
    admin_id = admin_me["id"]

    # Autoprotección: Admin no puede suspenderse, degradarse ni eliminarse a sí mismo
    assert admin_client.json("POST", f"/api/v1/admin/operators/{admin_id}/toggle-active")[0] == 400
    assert (
        admin_client.json(
            "POST",
            f"/api/v1/admin/operators/{admin_id}/update",
            json_body={"role": "CHOFER"},
        )[0]
        == 400
    )
    assert admin_client.json("POST", f"/api/v1/admin/operators/{admin_id}/delete")[0] == 400

    # Crear chofer nuevo
    c_new, _, chofer = admin_client.json(
        "POST",
        "/api/v1/admin/operators",
        json_body={
            "username": "chofer_cisterna_01",
            "full_name": "Ramón Bolívar",
            "role": "CHOFER",
            "password": "ChoferSeguro#2026",
        },
    )
    assert c_new == 201
    chofer_id = chofer["id"]

    # Duplicado -> 409
    c_dup, _, _ = admin_client.json(
        "POST",
        "/api/v1/admin/operators",
        json_body={
            "username": "chofer_cisterna_01",
            "full_name": "Otro",
            "role": "CHOFER",
            "password": "ChoferSeguro#2026",
        },
    )
    assert c_dup == 409

    # Actualizar vía subruta POST ModSecurity-safe
    c_upd, _, updated = admin_client.json(
        "POST",
        f"/api/v1/admin/operators/{chofer_id}/update",
        json_body={"full_name": "Ramón Bolívar (Unidad Pesada)", "password": "NuevaClave#2026"},
    )
    assert c_upd == 200
    assert updated["full_name"] == "Ramón Bolívar (Unidad Pesada)"

    # Suspender cuenta -> ya no puede iniciar sesión
    c_tog, _, toggled = admin_client.json(
        "POST", f"/api/v1/admin/operators/{chofer_id}/toggle-active"
    )
    assert c_tog == 200
    assert toggled["is_active"] is False

    chofer_client = WSGITestClient()
    assert (
        chofer_client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "chofer_cisterna_01", "password": "NuevaClave#2026"},
        )[0]
        == 401
    )

    # Reactivar, registrar una maniobra y luego eliminar cuenta (preservando historial inmutable)
    admin_client.json("POST", f"/api/v1/admin/operators/{chofer_id}/toggle-active")
    assert (
        chofer_client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "chofer_cisterna_01", "password": "NuevaClave#2026"},
        )[0]
        == 200
    )

    b_ch, ct_ch = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "CHOFER",
            "operator_name": "Ramón Bolívar",
            "vehicle_plate": "C99-XY1",
            "volume_liters": 800,
        }
    )
    assert (
        chofer_client.json(
            "POST",
            "/api/v1/transactions",
            body=b_ch,
            headers={"Content-Type": ct_ch, "X-Idempotency-Key": str(uuid.uuid4())},
        )[0]
        == 201
    )

    c_del, _, _ = admin_client.json("POST", f"/api/v1/admin/operators/{chofer_id}/delete")
    assert c_del == 200

    # La maniobra histórica permanece intacta en auditoría
    c_all, _, all_tx = admin_client.json("GET", "/api/v1/admin/transactions/all")
    assert c_all == 200
    assert len(all_tx) == 1
    assert all_tx[0]["vehicle_plate"] == "C99-XY1"


# ============================================================================
# 5. Servidor HTTP Integrado + CLI End-to-End + Seguridad de Archivos Estáticos
# ============================================================================
class _QuietThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def test_live_http_static_assets_and_cli_end_to_end(isolated_env):
    server = make_server("127.0.0.1", 0, wsgi_app.dev_static_and_api_app, server_class=_QuietThreadingWSGIServer)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    try:
        # 1. Verificar entrega estática del frontend PWA
        for asset_path, expected_snippet in (
            ("/", b"Control de Combustible"),
            ("/manifest.json", b"Vencatalyst Gasoil"),
            ("/sw.js", b"vencatalyst-gasoil-shell"),
            ("/assets/css/styles.css", b"background-color"),
            ("/assets/js/app.js", b"escapeHtml"),
        ):
            with urlopen(f"{base_url}{asset_path}", timeout=5) as resp:
                assert resp.status == 200
                assert expected_snippet in resp.read()

        # 2. Verificar bloqueo de rutas internas sensibles (incluyendo cli.py, README.md y dotfiles)
        for blocked in (
            "/api/wsgi_app.py",
            "/database/postgresql_cpanel_schema.sql",
            "/cli.py",
            "/README.md",
            "/.htaccess",
        ):
            with pytest.raises(HTTPError) as exc_info:
                urlopen(f"{base_url}{blocked}", timeout=5)
            assert exc_info.value.code in (403, 404)

        # Verificar que /favicon.ico sirve el icono vectorial corporativo (200 OK) en vez de HTML
        with urlopen(f"{base_url}/favicon.ico", timeout=5) as fav_resp:
            assert fav_resp.status == 200
            assert b"<svg" in fav_resp.read()

        # 3. Ejecutar CLI real por subproceso contra el servidor HTTP vivo
        cli_env = os.environ.copy()
        cli_env["GASOIL_API_URL"] = f"{base_url}/api/v1"
        cli_env["GASOIL_SESSION_FILE"] = str(isolated_env["tmp_path"] / "cli_session.json")

        def run_cli(*cli_args: str) -> subprocess.CompletedProcess:
            return subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "cli.py"), *cli_args],
                env=cli_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                check=False,
            )

        r_login = run_cli("login", "-u", "admin_general", "-p", "GasoilAdmin#2026!")
        assert r_login.returncode == 0, r_login.stderr

        r_who = run_cli("whoami")
        assert r_who.returncode == 0
        assert "admin_general" in r_who.stdout

        r_reg = run_cli("register", "--type", "CARGA", "--volume", "1800.5")
        assert r_reg.returncode == 0, r_reg.stderr

        r_bal = run_cli("balance")
        assert r_bal.returncode == 0
        assert "1,800.50 L" in r_bal.stdout

        r_list = run_cli("list", "--limit", "5")
        assert r_list.returncode == 0
        assert "CARGA" in r_list.stdout

        r_out = run_cli("logout")
        assert r_out.returncode == 0
    finally:
        server.shutdown()
        server.server_close()


def test_over_discharge_clamping_discrepancy_and_pg_legacy_column_adapters(isolated_env, monkeypatch):
    client = WSGITestClient()
    client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )

    # Descarga mayor al nivel actual (0 L) debe acotar tank_final_level a 0.00 L sin negativos
    b_over, ct_over = build_multipart_transaction(
        {
            "transaction_type": "DESCARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": 120.00,
            "purpose": "Prueba remanente fondo de tanque",
        }
    )
    c1, _, tx_over = client.json(
        "POST",
        "/api/v1/transactions",
        body=b_over,
        headers={"Content-Type": ct_over, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c1 == 201
    assert tx_over["tank_final_level"] == 0.0

    # Carga con calibración manual de vara (tank_final_level explícito) genera discrepancia auditada
    b_cal, ct_cal = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": 500.00,
            "tank_final_level": 410.00,
        }
    )
    c2, _, tx_cal = client.json(
        "POST",
        "/api/v1/transactions",
        body=b_cal,
        headers={"Content-Type": ct_cal, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c2 == 201
    assert tx_cal["tank_final_level"] == 410.0

    _, _, bal = client.json("GET", "/api/v1/analytics/balance")
    # Teórico = 500 - 120 = 380.00; Último reportado = 410.00 -> Discrepancia = +30.00
    assert Decimal(str(bal["theoretical_balance_liters"])) == Decimal("380.00")
    assert Decimal(str(bal["discrepancy_liters"])) == Decimal("30.00")

    # Verificar adaptadores PostgreSQL por columna (_db_ts, _pg_id y _pg_enum_placeholder)
    import datetime as dt_mod

    now_utc = dt_mod.datetime.now(dt_mod.timezone.utc)
    pg_ts = db._db_ts("postgresql", now_utc)
    assert isinstance(pg_ts, dt_mod.datetime)
    assert pg_ts.tzinfo == dt_mod.timezone.utc

    monkeypatch.setattr(
        db,
        "_PG_UUID_COLS",
        {
            ("operator_accounts", "id"),
            ("fuel_transactions", "id"),
            ("fuel_transactions", "idempotency_key"),
            ("fuel_transactions", "created_by_account_id"),
        },
    )
    monkeypatch.setattr(
        db,
        "_PG_ENUM_COLS",
        {
            ("operator_accounts", "role"): "operator_type_enum",
            ("fuel_transactions", "transaction_type"): "transaction_type_enum",
            ("fuel_transactions", "operator_type"): "operator_type_enum",
        },
    )
    sample_uuid = str(uuid.uuid4())
    # Columnas UUID heredadas reciben objeto uuid.UUID (OID 2950 en pg8000)
    adapted_id = db._pg_id("postgresql", "operator_accounts", "id", sample_uuid)
    assert isinstance(adapted_id, uuid.UUID)
    assert str(adapted_id) == sample_uuid

    # Columnas VARCHAR/TEXT como trace_id o system_kv_cache NUNCA se convierten a uuid.UUID
    trace_val = db._pg_id("postgresql", "fuel_transactions", "trace_id", sample_uuid)
    assert isinstance(trace_val, str)
    assert trace_val == sample_uuid

    # Columnas ENUM heredadas reciben CAST seguro en PostgreSQL
    assert db._pg_enum_placeholder("postgresql", "operator_accounts", "role") == "CAST(? AS operator_type_enum)"
    assert db._pg_enum_placeholder("postgresql", "fuel_transactions", "transaction_type") == "CAST(? AS transaction_type_enum)"
    assert db._pg_enum_placeholder("sqlite", "operator_accounts", "role") == "?"


def test_concurrent_transactions_serialize_tank_level_without_lost_updates(isolated_env):
    """12 hilos simultáneos registrando CARGA de 100.00 L cada uno deben sumar exactamente 1,200.00 L en tanque."""
    auth_client = WSGITestClient()
    code, _, _ = auth_client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )
    assert code == 200
    shared_cookies = dict(auth_client.cookies)

    num_threads = 12
    barrier = threading.Barrier(num_threads)
    results: List[Tuple[int, Any]] = []
    results_lock = threading.Lock()

    def worker(idx: int) -> None:
        w_client = WSGITestClient()
        w_client.cookies = dict(shared_cookies)
        body, ctype = build_multipart_transaction(
            {
                "transaction_type": "CARGA",
                "operator_type": "OPERADOR_INTERNO",
                "operator_name": f"Operador Concurrente {idx}",
                "volume_liters": "100.00",
                "purpose": f"Carga simultánea #{idx}",
            }
        )
        idem = str(uuid.uuid4())
        barrier.wait(timeout=10)
        st, _, payload = w_client.json(
            "POST",
            "/api/v1/transactions",
            body=body,
            headers={"Content-Type": ctype, "X-Idempotency-Key": idem},
            remote_addr=f"10.0.1.{idx + 1}",
        )
        with results_lock:
            results.append((st, payload))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(num_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert len(results) == num_threads
    assert all(st == 201 for st, _ in results), f"Fallos en concurrencia: {results}"

    reported_levels = sorted(Decimal(str(p["tank_final_level"])) for _, p in results)
    expected_levels = [Decimal("100.00") * i for i in range(1, num_threads + 1)]
    assert reported_levels == expected_levels

    _, _, bal = auth_client.json("GET", "/api/v1/analytics/balance")
    assert Decimal(str(bal["total_loaded_liters"])) == Decimal("1200.00")
    assert Decimal(str(bal["theoretical_balance_liters"])) == Decimal("1200.00")
    assert Decimal(str(bal["last_reported_tank_level_liters"])) == Decimal("1200.00")
    assert Decimal(str(bal["discrepancy_liters"])) == Decimal("0.00")

    # Verificar atomicidad concurrente de kv_incr_window desde la misma IP
    rl_barrier = threading.Barrier(10)
    rl_counts: List[int] = []

    def rl_worker() -> None:
        rl_barrier.wait(timeout=10)
        cnt, _ = db.kv_incr_window("ratelimit:concurrent:test", 60)
        with results_lock:
            rl_counts.append(cnt)

    rl_threads = [threading.Thread(target=rl_worker) for _ in range(10)]
    for t in rl_threads:
        t.start()
    for t in rl_threads:
        t.join(timeout=15)

    assert sorted(rl_counts) == list(range(1, 11))


def test_unhandled_non_ascii_runtime_exception_returns_500_json_under_ascii_stderr(isolated_env, monkeypatch):
    """Verifica que una excepción inesperada con tildes/eñes nunca rompa wsgi.errors ni sys.stderr en ASCII."""
    import auth

    strict_stderr = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    strict_wsgi_err = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    monkeypatch.setattr(sys, "stderr", strict_stderr)

    client = WSGITestClient()
    c_login, _, _ = client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )
    assert c_login == 200

    def _boom_spanish():
        raise RuntimeError("Fallo crítico inesperado en sensor ultrasónico #4: conexión caída áéíóú ñ")

    monkeypatch.setattr(wsgi_app, "get_realtime_volumetric_balance", _boom_spanish)

    cookie_hdr = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
    environ = {
        "REQUEST_METHOD": "GET",
        "SCRIPT_NAME": "/api",
        "PATH_INFO": "/v1/analytics/balance",
        "REQUEST_URI": "/api/v1/analytics/balance",
        "QUERY_STRING": "",
        "SERVER_NAME": "combustible.vencatalyst.com.ve",
        "SERVER_PORT": "443",
        "HTTPS": "on",
        "HTTP_COOKIE": cookie_hdr,
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "https",
        "wsgi.input": io.BytesIO(b""),
        "wsgi.errors": strict_wsgi_err,
    }
    captured_status: List[str] = []
    captured_headers: List[Tuple[str, str]] = []

    def start_response(status, headers, exc_info=None):
        captured_status.append(status)
        captured_headers.extend(headers)
        return lambda _b: None

    body_bytes = b"".join(passenger_wsgi.application(environ, start_response))
    assert captured_status[0].startswith("500")
    err_json = json.loads(body_bytes.decode("utf-8"))
    assert err_json["code"] == "INTERNAL_SERVER_ERROR"
    strict_wsgi_err.flush()
    logged_ascii = strict_wsgi_err.buffer.getvalue().decode("ascii")
    assert "RuntimeError" in logged_ascii

    # Verificar rechazo de placeholders débiles en GASOIL_SECRET_KEY y lectura de UTF-8 BOM + comentarios inline
    bom_env = isolated_env["tmp_path"] / ".env.bom"
    bom_env.write_bytes(
        "\ufeffDB_ENGINE=sqlite # comentario inline\n"
        "DEFAULT_ADMIN_PASSWORD=GasoilAdmin#2026! # comentario tras clave con #\n"
        "GASOIL_SECRET_KEY=cambiar_por_cadena_aleatoria_segura_de_64_caracteres_en_produccion\n"
        "COOKIE_SECURE=false\n".encode("utf-8")
    )
    config.load_dotenv_dict(str(bom_env), force=True)
    assert config.get_env("DB_ENGINE") == "sqlite"
    assert config.get_env("DEFAULT_ADMIN_PASSWORD") == "GasoilAdmin#2026!"

    # El placeholder debe ser ignorado y generar clave aleatoria real en .secret_key
    generated_key = auth.get_secret_key()
    assert generated_key != b"cambiar_por_cadena_aleatoria_segura_de_64_caracteres_en_produccion"
    assert len(generated_key) >= 32
    assert auth.is_https_request({"HTTPS": "on", "wsgi.url_scheme": "https"}) is False


def test_numeric_overflow_nul_bytes_and_invalid_date_filters(isolated_env):
    client = WSGITestClient()
    client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )

    # 1. tank_final_level > NUMERIC(10, 2) max (99,999,999.99) -> 422
    b_overflow, ct_overflow = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": "100.00",
            "tank_final_level": "100000000.00",
        }
    )
    c_ov, _, err_ov = client.json(
        "POST",
        "/api/v1/transactions",
        body=b_overflow,
        headers={"Content-Type": ct_overflow, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_ov == 422
    assert err_ov["code"] == "DOMAIN_VALIDATION_ERROR"

    # 2. Desbordamiento acumulado en tanque (> 99,999,999.99 L) -> 422 sin romper SQL
    b_near_max, ct_near = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": "99999950.00",
        }
    )
    assert (
        client.json(
            "POST",
            "/api/v1/transactions",
            body=b_near_max,
            headers={"Content-Type": ct_near, "X-Idempotency-Key": str(uuid.uuid4())},
        )[0]
        == 201
    )
    b_push_over, ct_push = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos Mendoza",
            "volume_liters": "100.00",
        }
    )
    c_cum, _, err_cum = client.json(
        "POST",
        "/api/v1/transactions",
        body=b_push_over,
        headers={"Content-Type": ct_push, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_cum == 422
    assert err_cum["code"] == "DOMAIN_VALIDATION_ERROR"

    # 3. Caracteres NUL (\u0000) rechazados limpiamente (400 / 422)
    b_nul, ct_nul = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Carlos\x00Mendoza",
            "volume_liters": "10.00",
        }
    )
    c_nul, _, _ = client.json(
        "POST",
        "/api/v1/transactions",
        body=b_nul,
        headers={"Content-Type": ct_nul, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_nul in (400, 422)

    # 4. Filtro date_from inválido debe responder 422 INVALID_DATE_FILTER (no 400 INVALID_PAGINATION_CURSOR)
    c_df, _, err_df = client.json("GET", "/api/v1/transactions?date_from=fecha-invalida")
    assert c_df == 422
    assert err_df["code"] == "INVALID_DATE_FILTER"


def test_postgresql_pg8000_strict_oid_legacy_schema_simulation(isolated_env, monkeypatch):
    """Simula pg8000 estricto contra vencatal_gasoil_db heredada (UUID + ENUM sin permisos ALTER TABLE)."""
    import sqlite3 as sq3

    backing_path = isolated_env["data_dir"] / "pg_sim.sqlite3"
    raw_sq = sq3.connect(str(backing_path))
    raw_sq.executescript(
        """
        CREATE TABLE operator_accounts (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL,
            hashed_password TEXT NOT NULL,
            is_active INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE fuel_transactions (
            id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            transaction_type TEXT NOT NULL,
            operator_type TEXT NOT NULL,
            operator_name TEXT NOT NULL,
            vehicle_plate TEXT NULL,
            volume_liters NUMERIC NOT NULL,
            purpose TEXT NULL,
            tank_final_level NUMERIC NOT NULL,
            evidence_photo_url TEXT NOT NULL,
            evidence_sha256 TEXT NOT NULL,
            idempotency_key TEXT NOT NULL UNIQUE,
            created_by_account_id TEXT NULL,
            trace_id TEXT NULL
        );
        CREATE TABLE system_kv_cache (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        """
    )
    raw_sq.commit()
    raw_sq.close()

    class _StrictPg8000Cursor:
        def __init__(self, sq_conn: sq3.Connection) -> None:
            self._sq = sq_conn
            self._cur = sq_conn.cursor()
            self.description = None
            self.rowcount = 0

        def execute(self, sql: str, params: Tuple[Any, ...] = ()) -> None:
            norm = " ".join(sql.split())
            if norm.startswith(("SAVEPOINT ", "RELEASE SAVEPOINT ", "ROLLBACK TO SAVEPOINT ")):
                return
            if "ALTER TABLE" in norm or "CREATE INDEX" in norm:
                raise RuntimeError("42501: must be owner of table fuel_transactions")
            if "pg_advisory_xact_lock" in norm:
                self.description = [("pg_advisory_xact_lock",)]
                self._rows = [(None,)]
                return
            if "information_schema.table_constraints" in norm:
                self.description = [("constraint_name",)]
                self._rows = [("fuel_transactions_created_by_account_id_fkey",)]
                return
            if "information_schema.columns" in norm:
                all_legacy_cols = [
                    ("operator_accounts", "id", "uuid", "uuid"),
                    ("operator_accounts", "role", "USER-DEFINED", "operator_type_enum"),
                    ("fuel_transactions", "id", "uuid", "uuid"),
                    ("fuel_transactions", "transaction_type", "USER-DEFINED", "transaction_type_enum"),
                    ("fuel_transactions", "operator_type", "USER-DEFINED", "operator_type_enum"),
                    ("fuel_transactions", "idempotency_key", "uuid", "uuid"),
                    ("fuel_transactions", "created_by_account_id", "uuid", "uuid"),
                    ("fuel_transactions", "trace_id", "character varying", "varchar"),
                ]
                if "column_name" in norm and len(params) >= 2:
                    req_tbl, req_col = str(params[0]), str(params[1])
                    matching = [c for c in all_legacy_cols if c[0] == req_tbl and c[1] == req_col]
                    self.description = [("col",)]
                    self._rows = [(1,)] if matching else []
                    return
                self.description = [("table_name",), ("column_name",), ("data_type",), ("udt_name",)]
                self._rows = all_legacy_cols
                return

            # Reglas estrictas OID 2950 vs OID 25/1043 de pg8000:
            if "INTO system_kv_cache" in norm or "FROM system_kv_cache" in norm or "UPDATE system_kv_cache" in norm:
                for p in params:
                    if isinstance(p, uuid.UUID):
                        raise TypeError('42804: column "value" is of type text but expression is of type uuid')

            if "INSERT INTO operator_accounts" in norm:
                assert isinstance(params[0], uuid.UUID), "operator_accounts.id heredado requiere uuid.UUID"
                assert "CAST(%s AS operator_type_enum)" in norm, "role ENUM heredado requiere CAST explícito"

            if "INSERT INTO fuel_transactions" in norm:
                assert isinstance(params[0], uuid.UUID), "fuel_transactions.id heredado requiere uuid.UUID"
                assert isinstance(params[11], uuid.UUID), "idempotency_key heredado requiere uuid.UUID"
                assert isinstance(params[12], uuid.UUID), "created_by_account_id heredado requiere uuid.UUID"
                assert isinstance(params[13], str), "trace_id VARCHAR(64) debe permanecer como str, NO uuid.UUID"
                assert "CAST(%s AS transaction_type_enum)" in norm
                assert "CAST(%s AS operator_type_enum)" in norm

            # Traducir sintaxis PG a SQLite para ejecutar realmente la consulta
            sq_sql = norm.replace("%s", "?")
            sq_sql = sq_sql.replace("CAST(? AS operator_type_enum)", "?")
            sq_sql = sq_sql.replace("CAST(? AS transaction_type_enum)", "?")
            sq_sql = sq_sql.replace(" FOR UPDATE", "")
            has_returning = False
            if "ON CONFLICT (key) DO NOTHING RETURNING key" in sq_sql:
                sq_sql = sq_sql.replace(
                    "INSERT INTO system_kv_cache (key, value, expires_at) VALUES (?, ?, ?) ON CONFLICT (key) DO NOTHING RETURNING key",
                    "INSERT OR IGNORE INTO system_kv_cache (key, value, expires_at) VALUES (?, ?, ?)",
                )
                has_returning = True
            elif "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at" in sq_sql:
                sq_sql = sq_sql.replace(
                    "INSERT INTO system_kv_cache (key, value, expires_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at",
                    "INSERT OR REPLACE INTO system_kv_cache (key, value, expires_at) VALUES (?, ?, ?)",
                )
            if "TIMESTAMPTZ" in sq_sql:
                self._rows = []
                self.description = None
                return

            adapted_for_sq = []
            for p in params:
                if isinstance(p, uuid.UUID):
                    adapted_for_sq.append(str(p))
                elif hasattr(p, "isoformat"):
                    adapted_for_sq.append(db.format_utc_iso(p))
                elif isinstance(p, Decimal):
                    adapted_for_sq.append(float(p))
                elif isinstance(p, bool):
                    adapted_for_sq.append(1 if p else 0)
                else:
                    adapted_for_sq.append(p)

            self._cur.execute(sq_sql, tuple(adapted_for_sq))
            self.rowcount = self._cur.rowcount
            if has_returning:
                self.description = [("key",)]
                self._rows = [(adapted_for_sq[0],)] if self._cur.rowcount > 0 else []
            else:
                self.description = self._cur.description
                self._rows = self._cur.fetchall() if self._cur.description else []

        def fetchall(self):
            return list(getattr(self, "_rows", []))

        def fetchone(self):
            rows = getattr(self, "_rows", [])
            return rows[0] if rows else None

        def close(self):
            self._cur.close()

    class _StrictPg8000Conn:
        def __init__(self) -> None:
            self._sq = sq3.connect(str(backing_path))

        def cursor(self):
            return _StrictPg8000Cursor(self._sq)

        def commit(self):
            self._sq.commit()

        def rollback(self):
            self._sq.rollback()

        def close(self):
            self._sq.close()

    pg_env = isolated_env["tmp_path"] / ".env.pgsim"
    pg_env.write_text(
        f"DB_ENGINE=postgresql\nLOCAL_MEDIA_PATH={isolated_env['media_dir'] / 'evidence'}\n",
        encoding="utf-8",
    )
    config.load_dotenv_dict(str(pg_env), force=True)
    db.reset_db_init_state()
    monkeypatch.setattr(db, "_connect_postgresql", lambda: (_StrictPg8000Conn(), "pg8000"))

    client = WSGITestClient()
    c_login, _, _ = client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )
    assert c_login == 200

    # Antes de la corrección, POST /transactions fallaba con 409 IDEMPOTENCY_REQUEST_IN_FLIGHT porque trace_id UUID chocaba con system_kv_cache.value TEXT
    body_pg, ct_pg = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "CHOFER",
            "operator_name": "Ramón Bolívar",
            "vehicle_plate": "A12-BC3",
            "volume_liters": "750.25",
            "purpose": "Prueba estricta pg8000 OID",
        }
    )
    c_tx, _, tx_pg = client.json(
        "POST",
        "/api/v1/transactions",
        body=body_pg,
        headers={"Content-Type": ct_pg, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_tx == 201, f"Se esperaba 201 en simulación estricta pg8000, recibido {c_tx}: {tx_pg}"
    assert tx_pg["tank_final_level"] == 750.25


def test_dual_tank_independent_accounting_and_filtering(isolated_env):
    """Verifica contabilidad volumetrica independiente de Tanque 1 y Tanque 2 (1500L c/u, 3000L total)."""
    client = WSGITestClient()
    c_login, _, _ = client.json(
        "POST",
        "/api/v1/auth/login",
        json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
    )
    assert c_login == 200

    # Carga 600L en TANQUE_1
    b1, ct1 = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "CHOFER",
            "operator_name": "Chofer Tanque 1",
            "vehicle_plate": "TK1-001",
            "volume_liters": "600.00",
            "tank_id": "TANQUE_1",
            "purpose": "Carga inicial Tanque 1",
        }
    )
    c1, _, tx1 = client.json(
        "POST",
        "/api/v1/transactions",
        body=b1,
        headers={"Content-Type": ct1, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c1 == 201
    assert tx1["tank_id"] == "TANQUE_1"
    assert tx1["tank_final_level"] == 600.00

    # Carga 400L en TANQUE_2
    b2, ct2 = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "CHOFER",
            "operator_name": "Chofer Tanque 2",
            "vehicle_plate": "TK2-002",
            "volume_liters": "400.00",
            "tank_id": "TANQUE_2",
            "purpose": "Carga inicial Tanque 2",
        }
    )
    c2, _, tx2 = client.json(
        "POST",
        "/api/v1/transactions",
        body=b2,
        headers={"Content-Type": ct2, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c2 == 201
    assert tx2["tank_id"] == "TANQUE_2"
    assert tx2["tank_final_level"] == 400.00

    # Descarga 150L de TANQUE_1
    b3, ct3 = build_multipart_transaction(
        {
            "transaction_type": "DESCARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Despacho Maquinaria",
            "vehicle_plate": "GEN-01",
            "volume_liters": "150.00",
            "tank_id": "TANQUE_1",
            "purpose": "Alimentacion generador 1",
        }
    )
    c3, _, tx3 = client.json(
        "POST",
        "/api/v1/transactions",
        body=b3,
        headers={"Content-Type": ct3, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c3 == 201
    assert tx3["tank_id"] == "TANQUE_1"
    assert tx3["tank_final_level"] == 450.00  # 600 - 150 = 450

    # Consultar balance global y por tanques
    c_bal, _, bal = client.json("GET", "/api/v1/analytics/balance")
    assert c_bal == 200
    assert bal["total_capacity_liters"] == 3000.0
    assert bal["total_current_level_liters"] == 850.0  # 450 + 400 = 850
    assert "tanks" in bal
    t1 = bal["tanks"]["TANQUE_1"]
    t2 = bal["tanks"]["TANQUE_2"]
    assert t1["capacity_liters"] == 1500.0
    assert t1["current_level_liters"] == 450.0
    assert t2["capacity_liters"] == 1500.0
    assert t2["current_level_liters"] == 400.0

    # Filtrar transacciones por tank_id
    c_list_t1, _, list_t1 = client.json("GET", "/api/v1/transactions?tank_id=TANQUE_1")
    assert c_list_t1 == 200
    assert all(item["tank_id"] == "TANQUE_1" for item in list_t1["items"])
    assert len(list_t1["items"]) == 2  # carga 600 y descarga 150

    c_list_t2, _, list_t2 = client.json("GET", "/api/v1/transactions?tank_id=TANQUE_2")
    assert c_list_t2 == 200
    assert all(item["tank_id"] == "TANQUE_2" for item in list_t2["items"])
    assert len(list_t2["items"]) == 1  # carga 400

    c_list, _, page_pg = client.json("GET", "/api/v1/transactions?transaction_type=CARGA&operator_type=CHOFER")
    assert c_list == 200
    assert len(page_pg["items"]) == 2

    c_list_combo, _, page_combo = client.json(
        "GET", "/api/v1/transactions?transaction_type=CARGA&operator_type=CHOFER&tank_id=TANQUE_1"
    )
    assert c_list_combo == 200
    assert len(page_combo["items"]) == 1


def test_role_restrictions_operators_cannot_load_and_non_admins_cannot_view_history(isolated_env):
    """Operadores solo pueden DESCARGA (no CARGA), choferes pueden ambas, y solo ADMINISTRADOR ve el historial."""
    admin_client = WSGITestClient()
    assert (
        admin_client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
        )[0]
        == 200
    )

    # Admin crea cuenta de CHOFER para validar ambos flujos
    c_new, _, _ = admin_client.json(
        "POST",
        "/api/v1/admin/operators",
        json_body={
            "username": "chofer_flota_01",
            "full_name": "Pedro Cisterna",
            "role": "CHOFER",
            "password": "ChoferFlota#2026!",
            "is_active": True,
        },
    )
    assert c_new == 201

    # 1) Sesión CHOFER: puede CARGA y DESCARGA, no puede ver historial ni suplantar OPERADOR_INTERNO
    chofer_client = WSGITestClient()
    assert (
        chofer_client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "chofer_flota_01", "password": "ChoferFlota#2026!"},
        )[0]
        == 200
    )

    b_ch_carga, ct_ch_carga = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "CHOFER",
            "operator_name": "Pedro Cisterna",
            "vehicle_plate": "CH-1001",
            "volume_liters": "500.00",
            "tank_id": "TANQUE_1",
        }
    )
    c_ch1, _, _ = chofer_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_ch_carga,
        headers={"Content-Type": ct_ch_carga, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_ch1 == 201

    b_ch_desc, ct_ch_desc = build_multipart_transaction(
        {
            "transaction_type": "DESCARGA",
            "operator_type": "CHOFER",
            "operator_name": "Pedro Cisterna",
            "vehicle_plate": "CH-1001",
            "volume_liters": "100.00",
            "tank_id": "TANQUE_1",
            "purpose": "Suministro unidad transporte",
        }
    )
    c_ch2, _, _ = chofer_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_ch_desc,
        headers={"Content-Type": ct_ch_desc, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_ch2 == 201

    c_ch_hist, _, err_ch_hist = chofer_client.json("GET", "/api/v1/transactions")
    assert c_ch_hist == 403
    assert err_ch_hist["code"] == "FORBIDDEN_ADMIN_ONLY"

    # 2) Sesión OPERADOR_INTERNO: bloqueado (403) en CARGA (aún suplantando CHOFER) y en historial, permitido en DESCARGA
    op_client = WSGITestClient()
    assert (
        op_client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "operador_patio", "password": "GasoilPatio#2026!"},
        )[0]
        == 200
    )

    b_op_carga, ct_op_carga = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Operador Patio",
            "volume_liters": "250.00",
            "tank_id": "TANQUE_1",
        }
    )
    c_op_bad1, _, err_op_bad1 = op_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_op_carga,
        headers={"Content-Type": ct_op_carga, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_op_bad1 == 403
    assert err_op_bad1["code"] == "FORBIDDEN_OPERATION"

    b_op_spoof, ct_op_spoof = build_multipart_transaction(
        {
            "transaction_type": "CARGA",
            "operator_type": "CHOFER",
            "operator_name": "Operador Patio",
            "vehicle_plate": "FAKE-01",
            "volume_liters": "250.00",
            "tank_id": "TANQUE_1",
        }
    )
    c_op_bad2, _, err_op_bad2 = op_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_op_spoof,
        headers={"Content-Type": ct_op_spoof, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_op_bad2 == 403
    assert err_op_bad2["code"] == "FORBIDDEN_OPERATION"

    b_op_desc_spoof, ct_op_desc_spoof = build_multipart_transaction(
        {
            "transaction_type": "DESCARGA",
            "operator_type": "CHOFER",
            "operator_name": "Operador Patio",
            "vehicle_plate": "FAKE-01",
            "volume_liters": "50.00",
            "tank_id": "TANQUE_1",
            "purpose": "Intento suplantación de rol",
        }
    )
    c_op_bad3, _, err_op_bad3 = op_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_op_desc_spoof,
        headers={"Content-Type": ct_op_desc_spoof, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_op_bad3 == 403
    assert err_op_bad3["code"] == "FORBIDDEN_ROLE_MISMATCH"

    b_op_desc, ct_op_desc = build_multipart_transaction(
        {
            "transaction_type": "DESCARGA",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Operador Patio",
            "volume_liters": "75.00",
            "tank_id": "TANQUE_1",
            "purpose": "Consumo generador de planta",
        }
    )
    c_op_ok, _, _ = op_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_op_desc,
        headers={"Content-Type": ct_op_desc, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_op_ok == 201

    c_op_hist, _, err_op_hist = op_client.json("GET", "/api/v1/transactions")
    assert c_op_hist == 403
    assert err_op_hist["code"] == "FORBIDDEN_ADMIN_ONLY"

    # 3) Administrador sí visualiza el historial completo
    c_adm_hist, _, page_adm = admin_client.json("GET", "/api/v1/transactions")
    assert c_adm_hist == 200
    assert len(page_adm["items"]) == 3


def test_tank2_to_tank1_transfer_atomic_accounting_validation_and_idempotency(isolated_env):
    """Valida traslado atómico desde Tanque 2 a Tanque 1, balance exacto, idempotencia y control de stock."""
    admin_client = WSGITestClient()
    assert (
        admin_client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "admin_general", "password": "GasoilAdmin#2026!"},
        )[0]
        == 200
    )

    # Cargar 800 L en Tanque 2 y 200 L en Tanque 1
    for t_id, vol in (("TANQUE_2", "800.00"), ("TANQUE_1", "200.00")):
        b_ld, ct_ld = build_multipart_transaction(
            {
                "transaction_type": "CARGA",
                "operator_type": "CHOFER",
                "operator_name": "Chofer Cisterna",
                "vehicle_plate": "CIS-700",
                "volume_liters": vol,
                "tank_id": t_id,
                "purpose": f"Carga inicial {t_id}",
            }
        )
        assert (
            admin_client.json(
                "POST",
                "/api/v1/transactions",
                body=b_ld,
                headers={"Content-Type": ct_ld, "X-Idempotency-Key": str(uuid.uuid4())},
            )[0]
            == 201
        )

    # Operador interno puede ejecutar TRASLADO de 350 L desde Tanque 2 hacia Tanque 1
    op_client = WSGITestClient()
    assert (
        op_client.json(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": "operador_patio", "password": "GasoilPatio#2026!"},
        )[0]
        == 200
    )

    idem_tr = str(uuid.uuid4())
    b_tr, ct_tr = build_multipart_transaction(
        {
            "transaction_type": "TRASLADO",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Operador Patio",
            "volume_liters": "350.00",
            "purpose": "Reabastecimiento preventivo T1",
        }
    )
    c_tr, h_tr, tx_tr = op_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_tr,
        headers={"Content-Type": ct_tr, "X-Idempotency-Key": idem_tr},
    )
    assert c_tr == 201
    assert h_tr.get("x-idempotency-replayed") == "false"
    assert tx_tr["is_transfer"] is True
    assert tx_tr["source_tank_id"] == "TANQUE_2"
    assert tx_tr["source_tank_final_level"] == 450.0
    assert tx_tr["destination_tank_id"] == "TANQUE_1"
    assert tx_tr["destination_tank_final_level"] == 550.0

    # Reintento idempotente no duplica traslado
    c_rep, h_rep, _ = op_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_tr,
        headers={"Content-Type": ct_tr, "X-Idempotency-Key": idem_tr},
    )
    assert c_rep == 200
    assert h_rep.get("x-idempotency-replayed") == "true"

    # Balance volumétrico exacto sin inflar entradas/salidas externas
    c_bal, _, bal = op_client.json("GET", "/api/v1/analytics/balance")
    assert c_bal == 200
    assert bal["tanks"]["TANQUE_2"]["current_level_liters"] == 450.0
    assert bal["tanks"]["TANQUE_1"]["current_level_liters"] == 550.0
    assert bal["total_current_level_liters"] == 1000.0
    assert bal["total_loaded_liters"] == 1000.0
    assert bal["total_discharged_liters"] == 0.0
    assert bal["discrepancy_liters"] == 0.0
    assert bal["transfer_transactions_count"] == 1

    # Traslado superior al disponible en Tanque 2 (500 > 450) debe rechazarse con 422
    b_over_tr, ct_over_tr = build_multipart_transaction(
        {
            "transaction_type": "TRASLADO",
            "operator_type": "OPERADOR_INTERNO",
            "operator_name": "Operador Patio",
            "volume_liters": "500.00",
        }
    )
    c_over_tr, _, err_over_tr = op_client.json(
        "POST",
        "/api/v1/transactions",
        body=b_over_tr,
        headers={"Content-Type": ct_over_tr, "X-Idempotency-Key": str(uuid.uuid4())},
    )
    assert c_over_tr == 422
    assert err_over_tr["code"] == "DOMAIN_VALIDATION_ERROR"

    # Filtro TRASLADO en historial del Admin devuelve los dos asientos emparejados
    c_hist_tr, _, page_tr = admin_client.json("GET", "/api/v1/transactions?transaction_type=TRASLADO")
    assert c_hist_tr == 200
    assert len(page_tr["items"]) == 2
    assert all(item["is_transfer"] is True for item in page_tr["items"])




