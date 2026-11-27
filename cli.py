#!/usr/bin/env python3
"""CLI Corporativo de Telemetría e Inventario de Gasoil (Vencatalyst).

Permite interactuar con el backend local (`http://127.0.0.1:8000/api/v1`)
o con el despliegue en cPanel (`https://combustible.vencatalyst.com.ve/api/v1`)
definiendo la variable `GASOIL_API_URL`.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import getpass
import json
import mimetypes
import os
from pathlib import Path
import sys
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import uuid

for _stream in (sys.stdout, sys.stderr):
    reconf = getattr(_stream, "reconfigure", None)
    if callable(reconf):
        try:
            reconf(errors="replace")
        except Exception:
            pass

DEFAULT_API_URL = os.environ.get("GASOIL_API_URL", "http://127.0.0.1:8000/api/v1")
SESSION_FILE = Path(os.environ.get("GASOIL_SESSION_FILE", str(Path.home() / ".gasoil_cli_session.json")))


def _save_session(data: Dict[str, Any]) -> None:
    SESSION_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _load_session() -> Optional[Dict[str, Any]]:
    if not SESSION_FILE.exists():
        return None
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _clear_session() -> None:
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()


def _extract_error_message(raw_body: str) -> str:
    try:
        err_json = json.loads(raw_body)
        if isinstance(err_json, dict):
            if err_json.get("message"):
                return str(err_json["message"])
            det = err_json.get("detail")
            if isinstance(det, dict) and det.get("message"):
                return str(det["message"])
            if isinstance(det, str):
                return det
    except Exception:
        pass
    return raw_body


def _make_request(
    endpoint: str,
    method: str = "GET",
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    url = f"{DEFAULT_API_URL.rstrip('/')}{endpoint}"
    req_headers = {
        "Accept": "application/json",
        "X-Trace-ID": str(uuid.uuid4()),
    }
    if headers:
        req_headers.update(headers)

    session = _load_session()
    if session and session.get("token") and "Cookie" not in req_headers:
        req_headers["Authorization"] = f"Bearer {session['token']}"
        req_headers["Cookie"] = f"gasoil_access_token={session['token']}"

    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(req, timeout=15) as resp:
            content_type = resp.headers.get("Content-Type", "")
            raw = resp.read()
            if "application/json" in content_type and raw:
                return json.loads(raw.decode("utf-8"))
            return {"status": resp.status}
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        print(f"\n[ERROR HTTP {exc.code}] {_extract_error_message(error_body)}", file=sys.stderr)
        sys.exit(1)
    except URLError as exc:
        print(f"\n[ERROR DE CONEXIÓN] No se pudo conectar al API ({url}): {exc.reason}", file=sys.stderr)
        sys.exit(1)


def cmd_login(args: argparse.Namespace) -> None:
    print("=== INICIO DE SESIÓN TELEMETRÍA GASOIL ===")
    username = args.username or input("Usuario: ").strip()
    password = args.password or getpass.getpass("Contraseña: ")

    payload = json.dumps({"username": username, "password": password}).encode("utf-8")
    url = f"{DEFAULT_API_URL.rstrip('/')}/auth/login"
    req = Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )

    try:
        with urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            token = ""
            for raw_cookie in resp.headers.get_all("Set-Cookie") or []:
                for part in raw_cookie.split(";"):
                    piece = part.strip()
                    if piece.startswith("gasoil_access_token="):
                        token = piece.split("=", 1)[1].strip()
                        break
                if token:
                    break

            _save_session(
                {
                    "username": body["username"],
                    "full_name": body["full_name"],
                    "role": body["role"],
                    "token": token,
                    "login_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            print("\nAutenticación exitosa.")
            print(f"Bienvenido: {body['full_name']}")
            print(f"Rol asignado: {body['role']}")
            print(f"Sesión guardada en: {SESSION_FILE}")
    except HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="replace")
        print(f"\nError de autenticación ({exc.code}): {_extract_error_message(err_text)}", file=sys.stderr)
        sys.exit(1)
    except URLError as exc:
        print(f"\nError de conexión con el backend: {exc.reason}", file=sys.stderr)
        sys.exit(1)


def cmd_whoami(_args: argparse.Namespace) -> None:
    session = _load_session()
    if not session:
        print("No hay una sesión activa en el CLI. Inicie sesión con: python cli.py login")
        return

    profile = _make_request("/auth/me", method="GET")
    print("=== SESIÓN ACTIVA VERIFICADA ===")
    print(f"Usuario:     {profile.get('username')}")
    print(f"Nombre:      {profile.get('full_name')}")
    print(f"Rol:         {profile.get('role')}")
    print(f"Expira UTC:  {profile.get('session_expires_at')}")


def cmd_balance(_args: argparse.Namespace) -> None:
    balance = _make_request("/analytics/balance")
    print("\n========================================================")
    print("        BALANCE VOLUMÉTRICO EN TIEMPO REAL             ")
    print("========================================================")
    print(f"Total Cargado:        {float(balance.get('total_loaded_liters', 0)):>12,.2f} L")
    print(f"Total Descargado:     {float(balance.get('total_discharged_liters', 0)):>12,.2f} L")
    print(f"Balance Teórico:      {float(balance.get('theoretical_balance_liters', 0)):>12,.2f} L")
    print(f"Último Nivel Tanque:  {float(balance.get('last_reported_tank_level_liters', 0)):>12,.2f} L")
    discrepancy = float(balance.get("discrepancy_liters", 0))
    disc_symbol = "OK" if abs(discrepancy) < 50 else "DESVIACIÓN"
    print(f"Discrepancia:         {discrepancy:>12,.2f} L [{disc_symbol}]")
    print(f"Transacciones:        {balance.get('total_transactions_count', 0):>12} registradas")
    print("========================================================\n")


def cmd_list(args: argparse.Namespace) -> None:
    res = _make_request(f"/transactions?limit={args.limit}")
    items = res.get("items", [])
    if not items:
        print("No se encontraron transacciones registradas.")
        return

    print(
        f"\n{'FECHA':<20} | {'TIPO':<9} | {'RESPONSABLE':<22} | {'PLACA':<10} | {'VOLUMEN':>10} | {'NIVEL TANQUE':>12}"
    )
    print("-" * 95)
    for tx in items:
        ts = str(tx.get("timestamp", ""))[:19].replace("T", " ")
        ttype = tx.get("transaction_type", "")
        op = str(tx.get("operator_name", ""))[:20]
        plate = tx.get("vehicle_plate") or "---"
        vol = f"{float(tx.get('volume_liters', 0)):,.2f} L"
        tank = f"{float(tx.get('tank_final_level', 0)):,.2f} L"
        print(f"{ts:<20} | {ttype:<9} | {op:<22} | {plate:<10} | {vol:>10} | {tank:>12}")
    print("-" * 95)
    print(f"Mostrando {len(items)} transacciones. (has_more={res.get('has_more', False)})\n")


def cmd_register(args: argparse.Namespace) -> None:
    session = _load_session()
    if not session:
        print("[ERROR] Debe iniciar sesión en el CLI antes de registrar maniobras: python cli.py login")
        sys.exit(1)

    op_type = session.get("role", "OPERADOR_INTERNO")
    op_name = session.get("full_name") or session.get("username", "Operador")

    if args.type == "DESCARGA" and not args.purpose:
        print("[ERROR] El campo --purpose (motivo de uso) es OBLIGATORIO para maniobras de DESCARGA.")
        sys.exit(1)

    if op_type == "CHOFER" and not args.plate:
        print("[ERROR] El campo --plate (placa del camión) es OBLIGATORIO para el rol CHOFER.")
        sys.exit(1)

    photo_path = args.photo
    if photo_path and os.path.exists(photo_path):
        photo_bytes = Path(photo_path).read_bytes()
        filename = os.path.basename(photo_path)
        guessed_mime, _ = mimetypes.guess_type(filename)
        photo_mime = guessed_mime or "image/png"
    else:
        photo_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAI0lEQVR4nGP8Oo+bgRTARJJqhlENxAEmItXBwagGYgDJoQQAJekBvnP81TgAAAAASUVORK5CYII="
        )
        filename = "cli_evidence.png"
        photo_mime = "image/png"

    idempotency_key = str(uuid.uuid4())
    tank_level_val = float(args.tank_level) if args.tank_level is not None else None
    structured_payload = {
        "transaction_type": args.type,
        "operator_type": op_type if op_type in ("OPERADOR_INTERNO", "CHOFER", "ADMINISTRADOR") else "OPERADOR_INTERNO",
        "operator_name": op_name,
        "vehicle_plate": args.plate,
        "volume_liters": float(args.volume),
        "purpose": args.purpose,
        "tank_final_level": tank_level_val,
        "client_timestamp": datetime.now(timezone.utc).isoformat(),
    }

    boundary = f"----GasoilCliBoundary{uuid.uuid4().hex}"
    body = bytearray()

    body.extend(f"--{boundary}\r\n".encode("ascii"))
    body.extend(b'Content-Disposition: form-data; name="payload"\r\n\r\n')
    body.extend(json.dumps(structured_payload).encode("utf-8"))
    body.extend(b"\r\n")

    body.extend(f"--{boundary}\r\n".encode("ascii"))
    body.extend(
        f'Content-Disposition: form-data; name="evidence_photo"; filename="{filename}"\r\n'.encode("utf-8")
    )
    body.extend(f"Content-Type: {photo_mime}\r\n\r\n".encode("ascii"))
    body.extend(photo_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("ascii"))

    print(f"Registrando {args.type} de {args.volume} L...")
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "X-Idempotency-Key": idempotency_key,
    }

    res = _make_request("/transactions", method="POST", data=bytes(body), headers=headers)
    print("\nTransacción registrada exitosamente:")
    print(f"  ID Transacción:     {res.get('id')}")
    print(f"  Tipo:               {res.get('transaction_type')}")
    print(f"  Volumen:            {res.get('volume_liters')} L")
    print(f"  Nivel Final Tanque: {res.get('tank_final_level')} L")
    print(f"  Evidencia URL:      {res.get('evidence_photo_url')}")
    print(f"  Integridad SHA-256: {res.get('evidence_sha256')}")


def cmd_logout(_args: argparse.Namespace) -> None:
    try:
        _make_request("/auth/logout", method="POST")
    except Exception:
        pass
    _clear_session()
    print("Sesión del CLI cerrada y eliminada.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="CLI de Telemetría e Inventario de Combustible (Gasoil)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_login = subparsers.add_parser("login", help="Iniciar sesión en el CLI")
    p_login.add_argument("-u", "--username", help="Nombre de usuario")
    p_login.add_argument("-p", "--password", help="Contraseña")
    p_login.set_defaults(func=cmd_login)

    p_who = subparsers.add_parser("whoami", help="Ver operador actualmente autenticado")
    p_who.set_defaults(func=cmd_whoami)

    p_bal = subparsers.add_parser("balance", help="Ver balance volumétrico del tanque")
    p_bal.set_defaults(func=cmd_balance)

    p_list = subparsers.add_parser("list", help="Listar últimas transacciones")
    p_list.add_argument("-n", "--limit", type=int, default=10, help="Límite de transacciones (defecto: 10)")
    p_list.set_defaults(func=cmd_list)

    p_reg = subparsers.add_parser("register", help="Registrar movimiento de combustible")
    p_reg.add_argument("--type", choices=["CARGA", "DESCARGA"], required=True, help="Tipo de maniobra")
    p_reg.add_argument("--volume", type=float, required=True, help="Volumen en litros (> 0)")
    p_reg.add_argument("--tank-level", type=float, required=False, default=None, help="Nivel manual de tanque")
    p_reg.add_argument("--plate", help="Placa del vehículo (Obligatorio si es chofer)")
    p_reg.add_argument("--purpose", help="Motivo de uso (Obligatorio si es DESCARGA)")
    p_reg.add_argument("--photo", help="Ruta local de la fotografía de evidencia")
    p_reg.set_defaults(func=cmd_register)

    p_logout = subparsers.add_parser("logout", help="Cerrar sesión activa")
    p_logout.set_defaults(func=cmd_logout)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

