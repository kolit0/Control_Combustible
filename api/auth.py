"""Modulo de Seguridad y Autenticacion para Control de Combustible (Gasoil).

Basado en la arquitectura probada en cPanel de `grupo_nouma/api/auth.py`:
- PBKDF2-HMAC-SHA256 (biblioteca estandar de Python, cero extensiones C fragiles).
- Tokens firmados HMAC-SHA256 (`access` y `refresh` con `jti` unico) compatibles
  con multiples procesos worker de CloudLinux Passenger / LiteSpeed.
- Entrega en Cookies `HttpOnly` + soporte de cabecera `Authorization: Bearer` para CLI.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from http.cookies import SimpleCookie
from typing import Any, Dict, List, Optional, Tuple

import config
from config import get_env, get_env_int
from uuid7 import uuid7_str

PBKDF2_ITERATIONS = 260_000
ACCESS_COOKIE_NAME = "gasoil_access_token"
REFRESH_COOKIE_NAME = "gasoil_refresh_token"


def get_access_ttl_seconds() -> int:
    minutes = get_env_int("TOKEN_ACCESS_MINUTES", 60)
    return max(60, minutes * 60)


def get_refresh_ttl_seconds() -> int:
    days = get_env_int("TOKEN_REFRESH_DAYS", 7)
    return max(3600, days * 86400)


_PLACEHOLDER_PREFIXES = (
    "cambiar_por_",
    "una_cadena_",
    "changeme",
    "replace_with_",
    "tu_clave_",
)


def _is_placeholder_secret(raw_key: str) -> bool:
    low = raw_key.strip().lower()
    return any(low.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


def get_secret_key() -> bytes:
    """Obtiene la clave secreta desde configuracion o archivo persistente compartido entre workers."""
    env_key = get_env("GASOIL_SECRET_KEY", "") or get_env("SECRET_KEY", "")
    if env_key and len(env_key) >= 16 and not _is_placeholder_secret(env_key):
        return env_key.encode("utf-8")

    os.makedirs(config.DATA_DIR, exist_ok=True)
    key_file = os.path.join(config.DATA_DIR, ".secret_key")
    if os.path.isfile(key_file):
        try:
            with open(key_file, "rb") as fh:
                raw = fh.read().strip()
                if len(raw) >= 32:
                    return raw
        except OSError:
            pass

    generated = secrets.token_hex(32).encode("ascii")
    try:
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, generated)
        finally:
            os.close(fd)
        return generated
    except FileExistsError:
        try:
            with open(key_file, "rb") as fh:
                raw = fh.read().strip()
                if len(raw) >= 32:
                    return raw
        except OSError:
            pass
    except OSError:
        try:
            with open(key_file, "wb") as fh:
                fh.write(generated)
        except OSError:
            pass
    return generated


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Genera un hash PBKDF2-HMAC-SHA256 con sal aleatoria."""
    if not salt:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifica contrasenas PBKDF2-HMAC-SHA256 en tiempo constante."""
    if not stored_hash:
        return False
    if stored_hash.startswith("pbkdf2_sha256$"):
        try:
            algo, iter_str, salt, digest_hex = stored_hash.split("$", 3)
            if algo != "pbkdf2_sha256":
                return False
            iterations = int(iter_str)
            dk = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt.encode("utf-8"),
                iterations,
            )
            return hmac.compare_digest(dk.hex(), digest_hex)
        except Exception:
            return False

    # Compatibilidad opcional si en algun entorno existiese pwdlib/argon2 instalado
    if stored_hash.startswith("$argon2"):
        try:
            from pwdlib import PasswordHash  # type: ignore

            return bool(PasswordHash.recommended().verify(password, stored_hash))
        except Exception:
            return False

    return False


def create_signed_token(
    account_id: str,
    username: str,
    full_name: str,
    role: str,
    token_type: str = "access",
    ttl_seconds: Optional[int] = None,
) -> str:
    """Crea un token compacto firmado con HMAC-SHA256 sin dependencias externas."""
    now = int(time.time())
    if ttl_seconds is None:
        ttl_seconds = (
            get_access_ttl_seconds()
            if token_type == "access"
            else get_refresh_ttl_seconds()
        )
    payload = {
        "uid": str(account_id),
        "sub": str(username),
        "full_name": str(full_name),
        "role": str(role),
        "type": token_type,
        "jti": uuid7_str(),
        "iat": now,
        "exp": now + int(ttl_seconds),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_signed_token(token: str, expected_type: Optional[str] = "access") -> Optional[Dict[str, Any]]:
    """Verifica firma HMAC-SHA256, vigencia `exp` y tipo (`access` o `refresh`)."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.rsplit(".", 1)
        expected_sig = hmac.new(
            get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None

        padding = "=" * (-len(payload_b64) % 4)
        payload_bytes = base64.urlsafe_b64decode(payload_b64 + padding)
        claims = json.loads(payload_bytes.decode("utf-8"))
        if int(claims.get("exp", 0)) < int(time.time()):
            return None
        if expected_type and claims.get("type") != expected_type:
            return None
        return claims
    except Exception:
        return None


def extract_cookie_value(environ: Dict[str, Any], cookie_name: str) -> Optional[str]:
    raw_cookie = environ.get("HTTP_COOKIE", "")
    if not raw_cookie:
        return None
    jar = SimpleCookie()
    try:
        jar.load(raw_cookie)
        if cookie_name in jar:
            val = jar[cookie_name].value.strip()
            return val or None
    except Exception:
        for chunk in raw_cookie.split(";"):
            part = chunk.strip()
            if part.startswith(cookie_name + "="):
                val = part.split("=", 1)[1].strip()
                return val or None
    return None


def extract_access_token(environ: Dict[str, Any]) -> Optional[str]:
    auth_header = environ.get("HTTP_AUTHORIZATION", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    return extract_cookie_value(environ, ACCESS_COOKIE_NAME)


def is_https_request(environ: Dict[str, Any]) -> bool:
    explicit = get_env("COOKIE_SECURE", "").strip().lower()
    if explicit in ("1", "true", "yes", "on", "si"):
        return True
    if explicit in ("0", "false", "no", "off"):
        return False

    if str(environ.get("wsgi.url_scheme", "")).lower() == "https":
        return True
    if str(environ.get("REQUEST_SCHEME", "")).lower() == "https":
        return True
    if str(environ.get("HTTPS", "")).lower() in ("on", "1", "true"):
        return True
    if str(environ.get("HTTP_X_FORWARDED_SSL", "")).lower() in ("on", "1", "true"):
        return True
    if str(environ.get("SERVER_PORT", "")).strip() == "443":
        return True
    proto = str(environ.get("HTTP_X_FORWARDED_PROTO", "")).split(",")[0].strip().lower()
    return proto == "https"


def build_auth_cookie_headers(
    environ: Dict[str, Any], access_token: str, refresh_token: str
) -> List[Tuple[str, str]]:
    secure_attr = "; Secure" if is_https_request(environ) else ""
    acc_ttl = get_access_ttl_seconds()
    ref_ttl = get_refresh_ttl_seconds()
    return [
        (
            "Set-Cookie",
            f"{ACCESS_COOKIE_NAME}={access_token}; Path=/; Max-Age={acc_ttl}; HttpOnly; SameSite=Lax{secure_attr}",
        ),
        (
            "Set-Cookie",
            f"{REFRESH_COOKIE_NAME}={refresh_token}; Path=/; Max-Age={ref_ttl}; HttpOnly; SameSite=Lax{secure_attr}",
        ),
    ]


def build_clear_cookie_headers(environ: Dict[str, Any]) -> List[Tuple[str, str]]:
    secure_attr = "; Secure" if is_https_request(environ) else ""
    return [
        (
            "Set-Cookie",
            f"{ACCESS_COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax{secure_attr}",
        ),
        (
            "Set-Cookie",
            f"{REFRESH_COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax{secure_attr}",
        ),
    ]

