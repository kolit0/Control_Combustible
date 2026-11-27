"""Punto de Entrada CloudLinux Phusion Passenger / LiteSpeed WSGI para cPanel.
==============================================================================
Configuracion en cPanel -> Setup Python App:
  - Python Version:           3.10 / 3.11 / 3.12+ (cualquiera disponible)
  - Application Root:         combustible.vencatalyst.com.ve/api
  - Application URL:          combustible.vencatalyst.com.ve -> api
  - Application Startup File: passenger_wsgi.py
  - Application Entry Point:  application

Diseno anti-errores basado en `grupo_nouma/api/passenger_wsgi.py`:
  1. Importa directamente desde `wsgi_app.py` (nunca se importa a si mismo ni usa
     `importlib.util` / `load_source`, eliminando por completo `RecursionError`).
  2. No escribe tildes en `sys.stderr` ni usa `os.environ` con valores no-ASCII,
     eliminando `UnicodeEncodeError` bajo locales POSIX/C.
  3. Expone diagnostico claro en JSON o texto plano si faltase alguna libreria.
"""

import json
import os
import sys
import traceback

API_DIR = os.path.dirname(os.path.abspath(__file__))
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

_startup_error = None
_real_application = None

try:
    from wsgi_app import application as _real_application
except Exception:
    _startup_error = traceback.format_exc()


def application(environ, start_response):
    if _startup_error or _real_application is None:
        accept = str(environ.get("HTTP_ACCEPT", "")).lower()
        if "application/json" in accept:
            payload = {
                "status": "error",
                "code": "WSGI_STARTUP_ERROR",
                "message": "Error al iniciar la aplicacion Python en cPanel. Revise requirements.txt y variables de entorno.",
                "detail": {
                    "code": "WSGI_STARTUP_ERROR",
                    "message": "Error al iniciar la aplicacion Python en cPanel.",
                    "traceback": _startup_error,
                },
            }
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        else:
            body = (
                "ERROR 500 AL INICIAR PYTHON WSGI EN CPANEL (CONTROL DE COMBUSTIBLE):\n"
                "====================================================================\n\n"
                f"{_startup_error}\n\n"
                "Pasos de verificacion en cPanel -> Setup Python App:\n"
                "1. Verifique haber ejecutado 'Run Pip Install' sobre requirements.txt.\n"
                "2. Verifique el archivo api/.env o las Environment Variables (DB_ENGINE, DB_NAME, DB_USER, DB_PASSWORD).\n"
                "3. Presione 'Restart' en la aplicacion Python de cPanel.\n"
            ).encode("utf-8")
            ctype = "text/plain; charset=utf-8"

        start_response(
            "500 Internal Server Error",
            [
                ("Content-Type", ctype),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ],
        )
        return [body]

    started = False

    def _wrapped_start_response(status, response_headers, exc_info=None):
        nonlocal started
        started = True
        return start_response(status, response_headers, exc_info) if exc_info else start_response(status, response_headers)

    try:
        return _real_application(environ, _wrapped_start_response)
    except Exception:
        tb_text = traceback.format_exc()
        err_stream = environ.get("wsgi.errors")
        if err_stream is not None:
            try:
                err_stream.write(tb_text.encode("ascii", errors="backslashreplace").decode("ascii") + "\n")
                if hasattr(err_stream, "flush"):
                    err_stream.flush()
            except Exception:
                pass
        if started:
            return [b""]
        payload = {
            "status": "error",
            "code": "INTERNAL_SERVER_ERROR",
            "message": "Error interno al procesar la solicitud.",
            "detail": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "Error interno al procesar la solicitud.",
            },
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        start_response(
            "500 Internal Server Error",
            [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ],
        )
        return [body]

