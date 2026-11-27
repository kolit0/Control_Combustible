"""Configuracion y registro seguro para entornos CloudLinux Passenger / LiteSpeed.

Disenado especificamente para evitar `UnicodeEncodeError` bajo locales POSIX/C (ASCII):
1. El archivo `.env` se lee en UTF-8 hacia un diccionario interno en memoria sin
   invocar `os.environ[key] = val` (`putenv`), evitando fallos con tildes o simbolos.
2. Los eventos de diagnostico se escriben en UTF-8 hacia `api/data/gasoil_api.log`
   sin emitir caracteres no-ASCII hacia `sys.stderr` / `wsgi.errors`.
"""

import datetime
import json
import os
from typing import Any, Dict, Optional, TextIO

API_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(API_DIR, ".."))
DATA_DIR = os.path.join(API_DIR, "data")
DEFAULT_ENV_PATH = os.path.join(API_DIR, ".env")
LOG_FILE_PATH = os.path.join(DATA_DIR, "gasoil_api.log")
MAX_LOG_BYTES = 1024 * 1024  # 1 MB

_DOTENV_CACHE: Dict[str, str] = {}
_DOTENV_MTIME: Optional[float] = None
_DOTENV_PATH: str = DEFAULT_ENV_PATH


def load_dotenv_dict(env_path: Optional[str] = None, force: bool = False) -> Dict[str, str]:
    """Carga variables de un archivo `.env` en UTF-8 sin mutar `os.environ`."""
    global _DOTENV_CACHE, _DOTENV_MTIME, _DOTENV_PATH

    target = env_path or _DOTENV_PATH
    if not os.path.isfile(target):
        if force or env_path is not None:
            _DOTENV_CACHE = {}
            _DOTENV_MTIME = None
            _DOTENV_PATH = target
        return _DOTENV_CACHE

    try:
        mtime = os.path.getmtime(target)
    except OSError:
        return _DOTENV_CACHE

    if not force and target == _DOTENV_PATH and _DOTENV_MTIME == mtime:
        return _DOTENV_CACHE

    parsed: Dict[str, str] = {}
    try:
        with open(target, "r", encoding="utf-8-sig", errors="replace") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                    val = val[1:-1]
                elif " #" in val or "\t#" in val:
                    for idx, ch in enumerate(val):
                        if ch == "#" and idx > 0 and val[idx - 1] in (" ", "\t"):
                            val = val[:idx].rstrip()
                            break
                if key:
                    parsed[key] = val
    except OSError:
        return _DOTENV_CACHE

    _DOTENV_CACHE = parsed
    _DOTENV_MTIME = mtime
    _DOTENV_PATH = target
    return _DOTENV_CACHE


def get_env(key: str, default: str = "") -> str:
    """Obtiene una variable desde `os.environ` (cPanel UI) o desde `api/.env`."""
    raw_os = os.environ.get(key)
    if raw_os is not None and raw_os != "":
        return str(raw_os).strip()
    dotenv_map = load_dotenv_dict()
    val = dotenv_map.get(key)
    if val is not None and val != "":
        return val
    return default


def get_env_bool(key: str, default: bool = False) -> bool:
    raw = get_env(key, "").lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on", "si")


def get_env_int(key: str, default: int = 0) -> int:
    raw = get_env(key, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def get_env_float(key: str, default: float = 0.0) -> float:
    raw = get_env(key, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


DEFAULT_TANK_1_CAPACITY = 1500.0
DEFAULT_TANK_2_CAPACITY = 1500.0
VALID_TANK_IDS = ("TANQUE_1", "TANQUE_2")


def to_ascii_safe(text: str) -> str:
    """Garantiza que una cadena solo contenga caracteres ASCII (<128) para streams POSIX."""
    return str(text).encode("ascii", errors="backslashreplace").decode("ascii")


def write_ascii_stream(stream: Optional[TextIO], text: str) -> None:
    """Escribe de forma segura en `wsgi.errors` o `sys.stderr` aun con locale ASCII."""
    if stream is None:
        return
    try:
        stream.write(to_ascii_safe(text) + "\n")
        if hasattr(stream, "flush"):
            stream.flush()
    except Exception:
        pass


def safe_log(level: str, message: str, extra: Optional[Dict[str, Any]] = None) -> None:
    """Registra eventos en UTF-8 en `api/data/gasoil_api.log` sin tocar `stderr`."""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        log_path = os.path.join(DATA_DIR, "gasoil_api.log")
        if os.path.isfile(log_path) and os.path.getsize(log_path) > MAX_LOG_BYTES:
            backup = log_path + ".1"
            try:
                if os.path.exists(backup):
                    os.remove(backup)
                os.replace(log_path, backup)
            except OSError:
                pass

        record: Dict[str, Any] = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "level": level.upper(),
            "msg": str(message),
        }
        if extra:
            record["extra"] = extra

        with open(log_path, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass
