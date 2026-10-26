/**
 * Definiciones de tipos estrictos de Dominio y DTOs para el Frontend Next.js PWA.
 */

export type TransactionType = "CARGA" | "DESCARGA";

export type OperatorType = "OPERADOR_INTERNO" | "CHOFER" | "ADMINISTRADOR";

export interface OperatorAccountListItemDTO {
  id: string;
  username: string;
  full_name: string;
  role: OperatorType;
  is_active: boolean;
  created_at: string;
}

export interface OperatorCreateRequestDTO {
  username: string;
  password: string;
  full_name: string;
  role: OperatorType;
}

export interface OperatorUpdateRequestDTO {
  full_name?: string;
  role?: OperatorType;
  password?: string;
}

export type SyncQueueItemStatus =
  | "PENDING"
  | "SYNCING"
  | "FAILED"
  | "DEAD_LETTER";

export interface FuelTransactionDTO {
  id: string;
  timestamp: string;
  transaction_type: TransactionType;
  operator_type: OperatorType;
  operator_name: string;
  vehicle_plate: string | null;
  volume_liters: number;
  purpose: string | null;
  tank_final_level: number;
  evidence_photo_url: string;
  evidence_sha256: string;
  idempotency_key: string;
  trace_id: string | null;
}

export interface CursorPaginatedTransactionsDTO {
  items: FuelTransactionDTO[];
  next_cursor: string | null;
  has_more: boolean;
  limit: number;
}

export interface VolumetricBalanceDTO {
  total_loaded_liters: number;
  total_discharged_liters: number;
  theoretical_balance_liters: number;
  last_reported_tank_level_liters: number;
  discrepancy_liters: number;
  total_transactions_count: number;
  load_transactions_count: number;
  discharge_transactions_count: number;
  last_transaction_at: string | null;
  calculated_at: string;
}

export interface OperatorProfileDTO {
  id: string;
  username: string;
  full_name: string;
  role: OperatorType;
  session_expires_at: string;
  trace_id: string;
}

export interface OfflineSyncQueueRecord {
  /** Clave primaria UUIDv7 en IndexedDB (`sync_queue`). */
  idempotency_key: string;
  trace_id: string;
  created_at_iso: string;
  transaction_type: TransactionType;
  operator_type: OperatorType;
  operator_name: string;
  vehicle_plate: string | null;
  volume_liters: number;
  purpose: string | null;
  tank_final_level: number | null;
  /** Archivo binario ya comprimido en Edge (< 500KB) en formato image/webp. */
  evidence_webp_blob: Blob;
  evidence_size_bytes: number;
  evidence_sha256_preview: string;
  status: SyncQueueItemStatus;
  retry_count: number;
  next_retry_timestamp_ms: number;
  last_error: string | null;
}
