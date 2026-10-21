"use client";

/**
 * Monitor en Vivo de la Cola de Sincronización Offline (`sync_queue` en IndexedDB / Dexie.js).
 *
 * Muestra la conectividad en el patio de tanques, el estado del Service Worker PWA,
 * la lista de transacciones encoladas con su Blob WebP (<500KB) y el estado de reintentos
 * bajo Exponential Backoff.
 */

import React from "react";
import {
  CloudOff,
  Database,
  RefreshCw,
  Trash2,
  Wifi,
  CheckCircle2,
  AlertOctagon,
} from "lucide-react";
import type { OfflineSyncQueueRecord } from "@/types/fuel";

interface SyncQueueStatusProps {
  isOnline: boolean;
  isSyncing: boolean;
  swRegistered: boolean;
  queueItems: OfflineSyncQueueRecord[];
  lastSyncMessage: string | null;
  simulatedOffline: boolean;
  onToggleSimulatedOffline: () => void;
  onTriggerManualSync: () => Promise<void>;
  onRemoveQueueItem: (idempotencyKey: string) => Promise<void>;
}

export function SyncQueueStatus({
  isOnline,
  isSyncing,
  swRegistered,
  queueItems,
  lastSyncMessage,
  simulatedOffline,
  onToggleSimulatedOffline,
  onTriggerManualSync,
  onRemoveQueueItem,
}: SyncQueueStatusProps) {
  const effectiveOnline = isOnline && !simulatedOffline;

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 shadow-lg">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          {effectiveOnline ? (
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
              <Wifi className="h-4 w-4" />
            </span>
          ) : (
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-500/20 text-amber-400 border border-amber-500/40">
              <CloudOff className="h-4 w-4" />
            </span>
          )}
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-slate-100">
                {effectiveOnline
                  ? "Conectado a Telemetría Central"
                  : "Modo Offline en Patio Activo (IndexedDB sync_queue)"}
              </span>
              <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-mono text-slate-300 border border-slate-700">
                SW: {swRegistered ? "Activo" : "Pendiente"}
              </span>
              <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-mono text-amber-300 border border-amber-500/30">
                En cola: {queueItems.length}
              </span>
            </div>
            <p className="text-xs text-slate-400">
              {lastSyncMessage ??
                "Background Sync + Exponential Backoff protegen cada registro ante caídas de señal."}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onToggleSimulatedOffline}
            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              simulatedOffline
                ? "border-amber-500/50 bg-amber-500/20 text-amber-200"
                : "border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
            }`}
          >
            {simulatedOffline
              ? "Desactivar Simulación Offline"
              : "Simular Corte de Red en Patio"}
          </button>

          <button
            type="button"
            onClick={() => void onTriggerManualSync()}
            disabled={!effectiveOnline || isSyncing || queueItems.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isSyncing ? "animate-spin" : ""}`} />
            {isSyncing ? "Sincronizando..." : "Drenar Cola Ahora"}
          </button>
        </div>
      </div>

      {queueItems.length > 0 && (
        <div className="mt-4 space-y-2 border-t border-slate-800 pt-3">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-300">
            <Database className="h-3.5 w-3.5" />
            <span>Registros almacenados en IndexedDB (`sync_queue`):</span>
          </div>
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
            {queueItems.map((item) => (
              <div
                key={item.idempotency_key}
                className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs"
              >
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                        item.transaction_type === "CARGA"
                          ? "bg-emerald-500/20 text-emerald-300"
                          : "bg-rose-500/20 text-rose-300"
                      }`}
                    >
                      {item.transaction_type}
                    </span>
                    <span className="font-semibold text-slate-200">
                      {item.volume_liters.toFixed(2)} L — {item.operator_name}
                    </span>
                  </div>
                  <p className="font-mono text-[11px] text-slate-400">
                    Idempotency: {item.idempotency_key.slice(0, 18)}... • WebP:{" "}
                    {(item.evidence_size_bytes / 1024).toFixed(1)} KB
                  </p>
                  {item.last_error && (
                    <p className="flex items-center gap-1 text-[11px] text-rose-400">
                      <AlertOctagon className="h-3 w-3 shrink-0" />
                      Reintento #{item.retry_count}: {item.last_error}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-amber-300">
                    {item.status}
                  </span>
                  <button
                    type="button"
                    onClick={() => void onRemoveQueueItem(item.idempotency_key)}
                    title="Eliminar de la cola local"
                    className="rounded p-1 text-slate-400 hover:bg-rose-500/20 hover:text-rose-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {queueItems.length === 0 && (
        <div className="mt-2 flex items-center gap-1.5 text-[11px] text-emerald-400/90">
          <CheckCircle2 className="h-3.5 w-3.5" />
          <span>Cola IndexedDB (`sync_queue`) limpia y sincronizada al 100%.</span>
        </div>
      )}
    </section>
  );
}

