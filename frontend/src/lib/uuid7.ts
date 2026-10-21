/**
 * Generador RFC 9562 (Sección 6.2) de UUIDv7 con Contador Monotónico Sub-Milisegundo
 * en el cliente para Idempotency Keys (`X-Idempotency-Key`) y Correlation IDs (`X-Trace-ID`).
 */

let lastTimestampMs = -1n;
let monotonicRandA = 0;

export function generateUuidV7(): string {
  let nowMs = BigInt(Date.now());
  const randomBytes = new Uint8Array(10);
  if (typeof crypto !== "undefined" && crypto.getRandomValues) {
    crypto.getRandomValues(randomBytes);
  } else {
    for (let i = 0; i < 10; i++) {
      randomBytes[i] = Math.floor(Math.random() * 256);
    }
  }

  const seedRandA = (((randomBytes[0] ?? 0) << 8) | (randomBytes[1] ?? 0)) & 0x07ff;

  if (nowMs > lastTimestampMs) {
    lastTimestampMs = nowMs;
    monotonicRandA = seedRandA;
  } else {
    monotonicRandA += 1;
    if (monotonicRandA > 0x0fff) {
      lastTimestampMs += 1n;
      monotonicRandA = seedRandA;
    }
    nowMs = lastTimestampMs;
  }

  const bytes = new Uint8Array(16);
  // 48-bit Unix timestamp in ms
  bytes[0] = Number((nowMs >> 40n) & 0xffn);
  bytes[1] = Number((nowMs >> 32n) & 0xffn);
  bytes[2] = Number((nowMs >> 24n) & 0xffn);
  bytes[3] = Number((nowMs >> 16n) & 0xffn);
  bytes[4] = Number((nowMs >> 8n) & 0xffn);
  bytes[5] = Number(nowMs & 0xffn);

  // Version 7 (0b0111) + high 4 bits of monotonicRandA
  bytes[6] = 0x70 | ((monotonicRandA >> 8) & 0x0f);
  // Low 8 bits of monotonicRandA
  bytes[7] = monotonicRandA & 0xff;

  // Copy remaining 8 random bytes for rand_b
  bytes.set(randomBytes.subarray(2, 10), 8);
  // Set RFC 9562 variant (0b10xxxxxx)
  bytes[8] = ((bytes[8] ?? 0) & 0x3f) | 0x80;

  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20, 32)}`;
}
