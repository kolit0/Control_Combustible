/**
 * Motor de Sincronización Offline-First con Exponential Backoff + Background Sync (Fase 3).
 *
 * Flujo de Resiliencia:
 * 1. Si `navigator.onLine === false` o ocurre un fallo de conectividad al enviar,
 *    la transacción (junto con su Blob WebP <500KB y su `idempotency_key` UUIDv7)
 *    se persiste en IndexedDB en la tabla `sync_queue`.
 * 2. Se registra el evento `fuel-sync-queue` en la API Background Sync del Service Worker.
 * 3. Cuando retorna la conexión (evento `online` o trigger del Service Worker),
 *    `drainOfflineSyncQueue()` procesa secuencialmente los registros pendientes.
 * 4. Si ocurre un error transitorio (5xx, 429 o corte de red), incrementa `retry_count`
 *    y calcula `next_retry_timestamp_ms` aplicando Exponential Backoff con Jitter:
 *    `delay = min(300_000, 2000 * 2^retry_count + random(0..750))`
 */

import {
  ApiClientError,
  submitFuelTransactionMultipart,
} from "@/lib/api-client";
import { offlineDb } from "@/lib/db";
import type { FuelTransactionDTO, OfflineSyncQueueRecord } from "@/types/fuel";

const BASE_BACKOFF_MS = 2000;
const MAX_BACKOFF_MS = 300_000; // 5 minutos máximo entre reintentos
const BACKGROUND_SYNC_TAG = "fuel-sync-queue";

let isDraining = false;

/**
 * Calcula el tiempo de espera en milisegundos aplicando Exponential Backoff + Full Jitter.
 */
export function computeExponentialBackoffMs(retryCount: number): number {
  const exponential = BASE_BACKOFF_MS * Math.pow(2, Math.min(retryCount, 8));
  const jitter = Math.floor(Math.random() * 750);
  return Math.min(MAX_BACKOFF_MS, exponential + jitter);
}

/**
 * Registra una tarea en la API Background Sync del Service Worker si el navegador lo soporta.
 */
export async function registerBackgroundSyncTag(): Promise<void> {
  if (typeof window === "undefined" || !("serviceWorker" in navigator)) {
    return;
  }
  try {
    const registration = await navigator.serviceWorker.ready;
    if ("sync" in registration) {
      await (
        registration as ServiceWorkerRegistration & {
          sync: { register: (tag: string) => Promise<void> };
        }
      ).sync.register(BACKGROUND_SYNC_TAG);
    }
  } catch {
    // Algunos navegadores restringen Background Sync; el listener `online` e intervalo actúan como respaldo.
  }
}

/**
 * Encola una transacción en la tabla `sync_queue` de IndexedDB y programa Background Sync.
 */
export async function enqueueOfflineTransaction(
  record: Omit<
    OfflineSyncQueueRecord,
    "status" | "retry_count" | "next_retry_timestamp_ms" | "last_error"
  >
): Promise<OfflineSyncQueueRecord> {
  const queueEntry: OfflineSyncQueueRecord = {
    ...record,
    status: "PENDING",
    retry_count: 0,
    next_retry_timestamp_ms: Date.now(),
    last_error: null,
  };

  await offlineDb.sync_queue.put(queueEntry);
  await registerBackgroundSyncTag();
  return queueEntry;
}

export interface DrainQueueResult {
  syncedCount: number;
  failedCount: number;
  syncedTransactions: FuelTransactionDTO[];
}

/**
 * Drena la cola `sync_queue` de IndexedDB hacia `POST /api/v1/transactions` con Exponential Backoff.
 */
export async function drainOfflineSyncQueue(
  forceIgnoreBackoffTimer = false
): Promise<DrainQueueResult> {
  if (
    isDraining ||
    (typeof navigator !== "undefined" && !navigator.onLine)
  ) {
    return { syncedCount: 0, failedCount: 0, syncedTransactions: [] };
  }

  isDraining = true;
  let syncedCount = 0;
  let failedCount = 0;
  const syncedTransactions: FuelTransactionDTO[] = [];

  try {
    const allQueued = await offlineDb.sync_queue
      .orderBy("created_at_iso")
      .toArray();

    const nowMs = Date.now();

    for (const item of allQueued) {
      if (typeof navigator !== "undefined" && !navigator.onLine) {
        break;
      }

      if (!forceIgnoreBackoffTimer && item.next_retry_timestamp_ms > nowMs) {
        continue;
      }

      await offlineDb.sync_queue.update(item.idempotency_key, {
        status: "SYNCING",
      });

      try {
        const createdTx = await submitFuelTransactionMultipart({
          idempotency_key: item.idempotency_key,
          trace_id: item.trace_id,
          transaction_type: item.transaction_type,
          operator_type: item.operator_type,
          operator_name: item.operator_name,
          vehicle_plate: item.vehicle_plate,
          volume_liters: item.volume_liters,
          purpose: item.purpose,
          tank_final_level: item.tank_final_level,
          client_timestamp: item.created_at_iso,
          evidence_webp_blob: item.evidence_webp_blob,
        });

        // Eliminar de `sync_queue` y guardar en `cached_transactions`
        await offlineDb.sync_queue.delete(item.idempotency_key);
        await offlineDb.cached_transactions.put(createdTx);

        syncedCount += 1;
        syncedTransactions.push(createdTx);
      } catch (err) {
        failedCount += 1;
        const nextRetryCount = item.retry_count + 1;
        const backoffMs = computeExponentialBackoffMs(nextRetryCount);
        const errorMsg =
          err instanceof ApiClientError
            ? `[${err.code}] ${err.message}`
            : err instanceof Error
              ? err.message
              : "Error de red al sincronizar con el backend.";

        await offlineDb.sync_queue.update(item.idempotency_key, {
          status: "FAILED",
          retry_count: nextRetryCount,
          next_retry_timestamp_ms: Date.now() + backoffMs,
          last_error: errorMsg,
        });
      }
    }
  } finally {
    isDraining = false;
  }

  return { syncedCount, failedCount, syncedTransactions };
}
