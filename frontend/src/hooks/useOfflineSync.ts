"use client";

/**
 * Hook Reactivo de Sincronización Offline-First y Registro de Service Worker (Fase 3).
 *
 * Monitorea `navigator.onLine`, eventos `online`/`offline`, mensajes de Background Sync
 * desde `sw.js` y el estado en vivo de la tabla `sync_queue` en IndexedDB (Dexie.js).
 */

import { useCallback, useEffect, useState } from "react";
import { useLiveQuery } from "dexie-react-hooks";
import { offlineDb } from "@/lib/db";
import { drainOfflineSyncQueue } from "@/lib/sync-engine";
import type { OfflineSyncQueueRecord } from "@/types/fuel";

export interface UseOfflineSyncReturn {
  isOnline: boolean;
  isSyncing: boolean;
  swRegistered: boolean;
  queueItems: OfflineSyncQueueRecord[];
  lastSyncMessage: string | null;
  triggerManualSync: () => Promise<void>;
  removeQueueItem: (idempotencyKey: string) => Promise<void>;
}

export function useOfflineSync(
  onSyncCompleted?: () => void
): UseOfflineSyncReturn {
  const [isOnline, setIsOnline] = useState<boolean>(true);
  const [isSyncing, setIsSyncing] = useState<boolean>(false);
  const [swRegistered, setSwRegistered] = useState<boolean>(false);
  const [lastSyncMessage, setLastSyncMessage] = useState<string | null>(null);

  const queueItems =
    useLiveQuery(
      () => offlineDb.sync_queue.orderBy("created_at_iso").reverse().toArray(),
      []
    ) ?? [];

  const runDrain = useCallback(
    async (forceIgnoreBackoff = false) => {
      if (typeof navigator !== "undefined" && !navigator.onLine) {
        return;
      }
      setIsSyncing(true);
      try {
        const result = await drainOfflineSyncQueue(forceIgnoreBackoff);
        if (result.syncedCount > 0) {
          setLastSyncMessage(
            `Se sincronizaron ${result.syncedCount} transacción(es) desde IndexedDB.`
          );
          onSyncCompleted?.();
        }
      } finally {
        setIsSyncing(false);
      }
    },
    [onSyncCompleted]
  );

  useEffect(() => {
    if (typeof window === "undefined") return;

    setIsOnline(navigator.onLine);

    // 1. Registrar el Service Worker PWA (`public/sw.js`)
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker
        .register("/sw.js", { scope: "/" })
        .then(() => {
          setSwRegistered(true);
        })
        .catch(() => {
          setSwRegistered(false);
        });

      const handleSwMessage = (event: MessageEvent) => {
        if (event.data?.type === "BACKGROUND_SYNC_TRIGGER") {
          void runDrain(false);
        }
      };

      navigator.serviceWorker.addEventListener("message", handleSwMessage);

      return () => {
        navigator.serviceWorker.removeEventListener("message", handleSwMessage);
      };
    }
  }, [runDrain]);

  useEffect(() => {
    if (typeof window === "undefined") return;

    const handleOnline = () => {
      setIsOnline(true);
      setLastSyncMessage(
        "Conexión restablecida en patio. Drenando cola IndexedDB..."
      );
      void runDrain(true);
    };

    const handleOffline = () => {
      setIsOnline(false);
      setLastSyncMessage(
        "Modo Offline activo: Las transacciones se guardarán en IndexedDB (sync_queue)."
      );
    };

    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);

    // Scheduler periódico para ejecutar reintentos cuando venza su ventana de Exponential Backoff
    const backoffInterval = window.setInterval(() => {
      if (navigator.onLine) {
        void runDrain(false);
      }
    }, 8000);

    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
      window.clearInterval(backoffInterval);
    };
  }, [runDrain]);

  const triggerManualSync = useCallback(async () => {
    await runDrain(true);
  }, [runDrain]);

  const removeQueueItem = useCallback(async (idempotencyKey: string) => {
    await offlineDb.sync_queue.delete(idempotencyKey);
  }, []);

  return {
    isOnline,
    isSyncing,
    swRegistered,
    queueItems,
    lastSyncMessage,
    triggerManualSync,
    removeQueueItem,
  };
}
