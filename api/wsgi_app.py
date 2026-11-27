"""Aplicacion Principal Python WSGI (PEP 3333) para Control de Combustible Vencatalyst.

100% sincrona, ligera y compatible con CloudLinux Phusion Passenger y LiteSpeed (`lswsgi`)
en cPanel compartido (siguiendo la arquitectura probada de `grupo_nouma/api/app.py`):
- Cero `asyncio`, cero `a2wsgi`, cero hilos persistentes que se bloqueen tras `os.fork()`.
- Cero dependencias en Rust o C obligatorias para arrancar.
- Compatible desde Python 3.9 hasta Python 3.13+ (sin usar el modulo obsoleto `cgi`).
"""

import base64
import datetime
from decimal import Decimal, InvalidOperation
from email.parser import BytesParser
from email.policy import HTTP as HTTP_POLICY
import json
import mimetypes
import os
import re
import sys
import traceback
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
import urllib.parse
import uuid

API_DIR = os.path.dirname(os.path.abspath(__file__))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

from auth import (  # noqa: E402
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    build_auth_cookie_headers,
    build_clear_cookie_headers,
    create_signed_token,
    extract_access_token,
    extract_cookie_value,
    get_access_ttl_seconds,
    verify_signed_token,
)
from config import PROJECT_ROOT, get_env_int, safe_log, write_ascii_stream  # noqa: E402
from db import (  # noqa: E402
    VALID_ROLES,
    VALID_TX_TYPES,
    authenticate_operator,
    create_operator_account,
    delete_operator_account,
    ensure_db,
    format_utc_iso,
    get_active_operator_by_username,
    get_configured_db_engine,
    get_realtime_volumetric_balance,
    get_transaction_by_idempotency,
    insert_fuel_transaction,
    is_jti_revoked,
    kv_delete,
    kv_incr_window,
    kv_set_nx,
    list_all_operators,
    list_all_transactions_for_admin,
    list_transactions_paginated,
    parse_utc_datetime,
    revoke_jti,
    toggle_operator_account,
    update_operator_account,
)
from media_utils import (  # noqa: E402
    MAX_IMAGE_BYTES,
    read_evidence_file,
    store_validated_evidence,
)
from uuid7 import uuid7_str  # noqa: E402

APP_VERSION = "2.0.0"
MAX_REQUEST_BYTES = 5 * 1024 * 1024  # 5 MB
PLATE_REGEX = re.compile(r"^[A-Z0-9\- ]{3,20}$")
USERNAME_REGEX = re.compile(r"^[a-z0-9_.\-]{3,64}$")

HTTP_STATUS_TEXT = {
    200: "200 OK",
    201: "201 Created",
    204: "204 No Content",
    400: "400 Bad Request",
    401: "401 Unauthorized",
    403: "403 Forbidden",
    404: "404 Not Found",
    405: "405 Method Not Allowed",
    409: "409 Conflict",
    413: "413 Payload Too Large",
    415: "415 Unsupported Media Type",
    422: "422 Unprocessable Entity",
    429: "429 Too Many Requests",
    500: "500 Internal Server Error",
}


def _client_ip(environ: Dict[str, Any]) -> str:
    xff = str(environ.get("HTTP_X_FORWARDED_FOR", "")).strip()
    if xff:
        return xff.split(",")[0].strip() or "0.0.0.0"
    return str(environ.get("REMOTE_ADDR", "127.0.0.1")).strip() or "127.0.0.1"


def _trace_id(environ: Dict[str, Any]) -> str:
    incoming = str(environ.get("HTTP_X_TRACE_ID", "")).strip()
    if incoming and len(incoming) <= 64 and incoming.isascii():
        return incoming
    return uuid7_str()


def normalize_route(environ: Dict[str, Any]) -> str:
    """Normaliza la ruta bajo Passenger `/api`, `/api/v1` o ejecucion directa."""
    path = str(environ.get("PATH_INFO") or "")
    if not path:
        req_uri = str(environ.get("REQUEST_URI") or "/")
        path = req_uri.split("?", 1)[0]
        script_name = str(environ.get("SCRIPT_NAME") or "").rstrip("/")
        if script_name and path.startswith(script_name):
            path = path[len(script_name):] or "/"

    if not path.startswith("/"):
        path = "/" + path

    # Recortar prefijos /api y /v1 de forma no recursiva y determinista
    if path == "/api":
        path = "/"
    elif path.startswith("/api/"):
        path = path[4:]

    if path == "/v1":
        path = "/"
    elif path.startswith("/v1/"):
        path = path[3:]

    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return path or "/"


def _cors_headers(environ: Dict[str, Any]) -> List[Tuple[str, str]]:
    origin = str(environ.get("HTTP_ORIGIN", "")).strip()
    if not origin:
        return []
    return [
        ("Access-Control-Allow-Origin", origin),
        ("Access-Control-Allow-Credentials", "true"),
        ("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS"),
        (
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization, Accept, X-Trace-ID, X-Idempotency-Key",
        ),
        (
            "Access-Control-Expose-Headers",
            "X-Trace-ID, X-Idempotency-Key, X-Idempotency-Replayed, "
            "X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Reset",
        ),
        ("Vary", "Origin"),
    ]


def _json_response(
    environ: Dict[str, Any],
    start_response: Callable[..., Any],
    status_code: int,
    payload: Any,
    trace_id: str,
    extra_headers: Optional[List[Tuple[str, str]]] = None,
) -> Iterable[bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers: List[Tuple[str, str]] = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("X-Trace-ID", trace_id),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "SAMEORIGIN"),
        ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ]
    headers.extend(_cors_headers(environ))
    if extra_headers:
        headers.extend(extra_headers)

    status_line = HTTP_STATUS_TEXT.get(status_code, f"{status_code} OK")
    start_response(status_line, headers)
    return [body]


def _error_response(
    environ: Dict[str, Any],
    start_response: Callable[..., Any],
    status_code: int,
    code: str,
    message: str,
    trace_id: str,
    details: Any = None,
    extra_headers: Optional[List[Tuple[str, str]]] = None,
) -> Iterable[bytes]:
    detail_obj: Dict[str, Any] = {
        "code": code,
        "message": message,
        "trace_id": trace_id,
    }
    if details is not None:
        detail_obj["details"] = details
    payload: Dict[str, Any] = {
        "status": "error",
        "code": code,
        "message": message,
        "trace_id": trace_id,
        "detail": detail_obj,
    }
    if details is not None:
        payload["details"] = details
    return _json_response(
        environ,
        start_response,
        status_code,
        payload,
        trace_id,
        extra_headers=extra_headers,
    )


def _content_length(environ: Dict[str, Any]) -> int:
    raw = environ.get("CONTENT_LENGTH")
    if not raw:
        return 0
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def _read_raw_body(environ: Dict[str, Any]) -> bytes:
    length = _content_length(environ)
    if length <= 0:
        return b""
    if length > MAX_REQUEST_BYTES:
        raise ValueError("PAYLOAD_TOO_LARGE")
    wsgi_input = environ.get("wsgi.input")
    if wsgi_input is None:
        return b""
    data = wsgi_input.read(length)
    if len(data) > MAX_REQUEST_BYTES:
        raise ValueError("PAYLOAD_TOO_LARGE")
    return data


def _contains_nul_byte(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_contains_nul_byte(k) or _contains_nul_byte(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_contains_nul_byte(item) for item in value)
    return False


def _read_json_body(environ: Dict[str, Any]) -> Dict[str, Any]:
    raw = _read_raw_body(environ)
    if not raw:
        return {}
    ctype = str(environ.get("CONTENT_TYPE", "")).lower()
    if "application/x-www-form-urlencoded" in ctype:
        parsed = urllib.parse.parse_qs(raw.decode("utf-8", errors="replace"))
        result = {k: v[0] if len(v) == 1 else v for k, v in parsed.items()}
        if _contains_nul_byte(result):
            raise ValueError("NUL_BYTE_NOT_ALLOWED")
        return result
    decoded = json.loads(raw.decode("utf-8"))
    if not isinstance(decoded, dict):
        raise ValueError("JSON_OBJECT_REQUIRED")
    if _contains_nul_byte(decoded):
        raise ValueError("NUL_BYTE_NOT_ALLOWED")
    return decoded


def _parse_multipart_request(environ: Dict[str, Any]) -> Tuple[Dict[str, str], Dict[str, Tuple[str, str, bytes]]]:
    """Parsea `multipart/form-data` con la biblioteca estandar `email.parser` (Python 3.9-3.13+)."""
    raw = _read_raw_body(environ)
    content_type = str(environ.get("CONTENT_TYPE", "")).strip()
    if "multipart/form-data" not in content_type.lower() or "boundary=" not in content_type.lower():
        raise ValueError("INVALID_MULTIPART")

    mime_envelope = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", errors="ignore")
        + raw
    )
    msg = BytesParser(policy=HTTP_POLICY).parsebytes(mime_envelope)
    if not msg.is_multipart():
        raise ValueError("INVALID_MULTIPART")

    fields: Dict[str, str] = {}
    files: Dict[str, Tuple[str, str, bytes]] = {}

    for part in msg.iter_parts():
        field_name = part.get_param("name", header="content-disposition")
        if not field_name:
            continue
        filename = part.get_filename()
        payload_bytes = part.get_payload(decode=True) or b""
        if filename is not None:
            files[str(field_name)] = (
                str(filename),
                str(part.get_content_type() or "application/octet-stream"),
                payload_bytes,
            )
        else:
            decoded_val = payload_bytes.decode("utf-8", errors="replace")
            if "\x00" in decoded_val:
                raise ValueError("NUL_BYTE_NOT_ALLOWED")
            fields[str(field_name)] = decoded_val

    return fields, files


def _require_authenticated_operator(environ: Dict[str, Any], trace_id: str) -> Optional[Dict[str, Any]]:
    raw_token = extract_access_token(environ)
    if not raw_token:
        return None
    claims = verify_signed_token(raw_token, expected_type="access")
    if not claims:
        return None
    jti = str(claims.get("jti", ""))
    if jti and is_jti_revoked(jti):
        return None
    account = get_active_operator_by_username(str(claims.get("sub", "")))
    if not account:
        return None
    exp_dt = datetime.datetime.fromtimestamp(int(claims["exp"]), tz=datetime.timezone.utc)
    return {
        "id": account["id"],
        "username": account["username"],
        "full_name": account["full_name"],
        "role": account["role"],
        "session_expires_at": format_utc_iso(exp_dt),
        "trace_id": trace_id,
    }


def _build_profile_payload(account: Dict[str, Any], trace_id: str) -> Dict[str, Any]:
    exp_dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
        seconds=get_access_ttl_seconds()
    )
    return {
        "id": account["id"],
        "username": account["username"],
        "full_name": account["full_name"],
        "role": account["role"],
        "session_expires_at": format_utc_iso(exp_dt),
        "trace_id": trace_id,
    }


def _validate_transaction_input(raw_data: Dict[str, Any]) -> Dict[str, Any]:
    """Valida estrictamente todas las invariantes de negocio de una maniobra de Gasoil."""
    if _contains_nul_byte(raw_data):
        raise ValueError("No se permiten caracteres nulos en los datos de la operación.")

    tx_type = str(raw_data.get("transaction_type") or "").strip().upper()
    if tx_type not in VALID_TX_TYPES:
        raise ValueError("El campo 'transaction_type' debe ser 'CARGA', 'DESCARGA' o 'TRASLADO'.")

    op_type = str(raw_data.get("operator_type") or "").strip().upper()
    if op_type not in VALID_ROLES:
        raise ValueError("El campo 'operator_type' debe ser 'OPERADOR_INTERNO', 'CHOFER' o 'ADMINISTRADOR'.")

    op_name = str(raw_data.get("operator_name") or "").strip()
    if len(op_name) < 2 or len(op_name) > 100:
        raise ValueError("El nombre del responsable ('operator_name') debe tener entre 2 y 100 caracteres.")

    raw_plate = raw_data.get("vehicle_plate")
    plate: Optional[str] = None
    if op_type == "CHOFER":
        cleaned_plate = str(raw_plate or "").strip().upper()
        if not cleaned_plate:
            raise ValueError(
                "El campo 'vehicle_plate' (Placa del camión) es obligatorio cuando el operador es 'CHOFER'."
            )
        if not PLATE_REGEX.match(cleaned_plate):
            raise ValueError(
                "Formato de placa inválido. Use caracteres alfanuméricos y guiones (3 a 20 caracteres)."
            )
        plate = cleaned_plate

    raw_vol = raw_data.get("volume_liters")
    if raw_vol is None or str(raw_vol).strip() == "":
        raise ValueError("El campo 'volume_liters' (Cantidad en litros) es obligatorio.")
    try:
        vol_dec = Decimal(str(raw_vol).strip())
    except InvalidOperation as exc:
        raise ValueError("El volumen en litros debe ser un número decimal válido.") from exc
    if not vol_dec.is_finite() or vol_dec <= Decimal("0.00") or vol_dec > Decimal("99999999.99"):
        raise ValueError("El volumen en litros ('volume_liters') debe estar entre 0.01 y 99,999,999.99 L.")

    raw_purpose = raw_data.get("purpose")
    purpose = str(raw_purpose).strip() if raw_purpose is not None and str(raw_purpose).strip() else None
    if tx_type == "DESCARGA":
        if not purpose or len(purpose) < 3:
            raise ValueError(
                "El campo 'purpose' (Motivo de uso) es obligatorio y debe tener al menos 3 caracteres cuando la acción es 'DESCARGA'."
            )
    if purpose and len(purpose) > 255:
        raise ValueError("El motivo ('purpose') no puede exceder 255 caracteres.")

    tank_level_dec: Optional[Decimal] = None
    raw_tank = raw_data.get("tank_final_level")
    if raw_tank is not None and str(raw_tank).strip() != "":
        try:
            tank_level_dec = Decimal(str(raw_tank).strip())
        except InvalidOperation as exc:
            raise ValueError("El nivel final de tanque debe ser un número decimal válido.") from exc
        if (
            not tank_level_dec.is_finite()
            or tank_level_dec < Decimal("0.00")
            or tank_level_dec > Decimal("99999999.99")
        ):
            raise ValueError("El nivel final de tanque debe estar entre 0.00 y 99,999,999.99 L.")

    client_ts: Optional[datetime.datetime] = None
    raw_ts = raw_data.get("client_timestamp")
    if raw_ts is not None and str(raw_ts).strip() != "":
        try:
            client_ts = parse_utc_datetime(str(raw_ts))
        except Exception as exc:
            raise ValueError("El formato de 'client_timestamp' no es una fecha ISO-8601 válida.") from exc

    raw_tank_id = str(raw_data.get("tank_id") or "TANQUE_1").strip().upper()
    if tx_type == "TRASLADO":
        tank_id = "TANQUE_2"
        tank_level_dec = None
    else:
        tank_id = "TANQUE_2" if raw_tank_id in ("TANQUE_2", "2", "TANQUE 2") else "TANQUE_1"

    return {
        "transaction_type": tx_type,
        "operator_type": op_type,
        "operator_name": op_name,
        "vehicle_plate": plate,
        "volume_liters": vol_dec,
        "purpose": purpose,
        "tank_final_level": tank_level_dec,
        "client_timestamp": client_ts,
        "tank_id": tank_id,
    }


def application(environ: Dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
    """Punto de entrada estandar WSGI (PEP 3333) blindado para CloudLinux Passenger y LiteSpeed."""
    trace_id = _trace_id(environ)
    headers_sent = False

    def _safe_start_response(status: str, headers: List[Tuple[str, str]], exc_info: Any = None) -> Any:
        nonlocal headers_sent
        headers_sent = True
        if exc_info is not None:
            return start_response(status, headers, exc_info)
        return start_response(status, headers)

    try:
        return list(_dispatch_application(environ, _safe_start_response, trace_id))
    except Exception as exc:
        tb_text = traceback.format_exc()
        safe_log(
            "ERROR",
            "Excepcion no controlada en WSGI application",
            {"trace_id": trace_id, "route": normalize_route(environ), "error": str(exc)},
        )
        write_ascii_stream(
            environ.get("wsgi.errors"),
            f"[gasoil_api] Unhandled WSGI error (trace_id={trace_id}):\n{tb_text}\n",
        )
        if headers_sent:
            raise
        return _error_response(
            environ,
            start_response,
            500,
            "INTERNAL_SERVER_ERROR",
            "Error interno del servidor al procesar la solicitud.",
            trace_id,
        )


def _dispatch_application(
    environ: Dict[str, Any],
    start_response: Callable[..., Any],
    trace_id: str,
) -> Iterable[bytes]:
    method = str(environ.get("REQUEST_METHOD", "GET")).upper()
    route = normalize_route(environ)
    query = urllib.parse.parse_qs(str(environ.get("QUERY_STRING", "")))

    if method == "OPTIONS":
        headers = [("Content-Length", "0"), ("X-Trace-ID", trace_id)] + _cors_headers(environ)
        start_response("204 No Content", headers)
        return [b""]

    # Guardia temprana de tamano de carga (5 MB max) antes de tocar BD o disco
    if _content_length(environ) > MAX_REQUEST_BYTES:
        return _error_response(
            environ,
            start_response,
            413,
            "PAYLOAD_TOO_LARGE",
            f"El tamaño de la petición supera el máximo permitido de {MAX_IMAGE_BYTES // (1024 * 1024)} MB.",
            trace_id,
        )

    # Inicializacion perezosa y rapida de base de datos por worker
    try:
        active_engine = ensure_db()
    except Exception as exc:
        safe_log("ERROR", "Fallo al inicializar la base de datos", {"error": str(exc)})
        return _error_response(
            environ,
            start_response,
            500,
            "DATABASE_INIT_ERROR",
            f"No se pudo conectar o inicializar la base de datos ({get_configured_db_engine()}): {exc}",
            trace_id,
        )

    # =========================================================================
    # 1. Salud y Diagnostico (`/`, `/health`, `/api/health`, `/api/v1/health`)
    # =========================================================================
    if route in ("/", "/health") and method == "GET":
        return _json_response(
            environ,
            start_response,
            200,
            {
                "status": "healthy",
                "service": "Vencatalyst Control de Combustible API",
                "version": APP_VERSION,
                "database_backend": active_engine,
                "storage_backend": "local_media",
                "cache_backend": "sql_kv_cache",
                "trace_id": trace_id,
                "server_time": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            },
            trace_id,
            extra_headers=[("Cache-Control", "no-store")],
        )

    # =========================================================================
    # 2. Autenticacion (`/auth/login`, `/auth/refresh`, `/auth/me`, `/auth/logout`)
    # =========================================================================
    if route == "/auth/login" and method == "POST":
        ip = _client_ip(environ)
        max_login_attempts = get_env_int("LOGIN_RATE_LIMIT_PER_5MIN", 10)
        attempts, rem_ttl = kv_incr_window(f"ratelimit:login:{ip}", 300)
        if attempts > max_login_attempts:
            return _error_response(
                environ,
                start_response,
                429,
                "LOGIN_RATE_LIMITED",
                "Demasiados intentos de inicio de sesión. Intente nuevamente en unos minutos.",
                trace_id,
                extra_headers=[("Retry-After", str(rem_ttl))],
            )

        try:
            body = _read_json_body(environ)
        except ValueError as exc:
            if str(exc) == "PAYLOAD_TOO_LARGE":
                return _error_response(environ, start_response, 413, "PAYLOAD_TOO_LARGE", "Carga excesiva.", trace_id)
            return _error_response(environ, start_response, 400, "INVALID_JSON", "Formato JSON inválido.", trace_id)
        except Exception:
            return _error_response(environ, start_response, 400, "INVALID_JSON", "Formato JSON inválido.", trace_id)

        username = str(body.get("username") or body.get("usuario") or "").strip()
        password = str(body.get("password") or "")
        if len(username) < 3 or len(password) < 4:
            return _error_response(
                environ,
                start_response,
                401,
                "INVALID_CREDENTIALS",
                "Usuario o contraseña incorrectos.",
                trace_id,
            )

        account = authenticate_operator(username, password)
        if not account:
            return _error_response(
                environ,
                start_response,
                401,
                "INVALID_CREDENTIALS",
                "Usuario o contraseña incorrectos.",
                trace_id,
            )

        kv_delete(f"ratelimit:login:{ip}")
        access_token = create_signed_token(
            account["id"], account["username"], account["full_name"], account["role"], "access"
        )
        refresh_token = create_signed_token(
            account["id"], account["username"], account["full_name"], account["role"], "refresh"
        )
        cookie_headers = build_auth_cookie_headers(environ, access_token, refresh_token)
        cookie_headers.append(("Cache-Control", "no-store"))
        return _json_response(
            environ,
            start_response,
            200,
            _build_profile_payload(account, trace_id),
            trace_id,
            extra_headers=cookie_headers,
        )

    if route == "/auth/refresh" and method == "POST":
        raw_refresh = extract_cookie_value(environ, REFRESH_COOKIE_NAME)
        if not raw_refresh:
            return _error_response(
                environ,
                start_response,
                401,
                "MISSING_REFRESH_COOKIE",
                "No se encontró la cookie HttpOnly de refresco.",
                trace_id,
            )

        claims = verify_signed_token(raw_refresh, expected_type="refresh")
        if not claims:
            return _error_response(
                environ,
                start_response,
                401,
                "INVALID_REFRESH_TOKEN",
                "El Refresh Token expiró o es inválido.",
                trace_id,
                extra_headers=build_clear_cookie_headers(environ),
            )

        jti = str(claims.get("jti", ""))
        exp_ts = int(claims.get("exp", 0))
        if jti and is_jti_revoked(jti):
            return _error_response(
                environ,
                start_response,
                401,
                "REFRESH_TOKEN_REVOKED",
                "El Refresh Token ya fue utilizado o revocado.",
                trace_id,
                extra_headers=build_clear_cookie_headers(environ),
            )

        account = get_active_operator_by_username(str(claims.get("sub", "")))
        if not account:
            return _error_response(
                environ,
                start_response,
                401,
                "OPERATOR_ACCOUNT_INACTIVE",
                "Cuenta de operador inactiva.",
                trace_id,
                extra_headers=build_clear_cookie_headers(environ),
            )

        if jti:
            revoke_jti(jti, exp_ts)

        new_access = create_signed_token(
            account["id"], account["username"], account["full_name"], account["role"], "access"
        )
        new_refresh = create_signed_token(
            account["id"], account["username"], account["full_name"], account["role"], "refresh"
        )
        cookie_headers = build_auth_cookie_headers(environ, new_access, new_refresh)
        cookie_headers.append(("Cache-Control", "no-store"))
        return _json_response(
            environ,
            start_response,
            200,
            _build_profile_payload(account, trace_id),
            trace_id,
            extra_headers=cookie_headers,
        )

    if route == "/auth/me" and method == "GET":
        operator = _require_authenticated_operator(environ, trace_id)
        if not operator:
            return _error_response(
                environ,
                start_response,
                401,
                "UNAUTHENTICATED",
                "Sesión no autenticada o expirada.",
                trace_id,
                extra_headers=[("Cache-Control", "no-store")],
            )
        return _json_response(
            environ,
            start_response,
            200,
            operator,
            trace_id,
            extra_headers=[("Cache-Control", "no-store")],
        )

    if route == "/auth/logout" and method == "POST":
        for cookie_name, tok_type in ((ACCESS_COOKIE_NAME, "access"), (REFRESH_COOKIE_NAME, "refresh")):
            raw_tok = extract_cookie_value(environ, cookie_name)
            if raw_tok:
                claims = verify_signed_token(raw_tok, expected_type=tok_type)
                if claims and claims.get("jti"):
                    revoke_jti(str(claims["jti"]), int(claims.get("exp", 0)))

        raw_bearer = extract_access_token(environ)
        if raw_bearer:
            claims = verify_signed_token(raw_bearer, expected_type="access")
            if claims and claims.get("jti"):
                revoke_jti(str(claims["jti"]), int(claims.get("exp", 0)))

        clear_headers = build_clear_cookie_headers(environ) + [("Cache-Control", "no-store")]
        return _json_response(
            environ,
            start_response,
            200,
            {"status": "ok", "message": "Sesión cerrada correctamente."},
            trace_id,
            extra_headers=clear_headers,
        )

    # =========================================================================
    # 3. Visualizacion de Evidencias (`/evidence/...` y `/transactions/evidence/...`)
    # =========================================================================
    m_ev = re.match(r"^(?:/transactions)?/evidence/(.+)$", route)
    if m_ev and method == "GET":
        rel_path = urllib.parse.unquote(m_ev.group(1))
        found = read_evidence_file(rel_path)
        if not found:
            return _error_response(
                environ,
                start_response,
                404,
                "EVIDENCE_NOT_FOUND",
                "No se encontró la evidencia fotográfica solicitada.",
                trace_id,
            )
        img_bytes, mime_type, fname = found
        headers = [
            ("Content-Type", mime_type),
            ("Content-Length", str(len(img_bytes))),
            ("Cache-Control", "public, max-age=86400, immutable"),
            ("Cross-Origin-Resource-Policy", "cross-origin"),
            ("X-Content-Type-Options", "nosniff"),
            ("Content-Disposition", f'inline; filename="{fname}"'),
            ("X-Trace-ID", trace_id),
        ] + _cors_headers(environ)
        start_response("200 OK", headers)
        return [img_bytes]

    # =========================================================================
    # 4. Balance Volumetrico en Tiempo Real (`GET /analytics/balance`)
    # =========================================================================
    if route == "/analytics/balance" and method == "GET":
        operator = _require_authenticated_operator(environ, trace_id)
        if not operator:
            return _error_response(environ, start_response, 401, "UNAUTHENTICATED", "Debe iniciar sesión.", trace_id)
        balance = get_realtime_volumetric_balance()
        return _json_response(environ, start_response, 200, balance, trace_id)

    # =========================================================================
    # 5. Transacciones de Gasoil (`GET /transactions` y `POST /transactions`)
    # =========================================================================
    if route == "/transactions":
        operator = _require_authenticated_operator(environ, trace_id)
        if not operator:
            return _error_response(environ, start_response, 401, "UNAUTHENTICATED", "Debe iniciar sesión.", trace_id)

        ip = _client_ip(environ)
        rate_limit = max(5, get_env_int("TX_RATE_LIMIT_PER_MIN", 30))
        req_count, reset_sec = kv_incr_window(f"ratelimit:transactions:{ip}", 60)
        rl_headers = [
            ("X-RateLimit-Limit", str(rate_limit)),
            ("X-RateLimit-Remaining", str(max(0, rate_limit - req_count))),
            ("X-RateLimit-Reset", str(reset_sec)),
        ]
        if req_count > rate_limit:
            return _error_response(
                environ,
                start_response,
                429,
                "RATE_LIMIT_EXCEEDED",
                "Límite de peticiones por minuto alcanzado. Espere unos segundos.",
                trace_id,
                extra_headers=rl_headers,
            )

        if method == "GET":
            if str(operator.get("role") or "").upper() != "ADMINISTRADOR":
                return _error_response(
                    environ,
                    start_response,
                    403,
                    "FORBIDDEN_ADMIN_ONLY",
                    "Solo los administradores pueden visualizar el historial de movimientos.",
                    trace_id,
                    extra_headers=rl_headers,
                )
            try:
                limit_val = int(query.get("limit", ["20"])[0])
            except ValueError:
                limit_val = 20
            cursor_val = query.get("cursor", [None])[0]
            date_from = query.get("date_from", [None])[0]
            date_to = query.get("date_to", [None])[0]
            tx_type = (query.get("transaction_type", [""])[0] or "").strip().upper() or None
            op_type = (query.get("operator_type", [""])[0] or "").strip().upper() or None
            op_name = (query.get("operator_name", [""])[0] or "").strip() or None
            tank_id_param = (query.get("tank_id", [""])[0] or "").strip().upper() or None

            if tx_type and tx_type not in VALID_TX_TYPES:
                return _error_response(
                    environ, start_response, 422, "INVALID_FILTER", "Tipo de transacción inválido.", trace_id, extra_headers=rl_headers
                )
            if op_type and op_type not in VALID_ROLES:
                return _error_response(
                    environ, start_response, 422, "INVALID_FILTER", "Tipo de operador inválido.", trace_id, extra_headers=rl_headers
                )
            if tank_id_param and tank_id_param not in ("TANQUE_1", "TANQUE_2"):
                return _error_response(
                    environ, start_response, 422, "INVALID_FILTER", "Identificador de tanque inválido (use TANQUE_1 o TANQUE_2).", trace_id, extra_headers=rl_headers
                )
            if date_from:
                try:
                    parse_utc_datetime(date_from)
                except ValueError:
                    return _error_response(
                        environ,
                        start_response,
                        422,
                        "INVALID_DATE_FILTER",
                        "El parámetro 'date_from' no es una fecha ISO-8601 válida.",
                        trace_id,
                        extra_headers=rl_headers,
                    )
            if date_to:
                try:
                    parse_utc_datetime(date_to)
                except ValueError:
                    return _error_response(
                        environ,
                        start_response,
                        422,
                        "INVALID_DATE_FILTER",
                        "El parámetro 'date_to' no es una fecha ISO-8601 válida.",
                        trace_id,
                        extra_headers=rl_headers,
                    )

            try:
                page = list_transactions_paginated(
                    limit=limit_val,
                    cursor=cursor_val,
                    date_from=date_from,
                    date_to=date_to,
                    transaction_type=tx_type,
                    operator_type=op_type,
                    operator_name=op_name,
                    tank_id=tank_id_param,
                )
            except ValueError as exc:
                return _error_response(
                    environ,
                    start_response,
                    400,
                    "INVALID_PAGINATION_CURSOR",
                    str(exc),
                    trace_id,
                    extra_headers=rl_headers,
                )

            return _json_response(environ, start_response, 200, page, trace_id, extra_headers=rl_headers)

        if method == "POST":
            raw_idem = str(environ.get("HTTP_X_IDEMPOTENCY_KEY", "")).strip()
            if not raw_idem:
                return _error_response(
                    environ,
                    start_response,
                    422,
                    "MISSING_IDEMPOTENCY_KEY",
                    "La cabecera 'X-Idempotency-Key' (UUID) es obligatoria.",
                    trace_id,
                    extra_headers=rl_headers,
                )
            try:
                idem_key = str(uuid.UUID(raw_idem))
            except ValueError:
                return _error_response(
                    environ,
                    start_response,
                    422,
                    "INVALID_IDEMPOTENCY_KEY",
                    "La cabecera 'X-Idempotency-Key' debe ser un UUID válido.",
                    trace_id,
                    extra_headers=rl_headers,
                )

            # 1. Reproduccion instantanea si la clave de idempotencia ya fue procesada
            existing_tx = get_transaction_by_idempotency(idem_key)
            if existing_tx is not None:
                replay_headers = rl_headers + [
                    ("X-Idempotency-Key", idem_key),
                    ("X-Idempotency-Replayed", "true"),
                ]
                return _json_response(
                    environ, start_response, 200, existing_tx, trace_id, extra_headers=replay_headers
                )

            # 2. Bloqueo atomico en vuelo en SQL para evitar carreras concurrentes
            lock_key = f"idempotency:lock:{idem_key}"
            if not kv_set_nx(lock_key, trace_id, 60):
                existing_retry = get_transaction_by_idempotency(idem_key)
                if existing_retry is not None:
                    replay_headers = rl_headers + [
                        ("X-Idempotency-Key", idem_key),
                        ("X-Idempotency-Replayed", "true"),
                    ]
                    return _json_response(
                        environ, start_response, 200, existing_retry, trace_id, extra_headers=replay_headers
                    )
                return _error_response(
                    environ,
                    start_response,
                    409,
                    "IDEMPOTENCY_REQUEST_IN_FLIGHT",
                    "Esta operación ya se encuentra en proceso de registro.",
                    trace_id,
                    extra_headers=rl_headers,
                )

            try:
                ctype = str(environ.get("CONTENT_TYPE", "")).lower()
                raw_dto: Dict[str, Any] = {}
                image_bytes = b""

                if "multipart/form-data" in ctype:
                    fields, files = _parse_multipart_request(environ)
                    if "payload" in fields and fields["payload"].strip():
                        try:
                            parsed = json.loads(fields["payload"])
                            if not isinstance(parsed, dict) or _contains_nul_byte(parsed):
                                raise ValueError("Objeto JSON válido sin caracteres nulos requerido")
                            raw_dto = parsed
                        except Exception as exc:
                            return _error_response(
                                environ,
                                start_response,
                                422,
                                "INVALID_JSON_PAYLOAD",
                                f"JSON inválido en campo 'payload': {exc}",
                                trace_id,
                                extra_headers=rl_headers,
                            )
                    else:
                        raw_dto = dict(fields)

                    if "evidence_photo" not in files:
                        return _error_response(
                            environ,
                            start_response,
                            422,
                            "MISSING_EVIDENCE_PHOTO",
                            "Debe adjuntar la fotografía de evidencia ('evidence_photo').",
                            trace_id,
                            extra_headers=rl_headers,
                        )
                    image_bytes = files["evidence_photo"][2]

                elif "application/json" in ctype:
                    body = _read_json_body(environ)
                    raw_dto = dict(body)
                    b64_img = str(body.get("evidence_data_url") or body.get("evidence_base64") or "")
                    if "," in b64_img:
                        b64_img = b64_img.split(",", 1)[1]
                    if not b64_img:
                        return _error_response(
                            environ,
                            start_response,
                            422,
                            "MISSING_EVIDENCE_PHOTO",
                            "Debe adjuntar la fotografía de evidencia.",
                            trace_id,
                            extra_headers=rl_headers,
                        )
                    try:
                        image_bytes = base64.b64decode(b64_img)
                    except Exception:
                        return _error_response(
                            environ,
                            start_response,
                            400,
                            "INVALID_BASE64",
                            "Codificación Base64 de evidencia inválida.",
                            trace_id,
                            extra_headers=rl_headers,
                        )
                else:
                    return _error_response(
                        environ,
                        start_response,
                        415,
                        "UNSUPPORTED_CONTENT_TYPE",
                        "Use 'multipart/form-data' o 'application/json'.",
                        trace_id,
                        extra_headers=rl_headers,
                    )

                # Validar reglas de dominio antes de almacenar archivo
                try:
                    clean_dto = _validate_transaction_input(raw_dto)
                except ValueError as exc:
                    return _error_response(
                        environ,
                        start_response,
                        422,
                        "DOMAIN_VALIDATION_ERROR",
                        str(exc),
                        trace_id,
                        extra_headers=rl_headers,
                    )

                user_role = str(operator.get("role") or "").upper()
                if user_role == "OPERADOR_INTERNO" and clean_dto["transaction_type"] == "CARGA":
                    return _error_response(
                        environ,
                        start_response,
                        403,
                        "FORBIDDEN_OPERATION",
                        "Los operadores solo pueden registrar descargas o traslados desde Tanque 2 hacia Tanque 1, no cargas de combustible.",
                        trace_id,
                        extra_headers=rl_headers,
                    )
                if user_role != "ADMINISTRADOR" and clean_dto["operator_type"] != user_role:
                    return _error_response(
                        environ,
                        start_response,
                        403,
                        "FORBIDDEN_ROLE_MISMATCH",
                        "No puede registrar operaciones bajo un perfil distinto al de su cuenta.",
                        trace_id,
                        extra_headers=rl_headers,
                    )

                # Validar Magic Bytes, tamano <= 5 MB y almacenar evidencia
                try:
                    stored_ev = store_validated_evidence(image_bytes)
                except ValueError as exc:
                    err_tag = str(exc)
                    if err_tag == "PAYLOAD_TOO_LARGE":
                        return _error_response(
                            environ,
                            start_response,
                            413,
                            "PAYLOAD_TOO_LARGE",
                            "La fotografía supera el límite de 5 MB.",
                            trace_id,
                            extra_headers=rl_headers,
                        )
                    return _error_response(
                        environ,
                        start_response,
                        415,
                        "UNSUPPORTED_MEDIA_TYPE",
                        "El archivo enviado no es una imagen válida (se permite JPEG, PNG o WebP).",
                        trace_id,
                        extra_headers=rl_headers,
                    )

                try:
                    tx_record, is_dup = insert_fuel_transaction(
                        transaction_type=clean_dto["transaction_type"],
                        operator_type=clean_dto["operator_type"],
                        operator_name=clean_dto["operator_name"],
                        vehicle_plate=clean_dto["vehicle_plate"],
                        volume_liters=clean_dto["volume_liters"],
                        purpose=clean_dto["purpose"],
                        tank_final_level=clean_dto["tank_final_level"],
                        evidence_photo_url=stored_ev["public_url"],
                        evidence_sha256=stored_ev["sha256_hash"],
                        idempotency_key=idem_key,
                        created_by_account_id=operator["id"],
                        client_timestamp=clean_dto["client_timestamp"],
                        trace_id=trace_id,
                        tank_id=clean_dto["tank_id"],
                    )
                except ValueError as exc:
                    return _error_response(
                        environ,
                        start_response,
                        422,
                        "DOMAIN_VALIDATION_ERROR",
                        str(exc),
                        trace_id,
                        extra_headers=rl_headers,
                    )

                out_headers = rl_headers + [
                    ("X-Idempotency-Key", idem_key),
                    ("X-Idempotency-Replayed", "true" if is_dup else "false"),
                ]
                return _json_response(
                    environ,
                    start_response,
                    200 if is_dup else 201,
                    tx_record,
                    trace_id,
                    extra_headers=out_headers,
                )
            except ValueError as exc:
                if str(exc) == "PAYLOAD_TOO_LARGE":
                    return _error_response(
                        environ, start_response, 413, "PAYLOAD_TOO_LARGE", "El tamaño supera 5 MB.", trace_id, extra_headers=rl_headers
                    )
                return _error_response(
                    environ, start_response, 400, "BAD_REQUEST", f"Petición malformada: {exc}", trace_id, extra_headers=rl_headers
                )
            finally:
                kv_delete(lock_key)

    # =========================================================================
    # 6. Administracion Corporativa RBAC (`/admin/*`)
    # =========================================================================
    if route.startswith("/admin/"):
        operator = _require_authenticated_operator(environ, trace_id)
        if not operator:
            return _error_response(
                environ, start_response, 401, "UNAUTHENTICATED", "Debe iniciar sesión.", trace_id
            )
        if operator["role"] != "ADMINISTRADOR":
            return _error_response(
                environ,
                start_response,
                403,
                "FORBIDDEN_ADMIN_ONLY",
                "Acceso restringido exclusivamente al rol ADMINISTRADOR.",
                trace_id,
            )

        if route == "/admin/operators" and method == "GET":
            return _json_response(environ, start_response, 200, list_all_operators(), trace_id)

        if route == "/admin/operators" and method == "POST":
            try:
                body = _read_json_body(environ)
            except Exception:
                return _error_response(environ, start_response, 400, "INVALID_JSON", "JSON inválido.", trace_id)

            username = str(body.get("username") or "").strip().lower()
            password = str(body.get("password") or "").strip()
            full_name = str(body.get("full_name") or "").strip()
            role = str(body.get("role") or "OPERADOR_INTERNO").strip().upper()

            if not USERNAME_REGEX.match(username):
                return _error_response(
                    environ,
                    start_response,
                    422,
                    "INVALID_USERNAME",
                    "El usuario debe tener entre 3 y 64 caracteres alfanuméricos, guiones o guion bajo.",
                    trace_id,
                )
            if len(password) < 8 or len(password) > 128:
                return _error_response(
                    environ,
                    start_response,
                    422,
                    "INVALID_PASSWORD",
                    "La contraseña debe tener entre 8 y 128 caracteres.",
                    trace_id,
                )
            if len(full_name) < 3 or len(full_name) > 100:
                return _error_response(
                    environ,
                    start_response,
                    422,
                    "INVALID_FULL_NAME",
                    "El nombre completo debe tener entre 3 y 100 caracteres.",
                    trace_id,
                )
            if role not in VALID_ROLES:
                return _error_response(
                    environ, start_response, 422, "INVALID_ROLE", "Rol de usuario no válido.", trace_id
                )

            try:
                created = create_operator_account(username, password, full_name, role)
            except ValueError as exc:
                if str(exc) == "USERNAME_ALREADY_EXISTS":
                    return _error_response(
                        environ,
                        start_response,
                        409,
                        "USERNAME_ALREADY_EXISTS",
                        f"El nombre de usuario '{username}' ya se encuentra registrado.",
                        trace_id,
                    )
                raise

            return _json_response(environ, start_response, 201, created, trace_id)

        if route == "/admin/transactions/all" and method == "GET":
            try:
                lim = int(query.get("limit", ["250"])[0])
            except ValueError:
                lim = 250
            return _json_response(
                environ, start_response, 200, list_all_transactions_for_admin(lim), trace_id
            )

        # Acciones sobre un operador especifico (verbos REST + subrutas POST compatibles con ModSecurity)
        m_op = re.match(r"^/admin/operators/([^/]+)(?:/(toggle-active|update|delete))?$", route)
        if m_op:
            op_id = urllib.parse.unquote(m_op.group(1)).strip()
            action = m_op.group(2)

            # Activar / Desactivar
            if action == "toggle-active" and method in ("PATCH", "POST"):
                if op_id == operator["id"]:
                    return _error_response(
                        environ,
                        start_response,
                        400,
                        "CANNOT_DEACTIVATE_SELF",
                        "No puede desactivar su propia cuenta de administrador en uso.",
                        trace_id,
                    )
                toggled = toggle_operator_account(op_id)
                if not toggled:
                    return _error_response(
                        environ, start_response, 404, "OPERATOR_NOT_FOUND", "Cuenta no encontrada.", trace_id
                    )
                return _json_response(environ, start_response, 200, toggled, trace_id)

            # Actualizar nombre / rol / contrasena
            if (method == "PUT" and not action) or (method == "POST" and action == "update"):
                try:
                    body = _read_json_body(environ)
                except Exception:
                    return _error_response(environ, start_response, 400, "INVALID_JSON", "JSON inválido.", trace_id)

                new_name = body.get("full_name")
                if new_name is not None:
                    new_name = str(new_name).strip()
                    if len(new_name) < 3 or len(new_name) > 100:
                        return _error_response(
                            environ,
                            start_response,
                            422,
                            "INVALID_FULL_NAME",
                            "El nombre completo debe tener entre 3 y 100 caracteres.",
                            trace_id,
                        )

                new_role = body.get("role")
                if new_role is not None:
                    new_role = str(new_role).strip().upper()
                    if new_role not in VALID_ROLES:
                        return _error_response(
                            environ, start_response, 422, "INVALID_ROLE", "Rol inválido.", trace_id
                        )
                    if op_id == operator["id"] and new_role != "ADMINISTRADOR":
                        return _error_response(
                            environ,
                            start_response,
                            400,
                            "CANNOT_DEMOTE_SELF",
                            "No puede quitarse el rol de Administrador a su propia cuenta activa.",
                            trace_id,
                        )

                new_pw = body.get("password")
                if new_pw is not None and str(new_pw).strip() != "":
                    new_pw = str(new_pw).strip()
                    if len(new_pw) < 8 or len(new_pw) > 128:
                        return _error_response(
                            environ,
                            start_response,
                            422,
                            "INVALID_PASSWORD",
                            "La nueva contraseña debe tener entre 8 y 128 caracteres.",
                            trace_id,
                        )
                else:
                    new_pw = None

                updated = update_operator_account(
                    op_id, full_name=new_name, role=new_role, password=new_pw
                )
                if not updated:
                    return _error_response(
                        environ, start_response, 404, "OPERATOR_NOT_FOUND", "Cuenta no encontrada.", trace_id
                    )
                return _json_response(environ, start_response, 200, updated, trace_id)

            # Eliminar cuenta
            if (method == "DELETE" and not action) or (method == "POST" and action == "delete"):
                if op_id == operator["id"]:
                    return _error_response(
                        environ,
                        start_response,
                        400,
                        "CANNOT_DELETE_SELF",
                        "No puede eliminar su propia cuenta de administrador en sesión.",
                        trace_id,
                    )
                deleted = delete_operator_account(op_id)
                if not deleted:
                    return _error_response(
                        environ, start_response, 404, "OPERATOR_NOT_FOUND", "Cuenta no encontrada.", trace_id
                    )
                if method == "DELETE":
                    headers = [("Content-Length", "0"), ("X-Trace-ID", trace_id)] + _cors_headers(environ)
                    start_response("204 No Content", headers)
                    return [b""]
                return _json_response(
                    environ, start_response, 200, {"status": "ok", "deleted_id": op_id}, trace_id
                )

    return _error_response(
        environ,
        start_response,
        404,
        "ROUTE_NOT_FOUND",
        f"Ruta API no encontrada: {route}",
        trace_id,
    )


# =============================================================================
# Servidor Local Integrado para Desarrollo y Pruebas (Web Estatica + API /api)
# Uso local: python api/wsgi_app.py
# =============================================================================
def dev_static_and_api_app(environ: Dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
    path = str(environ.get("PATH_INFO", "/") or "/")
    if path == "/api" or path.startswith("/api/") or path.startswith("/v1/"):
        return application(environ, start_response)

    rel_path = urllib.parse.unquote(path.lstrip("/"))
    if rel_path == "favicon.ico":
        rel_path = "assets/images/icons/icon-192x192.svg"
    elif not rel_path or rel_path.endswith("/"):
        rel_path = os.path.join(rel_path, "index.html")

    norm_parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
    base_lower = (norm_parts[-1] if norm_parts else "").lower()
    blocked_exts = (".py", ".pyc", ".pyo", ".pyd", ".sql", ".sqlite", ".sqlite3", ".db", ".log", ".key", ".bak", ".md", ".sh", ".bat", ".ini", ".toml")
    if (
        any(part in ("api", "database", "tests", "grupo_nouma") or part.startswith(".") for part in norm_parts)
        or base_lower.endswith(blocked_exts)
    ):
        start_response("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"403 Acceso denegado"]

    root_abs = os.path.abspath(PROJECT_ROOT)
    full_path = os.path.abspath(os.path.join(root_abs, rel_path))
    if os.path.commonpath([root_abs, full_path]) != root_abs or not os.path.isfile(full_path):
        start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"404 Recurso no encontrado"]

    ctype, _ = mimetypes.guess_type(full_path)
    if full_path.endswith(".webp"):
        ctype = "image/webp"
    elif full_path.endswith(".svg"):
        ctype = "image/svg+xml"
    elif full_path.endswith(".js"):
        ctype = "application/javascript; charset=utf-8"
    elif full_path.endswith(".css"):
        ctype = "text/css; charset=utf-8"
    elif full_path.endswith(".html"):
        ctype = "text/html; charset=utf-8"

    with open(full_path, "rb") as fh:
        data = fh.read()

    headers = [
        ("Content-Type", ctype or "application/octet-stream"),
        ("Content-Length", str(len(data))),
    ]
    if os.path.basename(full_path) in ("sw.js", "index.html", "manifest.json"):
        headers.append(("Cache-Control", "no-cache, no-store, must-revalidate"))
    if os.path.basename(full_path) == "sw.js":
        headers.append(("Service-Worker-Allowed", "/"))

    start_response("200 OK", headers)
    return [data]


if __name__ == "__main__":
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIServer, make_server

    class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    ensure_db()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Vencatalyst Control de Combustible activo en http://{host}:{port}")
    with make_server(host, port, dev_static_and_api_app, server_class=ThreadingWSGIServer) as srv:
        srv.serve_forever()

