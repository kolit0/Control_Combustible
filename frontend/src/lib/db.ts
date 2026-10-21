/**
 * Base de Datos Local Temporal en IndexedDB gestionada vía Dexie.js (Fase 3).
 *
 * Almacena la tabla `sync_queue` con los payloads estructurados y Blobs WebP (<500KB)
 * cuando `navigator.onLine === false` o ocurre caída de red en el área de tanques.
 */

import Dexie, { type Table } from "dexie";
import type {
  FuelTransactionDTO,
  OfflineSyncQueueRecord,
  VolumetricBalanceDTO,
} from "@/types/fuel";

export interface CachedBalanceRecord {
  id: string;
  balance: VolumetricBalanceDTO;
  updated_at_iso: string;
}

export class GasoilOfflineDatabase extends Dexie {
  /** Cola de sincronización offline (`sync_queue`) exigida por la Fase 3. */
  public sync_queue!: Table<OfflineSyncQueueRecord, string>;

  /** Caché local de transacciones recientes para consulta sin red en patio. */
  public cached_transactions!: Table<FuelTransactionDTO, string>;

  /** Caché local del último balance volumétrico conocido. */
  public cached_balance!: Table<CachedBalanceRecord, string>;

  constructor() {
    super("GasoilTelemetryOfflineDB");

    this.version(1).stores({
      sync_queue:
        "idempotency_key, status, created_at_iso, next_retry_timestamp_ms, transaction_type",
      cached_transactions:
        "id, timestamp, transaction_type, operator_type, idempotency_key",
      cached_balance: "id, updated_at_iso",
    });
  }
}

export const offlineDb = new GasoilOfflineDatabase();
