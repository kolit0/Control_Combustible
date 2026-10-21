"use client";

/**
 * Consola Principal PWA de Telemetría Manual e Inventario Volumétrico de Gasoil.
 *
 * Integra:
 * - Autenticación Zero-Trust RS256 en Cookies HttpOnly + Silent Refresh (`AuthBanner`).
 * - Monitoreo en vivo de IndexedDB `sync_queue` + Service Worker Background Sync (`SyncQueueStatus`).
 * - Cálculo en tiempo real de Balance Volumétrico SQL `SUM(CASE...)` (`BalanceDashboard`).
 * - Formulario reactivo con Zod, renderizado condicional estricto y compresión Edge WebP <500KB (`TransactionForm`).
 * - Bitácora paginada por cursor con filtros compuestos (`TransactionHistory`).
 */

import React, { useCallback, useEffect, useState } from "react";
import { Gauge } from "lucide-react";
import { AuthBanner } from "@/components/AuthBanner";
import { BalanceDashboard } from "@/components/BalanceDashboard";
import { SyncQueueStatus } from "@/components/SyncQueueStatus";
import { TransactionForm } from "@/components/TransactionForm";
import { TransactionHistory } from "@/components/TransactionHistory";
import { useOfflineSync } from "@/hooks/useOfflineSync";
import {
  fetchCursorPaginatedTransactions,
  fetchRealtimeVolumetricBalance,
} from "@/lib/api-client";
import { offlineDb } from "@/lib/db";
import type {
  FuelTransactionDTO,
  OperatorType,
  TransactionType,
  VolumetricBalanceDTO,
} from "@/types/fuel";

export default function GasoilTelemetryPage() {
  const [balance, setBalance] = useState<VolumetricBalanceDTO | null>(null);
  const [balanceLoading, setBalanceLoading] = useState<boolean>(false);

  const [transactions, setTransactions] = useState<FuelTransactionDTO[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState<boolean>(false);
  const [txLoading, setTxLoading] = useState<boolean>(false);

  const [filterTransactionType, setFilterTransactionType] = useState<
    TransactionType | ""
  >("");
  const [filterOperatorType, setFilterOperatorType] = useState<
    OperatorType | ""
  >("");
  const [filterOperatorName, setFilterOperatorName] = useState<string>("");

  const [simulatedOffline, setSimulatedOffline] = useState<boolean>(false);

  const loadDataFromBackendOrCache = useCallback(async () => {
    setBalanceLoading(true);
    setTxLoading(true);

    try {
      const [remoteBalance, remotePage] = await Promise.all([
        fetchRealtimeVolumetricBalance(),
        fetchCursorPaginatedTransactions({
          limit: 10,
          transaction_type: filterTransactionType,
          operator_type: filterOperatorType,
          operator_name: filterOperatorName,
        }),
      ]);

      setBalance(remoteBalance);
      setTransactions(remotePage.items);
      setNextCursor(remotePage.next_cursor);
      setHasMore(remotePage.has_more);

      // Actualizar caché local en IndexedDB para lectura sin red
      await offlineDb.cached_balance.put({
        id: "singleton",
        balance: remoteBalance,
        updated_at_iso: new Date().toISOString(),
      });
      if (remotePage.items.length > 0) {
        await offlineDb.cached_transactions.bulkPut(remotePage.items);
      }
    } catch {
      // Fallback transparente a la caché local de IndexedDB cuando no hay red en el patio
      const cachedBal = await offlineDb.cached_balance.get("singleton");
      if (cachedBal) {
        setBalance(cachedBal.balance);
      }
      const cachedTxs = await offlineDb.cached_transactions
        .orderBy("timestamp")
        .reverse()
        .limit(20)
        .toArray();
      setTransactions(cachedTxs);
      setHasMore(false);
    } finally {
      setBalanceLoading(false);
      setTxLoading(false);
    }
  }, [filterOperatorName, filterOperatorType, filterTransactionType]);

  const {
    isOnline,
    isSyncing,
    swRegistered,
    queueItems,
    lastSyncMessage,
    triggerManualSync,
    removeQueueItem,
  } = useOfflineSync(() => {
    void loadDataFromBackendOrCache();
  });

  useEffect(() => {
    void loadDataFromBackendOrCache();
  }, [loadDataFromBackendOrCache]);

  const handleLoadMoreCursor = async () => {
    if (!nextCursor || txLoading) return;
    setTxLoading(true);
    try {
      const nextPage = await fetchCursorPaginatedTransactions({
        cursor: nextCursor,
        limit: 10,
        transaction_type: filterTransactionType,
        operator_type: filterOperatorType,
        operator_name: filterOperatorName,
      });
      setTransactions((prev) => [...prev, ...nextPage.items]);
      setNextCursor(nextPage.next_cursor);
      setHasMore(nextPage.has_more);
    } finally {
      setTxLoading(false);
    }
  };

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6 lg:px-8">
      {/* Encabezado Principal */}
      <header className="flex flex-col gap-3 border-b border-slate-800 pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-500 text-slate-950 shadow-lg shadow-amber-500/20">
            <Gauge className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-extrabold tracking-tight text-slate-100 sm:text-2xl">
              Sistema de Telemetría e Inventario de Gasoil
            </h1>
            <p className="text-xs text-slate-400">
              Arquitectura DDD 3NF • UUIDv7 • PWA Offline-First (Dexie.js) • S3 WebP SHA-256 • Zero-Trust RS256
            </p>
          </div>
        </div>
      </header>

      {/* 1. Autenticación Zero-Trust RS256 en Cookies HttpOnly */}
      <AuthBanner />

      {/* 2. Estado de Sincronización Offline (IndexedDB sync_queue + Service Worker) */}
      <SyncQueueStatus
        isOnline={isOnline}
        isSyncing={isSyncing}
        swRegistered={swRegistered}
        queueItems={queueItems}
        lastSyncMessage={lastSyncMessage}
        simulatedOffline={simulatedOffline}
        onToggleSimulatedOffline={() => setSimulatedOffline((prev) => !prev)}
        onTriggerManualSync={triggerManualSync}
        onRemoveQueueItem={removeQueueItem}
      />

      {/* 3. Balance Volumétrico en Tiempo Real (SQL SUM(CASE...)) */}
      <BalanceDashboard
        balance={balance}
        loading={balanceLoading}
        onRefresh={() => void loadDataFromBackendOrCache()}
      />

      {/* 4. Grid Principal: Formulario Reactivo + Bitácora con Cursor Pagination */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <TransactionForm
            isOnline={isOnline}
            simulatedOffline={simulatedOffline}
            onTransactionSaved={() => void loadDataFromBackendOrCache()}
          />
        </div>

        <div className="lg:col-span-7">
          <TransactionHistory
            transactions={transactions}
            loading={txLoading}
            hasMore={hasMore}
            filterTransactionType={filterTransactionType}
            filterOperatorType={filterOperatorType}
            filterOperatorName={filterOperatorName}
            onFilterTransactionTypeChange={setFilterTransactionType}
            onFilterOperatorTypeChange={setFilterOperatorType}
            onFilterOperatorNameChange={setFilterOperatorName}
            onLoadMore={() => void handleLoadMoreCursor()}
          />
        </div>
      </div>
    </main>
  );
}

