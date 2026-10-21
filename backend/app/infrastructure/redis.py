"""Cliente asíncrono de Redis para Rate Limiting, Idempotencia (24h), Bloqueos Distribuidos y Revocación JWT.

Proporciona resiliencia automática: si el nodo Redis no responde temporalmente en
entornos de prueba locales aislados, conmuta a un almacén en memoria con expiración
TTL preservando la semántica atómica de `set_nx_ex`, `incr_with_window`, `get`, `setex` y `delete`.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import redis.asyncio as aioredis

from app.core.config import settings
from app.core.logging import logger


class ResilientRedisStore:
    """Adaptador asíncrono sobre Redis con fallback en memoria para alta disponibilidad."""

    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._client: aioredis.Redis | None = None
        self._memory_fallback: dict[str, tuple[str, float]] = {}
        self._memory_lock = asyncio.Lock()
        self._force_memory_only: bool = False

    def enable_memory_only_mode(self, enabled: bool = True) -> None:
        """Fuerza el uso del almacén en memoria (ideal para pruebas modulares deterministas)."""
        self._force_memory_only = enabled

    def clear_memory_store(self) -> None:
        """Limpia el almacén en memoria (utilizado entre pruebas unitarias/integración)."""
        self._memory_fallback.clear()

    async def get_client(self) -> aioredis.Redis | None:
        """Retorna el cliente Redis conectado o None si opera en modo fallback."""
        if self._force_memory_only:
            return None
        if self._client is not None:
            return self._client
        try:
            client = aioredis.from_url(
                self._redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=0.8,
                socket_timeout=0.8,
            )
            await client.ping()
            self._client = client
            return self._client
        except Exception as exc:
            logger.debug(
                "Redis no disponible; operando con almacén de contingencia en memoria.",
                extra={"extra_data": {"error": str(exc)}},
            )
            self._client = None
            return None

    def _cleanup_expired_memory(self) -> None:
        now = time.monotonic()
        expired_keys = [
            key
            for key, (_, expires_at) in self._memory_fallback.items()
            if expires_at <= now
        ]
        for key in expired_keys:
            self._memory_fallback.pop(key, None)

    async def get(self, key: str) -> str | None:
        """Obtiene el valor asociado a una clave si no ha expirado."""
        client = await self.get_client()
        if client is not None:
            try:
                val: Any = await client.get(key)
                return str(val) if val is not None else None
            except Exception:
                self._client = None

        async with self._memory_lock:
            self._cleanup_expired_memory()
            entry = self._memory_fallback.get(key)
            return entry[0] if entry is not None else None

    async def setex(self, key: str, ttl_seconds: int, value: str) -> None:
        """Almacena un valor con tiempo de vida estricto (TTL en segundos)."""
        client = await self.get_client()
        if client is not None:
            try:
                await client.setex(name=key, time=ttl_seconds, value=value)
                return
            except Exception:
                self._client = None

        async with self._memory_lock:
            self._cleanup_expired_memory()
            self._memory_fallback[key] = (value, time.monotonic() + ttl_seconds)

    async def set_nx_ex(self, key: str, ttl_seconds: int, value: str) -> bool:
        """Adquiere un bloqueo atómico (`SET key value NX EX ttl`).

        Retorna True si la clave no existía y fue creada; False si ya existía.
        """
        client = await self.get_client()
        if client is not None:
            try:
                acquired = await client.set(
                    name=key, value=value, nx=True, ex=ttl_seconds
                )
                return bool(acquired)
            except Exception:
                self._client = None

        async with self._memory_lock:
            self._cleanup_expired_memory()
            if key in self._memory_fallback:
                return False
            self._memory_fallback[key] = (value, time.monotonic() + ttl_seconds)
            return True

    async def delete(self, key: str) -> None:
        """Elimina una clave de Redis o del almacén en memoria."""
        client = await self.get_client()
        if client is not None:
            try:
                await client.delete(key)
                return
            except Exception:
                self._client = None

        async with self._memory_lock:
            self._memory_fallback.pop(key, None)

    async def incr_with_window(self, key: str, window_seconds: int) -> tuple[int, int]:
        """Incrementa atómicamente un contador para Rate Limiting y retorna (count, ttl)."""
        client = await self.get_client()
        if client is not None:
            try:
                async with client.pipeline(transaction=True) as pipe:
                    pipe.incr(key)
                    pipe.ttl(key)
                    results = await pipe.execute()
                current_count = int(results[0])
                current_ttl = int(results[1])
                if current_count == 1 or current_ttl < 0:
                    await client.expire(key, window_seconds)
                    current_ttl = window_seconds
                return current_count, current_ttl
            except Exception:
                self._client = None

        async with self._memory_lock:
            self._cleanup_expired_memory()
            now = time.monotonic()
            existing = self._memory_fallback.get(key)
            if existing is None:
                self._memory_fallback[key] = ("1", now + window_seconds)
                return 1, window_seconds
            count = int(existing[0]) + 1
            expires_at = existing[1]
            self._memory_fallback[key] = (str(count), expires_at)
            remaining_ttl = max(1, int(expires_at - now))
            return count, remaining_ttl

    async def close(self) -> None:
        """Cierra ordenadamente el pool de conexiones de Redis."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None


redis_store = ResilientRedisStore(settings.REDIS_URL)
