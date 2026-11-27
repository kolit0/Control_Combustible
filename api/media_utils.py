"""Validacion y Almacenamiento Local de Evidencias Fotograficas para cPanel.

Implementa:
1. Inspeccion binaria de Magic Bytes (`image/jpeg`, `image/png`, `image/webp`).
2. Limite estricto de 5 MB por archivo para proteger memoria LVE en CloudLinux.
3. Si `Pillow` esta instalado, corrige rotacion EXIF (`ImageOps.exif_transpose`),
   mitiga Decompression Bombs (`MAX_IMAGE_PIXELS = 25_000_000`) y convierte a WebP.
   Si `Pillow` aun no se ha instalado en el entorno virtual, conserva la imagen
   validada por Magic Bytes sin interrumpir la operacion.
4. Almacena en `media/evidence/YYYY/MM/DD/<uuid7>.<ext>` con proteccion anti Path Traversal.
"""

import datetime
import hashlib
import io
import os
from typing import Optional, Tuple

from config import PROJECT_ROOT, get_env
from uuid7 import uuid7_str

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB


def get_evidence_root() -> str:
    custom = get_env("LOCAL_MEDIA_PATH", "")
    if custom:
        return custom if os.path.isabs(custom) else os.path.abspath(os.path.join(PROJECT_ROOT, custom))
    return os.path.join(PROJECT_ROOT, "media", "evidence")


def detect_magic_mime(data: bytes) -> Optional[Tuple[str, str]]:
    """Retorna `(mime_type, extension)` inspeccionando la cabecera binaria real."""
    if not data or len(data) < 12:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return ("image/jpeg", ".jpg")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image/png", ".png")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", ".webp")
    return None


def _normalize_image_bytes(raw_bytes: bytes, fallback_ext: str, fallback_mime: str) -> Tuple[bytes, str, str]:
    """Convierte a WebP orientando EXIF si Pillow esta disponible; de lo contrario conserva bytes."""
    try:
        from PIL import Image, ImageOps  # type: ignore

        Image.MAX_IMAGE_PIXELS = 25_000_000
        with Image.open(io.BytesIO(raw_bytes)) as img:
            transposed = ImageOps.exif_transpose(img)
            if transposed is None:
                transposed = img
            converted = (
                transposed.convert("RGBA")
                if transposed.mode in ("RGBA", "LA", "P")
                else transposed.convert("RGB")
            )
            out = io.BytesIO()
            converted.save(out, format="WEBP", quality=82, method=4)
            return out.getvalue(), ".webp", "image/webp"
    except ImportError:
        return raw_bytes, fallback_ext, fallback_mime


def store_validated_evidence(raw_bytes: bytes) -> dict:
    """Valida tamano y Magic Bytes, procesa a WebP y guarda en disco local."""
    if not raw_bytes:
        raise ValueError("EMPTY_IMAGE")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("PAYLOAD_TOO_LARGE")

    magic = detect_magic_mime(raw_bytes)
    if magic is None:
        raise ValueError("UNSUPPORTED_MEDIA_TYPE")

    detected_mime, detected_ext = magic
    try:
        final_bytes, final_ext, final_mime = _normalize_image_bytes(
            raw_bytes, detected_ext, detected_mime
        )
    except Exception as exc:
        raise ValueError("CORRUPT_IMAGE") from exc

    sha256_hex = hashlib.sha256(final_bytes).hexdigest()
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    rel_key = f"{now_utc:%Y/%m/%d}/{uuid7_str()}{final_ext}"

    root_dir = os.path.abspath(get_evidence_root())
    dest_path = os.path.abspath(os.path.join(root_dir, *rel_key.split("/")))
    if os.path.commonpath([root_dir, dest_path]) != root_dir:
        raise ValueError("INVALID_PATH")

    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with open(dest_path, "wb") as fh:
        fh.write(final_bytes)

    return {
        "object_key": rel_key,
        "public_url": f"/api/v1/evidence/{rel_key}",
        "sha256_hash": sha256_hex,
        "size_bytes": len(final_bytes),
        "content_type": final_mime,
    }


def read_evidence_file(raw_path: str) -> Optional[Tuple[bytes, str, str]]:
    """Lee una evidencia desde disco bloqueando cualquier intento de Path Traversal."""
    if not raw_path:
        return None
    cleaned = raw_path.replace("\\", "/").strip("/")
    for prefix in ("api/v1/evidence/", "api/evidence/", "v1/evidence/", "evidence/", "media/evidence/", "gasoil-evidence-bucket/"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]

    parts = [p for p in cleaned.split("/") if p]
    if not parts or any(p in (".", "..") or ":" in p for p in parts):
        return None

    root_dir = os.path.abspath(get_evidence_root())
    candidate = os.path.abspath(os.path.join(root_dir, *parts))
    if os.path.commonpath([root_dir, candidate]) != root_dir:
        return None
    if not os.path.isfile(candidate):
        return None

    try:
        with open(candidate, "rb") as fh:
            data = fh.read()
    except OSError:
        return None

    magic = detect_magic_mime(data)
    mime = magic[0] if magic else "image/webp"
    return data, mime, parts[-1]
