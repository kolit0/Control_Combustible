"""Generador UUIDv7 Monotonico (RFC 9562) compatible con procesos fork (Passenger/LiteSpeed)."""

import os
import secrets
import threading
import time
import uuid

_LOCK = threading.Lock()
_LAST_MS = 0
_LAST_SEQ = 0
_LAST_PID = 0


def uuid7() -> uuid.UUID:
    """Genera un UUIDv7 estrictamente creciente incluso en rafagas y tras `os.fork()`."""
    global _LAST_MS, _LAST_SEQ, _LAST_PID

    with _LOCK:
        pid = os.getpid()
        now_ms = time.time_ns() // 1_000_000

        if pid != _LAST_PID:
            _LAST_PID = pid
            _LAST_MS = now_ms
            _LAST_SEQ = secrets.randbits(12)
        elif now_ms > _LAST_MS:
            _LAST_MS = now_ms
            _LAST_SEQ = secrets.randbits(12)
        else:
            _LAST_SEQ += 1
            if _LAST_SEQ >= 0x1000:
                _LAST_MS += 1
                _LAST_SEQ = 0

        ts_48 = _LAST_MS & 0xFFFFFFFFFFFF
        rand_a = _LAST_SEQ & 0x0FFF
        rand_b = secrets.randbits(62)

    uuid_int = (
        (ts_48 << 80)
        | (0x7 << 76)
        | (rand_a << 64)
        | (0x2 << 62)
        | rand_b
    )
    return uuid.UUID(int=uuid_int)


def uuid7_str() -> str:
    return str(uuid7())


def extract_timestamp_ms(val: uuid.UUID) -> int:
    return (val.int >> 80) & 0xFFFFFFFFFFFF

