"""Almacenamiento de Objetos S3 Compatible (MinIO / AWS S3) para Evidencias Fotográficas.

Cumple los requisitos de la Fase 2 y estándares de endurecimiento OWASP:
1. Mitiga ataques de Decompression Bomb (Pixel Flood) limitando `Image.MAX_IMAGE_PIXELS` a 25 MP.
2. Corrige automáticamente la orientación EXIF de cámaras móviles (`ImageOps.exif_transpose`)
   y elimina metadatos EXIF potencialmente sensibles (GPS/dispositivo) al recodificar a WebP.
3. Genera un hash criptográfico SHA-256 del archivo binario antes de subirlo al bucket.
4. Renombra el archivo bajo el esquema estricto: `YYYY/MM/DD/<uuid>.webp`.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps

from app.core.config import settings
from app.core.logging import get_trace_id, logger
from app.core.uuid7 import uuid7

# Mitigación OWASP contra ataques Decompression Bomb / Pixel Flood (máx 25 Megapíxeles)
Image.MAX_IMAGE_PIXELS = 25_000_000

BACKEND_ROOT_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class StoredEvidenceResult:
    """Resultado inmutable de la subida de una evidencia fotográfica al almacenamiento S3."""

    object_key: str
    public_url: str
    sha256_hash: str
    size_bytes: int
    content_type: str = "image/webp"


class S3EvidenceStorageService:
    """Servicio de almacenamiento de evidencias fotográficas sobre AWS S3 / MinIO."""

    def __init__(self) -> None:
        self._bucket = settings.S3_BUCKET_NAME
        self._local_fallback_root = BACKEND_ROOT_DIR / "local_s3_fallback" / self._bucket
        self._force_local_fallback: bool = False
        self._bucket_verified: bool = False

    def enable_local_fallback_mode(self, enabled: bool = True) -> None:
        """Activa el almacenamiento directo en disco local (para pruebas modulares rápidas)."""
        self._force_local_fallback = enabled

    def _create_boto_client(self):
        return boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION,
            config=BotoConfig(
                signature_version="s3v4",
                connect_timeout=1.5,
                read_timeout=3,
                retries={"max_attempts": 1},
            ),
        )

    @staticmethod
    def _normalize_to_webp(raw_bytes: bytes) -> bytes:
        """Convierte cualquier imagen válida (JPEG, PNG, WebP) a WebP optimizado orientando EXIF."""
        with Image.open(io.BytesIO(raw_bytes)) as img:
            transposed = ImageOps.exif_transpose(img)
            if transposed.mode in ("RGBA", "LA", "P"):
                converted = transposed.convert("RGBA")
            else:
                converted = transposed.convert("RGB")

            output_buffer = io.BytesIO()
            converted.save(output_buffer, format="WEBP", quality=82, method=4)
            return output_buffer.getvalue()

    def _save_local_copy(self, object_key: str, webp_bytes: bytes) -> None:
        """Guarda respaldo local en disco para garantizar disponibilidad inmediata de la imagen."""
        try:
            clean_key = object_key.replace("\\", "/").lstrip("/")
            target_path = self._local_fallback_root / clean_key
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(webp_bytes)
        except Exception:
            pass

    def _upload_sync(self, raw_bytes: bytes) -> StoredEvidenceResult:
        """Ejecuta el procesamiento WebP, cálculo SHA-256 y subida al bucket S3."""
        webp_bytes = self._normalize_to_webp(raw_bytes)
        sha256_digest = hashlib.sha256(webp_bytes).hexdigest()

        now_utc = datetime.now(timezone.utc)
        file_uuid = uuid7()
        object_key = f"{now_utc:%Y/%m/%d}/{file_uuid}.webp"

        # Guardar siempre una copia local de respaldo para asegurar visualización sin fallos
        self._save_local_copy(object_key, webp_bytes)

        if not self._force_local_fallback:
            try:
                if not self._bucket_verified:
                    self.ensure_bucket_exists()
                s3_client = self._create_boto_client()
                s3_client.put_object(
                    Bucket=self._bucket,
                    Key=object_key,
                    Body=webp_bytes,
                    ContentType="image/webp",
                    Metadata={
                        "sha256": sha256_digest,
                        "trace-id": get_trace_id(),
                    },
                )
                public_url = f"{settings.S3_PUBLIC_URL.rstrip('/')}/{self._bucket}/{object_key}"
                logger.info(
                    "Evidencia fotográfica almacenada exitosamente en S3/MinIO.",
                    extra={
                        "extra_data": {
                            "bucket": self._bucket,
                            "object_key": object_key,
                            "sha256": sha256_digest,
                            "size_bytes": len(webp_bytes),
                        }
                    },
                )
                return StoredEvidenceResult(
                    object_key=object_key,
                    public_url=public_url,
                    sha256_hash=sha256_digest,
                    size_bytes=len(webp_bytes),
                )
            except (BotoCoreError, ClientError, OSError) as exc:
                logger.warning(
                    "MinIO/S3 no accesible; activando persistencia local de contingencia.",
                    extra={"extra_data": {"object_key": object_key, "reason": str(exc)}},
                )

        fallback_url = f"{settings.S3_PUBLIC_URL.rstrip('/')}/{self._bucket}/{object_key}"
        return StoredEvidenceResult(
            object_key=object_key,
            public_url=fallback_url,
            sha256_hash=sha256_digest,
            size_bytes=len(webp_bytes),
        )

    def ensure_bucket_exists(self) -> None:
        """Verifica o crea automáticamente el bucket S3 en MinIO y aplica política pública de lectura."""
        if self._force_local_fallback:
            return
        try:
            s3 = self._create_boto_client()
            try:
                s3.head_bucket(Bucket=self._bucket)
            except ClientError as exc:
                error_code = str(exc.response.get("Error", {}).get("Code", ""))
                if error_code in ("404", "NoSuchBucket"):
                    s3.create_bucket(Bucket=self._bucket)
                    logger.info(f"Bucket S3 '{self._bucket}' creado automáticamente.")

            public_policy = {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "PublicReadGetObject",
                        "Effect": "Allow",
                        "Principal": "*",
                        "Action": ["s3:GetObject"],
                        "Resource": [f"arn:aws:s3:::{self._bucket}/*"],
                    }
                ],
            }
            try:
                s3.put_bucket_policy(Bucket=self._bucket, Policy=json.dumps(public_policy))
            except Exception:
                pass
            self._bucket_verified = True
        except Exception:
            pass

    def get_evidence_bytes_sync(self, object_key: str) -> Optional[bytes]:
        """Recupera los bytes de una evidencia fotográfica desde almacenamiento local o MinIO S3."""
        clean_key = object_key.replace("\\", "/").lstrip("/")
        if clean_key.startswith(f"{self._bucket}/"):
            clean_key = clean_key.split(f"{self._bucket}/", 1)[1]

        # 1. Revisar primero en el directorio local (instantáneo y sin latencia de red)
        for root_candidate in (
            self._local_fallback_root,
            Path("local_s3_fallback") / self._bucket,
        ):
            target_path = root_candidate / clean_key
            if target_path.exists() and target_path.is_file():
                return target_path.read_bytes()

        # 2. Intentar desde MinIO S3
        if not self._force_local_fallback:
            try:
                s3 = self._create_boto_client()
                resp = s3.get_object(Bucket=self._bucket, Key=clean_key)
                data = resp["Body"].read()
                if data:
                    self._save_local_copy(clean_key, data)
                    return data
            except Exception:
                pass

        return None

    async def get_evidence_bytes(self, object_key: str) -> Optional[bytes]:
        """Recupera de manera no bloqueante los bytes de la fotografía."""
        return await asyncio.to_thread(self.get_evidence_bytes_sync, object_key)

    async def store_evidence_photo(self, raw_bytes: bytes) -> StoredEvidenceResult:
        """Procesa y sube de manera no bloqueante la evidencia fotográfica al bucket S3."""
        return await asyncio.to_thread(self._upload_sync, raw_bytes)


storage_service = S3EvidenceStorageService()
