"use client";

/**
 * Plataforma Corporativa Vencatalyst — Control de Inventario y Despacho de Gasoil.
 *
 * 1. El inicio de sesión es obligatorio antes de acceder a cualquier función del sistema.
 * 2. Rol ADMINISTRADOR: Dirige al Panel de Administración (Gestión de Usuarios, Auditoría de Movimientos y Visor de Imágenes).
 * 3. Rol OPERADOR_INTERNO / CHOFER: Dirige al módulo de Operaciones de Tanques con cálculo automático de inventario.
 */

import React, { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { AdminDashboard } from "@/components/AdminDashboard";
import { BalanceDashboard } from "@/components/BalanceDashboard";
import { LoginScreen } from "@/components/LoginScreen";
import { SyncQueueStatus } from "@/components/SyncQueueStatus";
import { TransactionForm } from "@/components/TransactionForm";
import { TransactionHistory } from "@/components/TransactionHistory";
import { UserNavBar } from "@/components/UserNavBar";
import { useOfflineSync } from "@/hooks/useOfflineSync";
import {
  fetchAuthenticatedOperator,
  fetchCursorPaginatedTransactions,
  fetchRealtimeVolumetricBalance,
} from "@/lib/api-client";
import { offlineDb } from "@/lib/db";
import type {
  FuelTransactionDTO,
  OperatorProfileDTO,
  OperatorType,
  TransactionType,
  VolumetricBalanceDTO,
} from "@/types/fuel";

export default function GasoilTelemetryPage() {
  const [operator, setOperator] = useState<OperatorProfileDTO | null>(null);
  const [authChecking, setAuthChecking] = useState<boolean>(true);
  const [currentView, setCurrentView] = useState<"PATIO" | "ADMIN">("PATIO");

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

  // 1. Verificación inicial de sesión activa
  useEffect(() => {
    let isMounted = true;
    async function checkActiveSession() {
      try {
        const profile = await fetchAuthenticatedOperator();
        if (isMounted && profile) {
          setOperator(profile);
          setCurrentView(profile.role === "ADMINISTRADOR" ? "ADMIN" : "PATIO");
        }
      } catch {
        if (isMounted) {
          setOperator(null);
        }
      } finally {
        if (isMounted) {
          setAuthChecking(false);
        }
      }
    }
    void checkActiveSession();
    return () => {
      isMounted = false;
    };
  }, []);

  const loadDataFromBackendOrCache = useCallback(async () => {
    if (!operator || currentView !== "PATIO") return;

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

      await offlineDb.cached_balance.put({
        id: "singleton",
        balance: remoteBalance,
        updated_at_iso: new Date().toISOString(),
      });
      if (remotePage.items.length > 0) {
        await offlineDb.cached_transactions.bulkPut(remotePage.items);
      }
    } catch {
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
  }, [
    filterOperatorName,
    filterOperatorType,
    filterTransactionType,
    operator,
    currentView,
  ]);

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
    if (operator && currentView === "PATIO") {
      void loadDataFromBackendOrCache();
    }
  }, [operator, currentView, loadDataFromBackendOrCache]);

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

  const handleLoginSuccess = (profile: OperatorProfileDTO) => {
    setOperator(profile);
    setCurrentView(profile.role === "ADMINISTRADOR" ? "ADMIN" : "PATIO");
  };

  const handleLogout = () => {
    setOperator(null);
    setTransactions([]);
    setBalance(null);
    setCurrentView("PATIO");
  };

  if (authChecking) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center bg-[#f4f6f9]">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="h-9 w-9 animate-spin text-[#E31B23]" />
          <p className="text-sm font-semibold text-slate-600">
            Cargando plataforma Vencatalyst...
          </p>
        </div>
      </main>
    );
  }

  // El login va primero antes de poder acceder al sistema
  if (!operator) {
    return <LoginScreen onLoginSuccess={handleLoginSuccess} />;
  }

  return (
    <div className="min-h-screen bg-[#f4f6f9] pb-12">
      <main className="mx-auto max-w-7xl space-y-6 px-4 pt-6 sm:px-6 lg:px-8">
        <UserNavBar
          operator={operator}
          onLogout={handleLogout}
          onProfileUpdated={(updated) => setOperator(updated)}
          currentView={currentView}
          onViewChange={setCurrentView}
        />

        {currentView === "ADMIN" && operator.role === "ADMINISTRADOR" ? (
          <AdminDashboard currentAdminId={operator.id} />
        ) : (
          <div className="space-y-6">
            <SyncQueueStatus
              isOnline={isOnline}
              isSyncing={isSyncing}
              swRegistered={swRegistered}
              queueItems={queueItems}
              lastSyncMessage={lastSyncMessage}
              onTriggerManualSync={triggerManualSync}
              onRemoveQueueItem={removeQueueItem}
            />

            <BalanceDashboard
              balance={balance}
              loading={balanceLoading}
              onRefresh={() => void loadDataFromBackendOrCache()}
            />

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
              <div className="lg:col-span-5">
                <TransactionForm
                  isOnline={isOnline}
                  defaultOperatorName={operator.full_name}
                  defaultOperatorType={operator.role}
                  currentTankLevel={
                    balance?.last_reported_tank_level_liters ?? 0
                  }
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
          </div>
        )}
      </main>
    </div>
  );
}
