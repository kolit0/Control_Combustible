"use client";

/**
 * Barra Corporativa de Estado de Conexión y Sincronización.
 */

import React from "react";
import {
  CloudOff,
  RefreshCw,
  Trash2,
  Wifi,
  AlertOctagon,
} from "lucide-react";
import type { OfflineSyncQueueRecord } from "@/types/fuel";

interface SyncQueueStatusProps {
  isOnline: boolean;
  isSyncing: boolean;
  swRegistered: boolean;
  queueItems: OfflineSyncQueueRecord[];
  lastSyncMessage: string | null;
  onTriggerManualSync: () => Promise<void>;
  onRemoveQueueItem: (idempotencyKey: string) => Promise<void>;
}

export function SyncQueueStatus({
  isOnline,
  isSyncing,
  queueItems,
  lastSyncMessage,
  onTriggerManualSync,
  onRemoveQueueItem,
}: SyncQueueStatusProps) {
  if (isOnline && queueItems.length === 0 && !lastSyncMessage) {
    return null;
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          {isOnline ? (
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 border border-emerald-200">
              <Wifi className="h-4 w-4" />
            </span>
          ) : (
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-50 text-amber-600 border border-amber-200">
              <CloudOff className="h-4 w-4" />
            </span>
          )}
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-bold text-slate-800">
                {isOnline
                  ? "Conectado al Servidor Central"
                  : "Modo Sin Conexión Activo"}
              </span>
              {queueItems.length > 0 && (
                <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
                  Pendientes por enviar: {queueItems.length}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500">
              {lastSyncMessage ??
                "Los registros guardados sin conexión se enviarán automáticamente al restablecer la red."}
            </p>
          </div>
        </div>

        {queueItems.length > 0 && (
          <button
            type="button"
            onClick={() => void onTriggerManualSync()}
            disabled={!isOnline || isSyncing}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#E31B23] px-4 py-2 text-xs font-semibold text-white hover:bg-[#c8102e] disabled:opacity-40 transition"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isSyncing ? "animate-spin" : ""}`} />
            {isSyncing ? "Sincronizando..." : "Enviar Pendientes Ahora"}
          </button>
        )}
      </div>

      {queueItems.length > 0 && (
        <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
            {queueItems.map((item) => (
              <div
                key={item.idempotency_key}
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs"
              >
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                        item.transaction_type === "CARGA"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-red-100 text-red-800"
                      }`}
                    >
                      {item.transaction_type}
                    </span>
                    <span className="font-semibold text-slate-800">
                      {item.volume_liters.toFixed(2)} L — {item.operator_name}
                    </span>
                  </div>
                  {item.last_error && (
                    <p className="flex items-center gap-1 text-[11px] text-red-600">
                      <AlertOctagon className="h-3 w-3 shrink-0" />
                      Reintento #{item.retry_count}: {item.last_error}
                    </p>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => void onRemoveQueueItem(item.idempotency_key)}
                  title="Descartar registro pendiente"
                  className="rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
