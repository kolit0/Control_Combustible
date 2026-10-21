"""Implementación RFC 9562 (Sección 6.2) de UUIDv7 con Contador Monotónico Thread-Safe.

Garantiza localidad de índice B-Tree en PostgreSQL 15+ y ordenamiento estrictamente
creciente incluso en ráfagas de miles de inserciones dentro del mismo milisegundo.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_timestamp_ms: int = -1
_monotonic_rand_a: int = 0


def uuid7() -> uuid.UUID:
    """Genera un identificador único universal versión 7 (RFC 9562) estrictamente monotónico.

    Estructura de 128 bits:
    - 48 bits: unix_ts_ms (milisegundos desde Unix Epoch en UTC)
    - 4 bits: versión (0b0111 = 7)
    - 12 bits: rand_a (contador monotónico sub-milisegundo inicializado con entropía)
    - 2 bits: variante RFC 9562 (0b10)
    - 62 bits: rand_b (entropía criptográfica vía os.urandom)

    Returns:
        uuid.UUID: Objeto UUID versión 7 estrictamente ordenable cronológicamente.
    """
    global _last_timestamp_ms, _monotonic_rand_a

    rand_bytes: bytes = os.urandom(10)
    rand_int: int = int.from_bytes(rand_bytes, byteorder="big")
    rand_b: int = rand_int & ((1 << 62) - 1)

    with _lock:
        timestamp_ms: int = time.time_ns() // 1_000_000
        if timestamp_ms > _last_timestamp_ms:
            _last_timestamp_ms = timestamp_ms
            # Inicializamos los 11 bits inferiores de rand_a con entropía para dejar margen de incremento
            _monotonic_rand_a = ((rand_int >> 62) & 0x07FF)
        else:
            # Mismo milisegundo o retroceso de reloj NTP: incrementamos el contador monotónico
            _monotonic_rand_a += 1
            if _monotonic_rand_a > 0x0FFF:
                # Overflow de los 12 bits (4096 UUIDs en 1ms): avanzamos 1ms virtualmente
                _last_timestamp_ms += 1
                _monotonic_rand_a = ((rand_int >> 62) & 0x07FF)
            timestamp_ms = _last_timestamp_ms

        rand_a = _monotonic_rand_a

    uuid_int: int = (timestamp_ms & ((1 << 48) - 1)) << 80
    uuid_int |= 0x7 << 76
    uuid_int |= (rand_a & 0x0FFF) << 64
    uuid_int |= 0b10 << 62
    uuid_int |= rand_b

    return uuid.UUID(int=uuid_int)


def extract_timestamp_ms(value: uuid.UUID) -> int:
    """Extrae el timestamp Unix en milisegundos embebido en un UUIDv7.

    Args:
        value: Instancia UUIDv7.

    Returns:
        int: Milisegundos desde Unix Epoch UTC.
    """
    return (value.int >> 80) & ((1 << 48) - 1)
