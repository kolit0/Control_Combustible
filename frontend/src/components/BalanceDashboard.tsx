"use client";

/**
 * Panel Analítico en Tiempo Real del Balance Volumétrico (`GET /api/v1/analytics/balance`).
 *
 * Muestra los agregados SQL `SUM(CASE...)`, el nivel físico reportado del tanque
 * y la auditoría de discrepancia volumétrica.
 */

import React from "react";
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Droplets,
  RefreshCcw,
} from "lucide-react";
import type { VolumetricBalanceDTO } from "@/types/fuel";

interface BalanceDashboardProps {
  balance: VolumetricBalanceDTO | null;
  loading: boolean;
  onRefresh: () => void;
}

const MAX_TANK_CAPACITY = Number(
  process.env.NEXT_PUBLIC_TANK_MAX_CAPACITY_LITERS ?? 50000
);

export function BalanceDashboard({
  balance,
  loading,
  onRefresh,
}: BalanceDashboardProps) {
  const physicalLevel = balance?.last_reported_tank_level_liters ?? 0;
  const theoreticalLevel = balance?.theoretical_balance_liters ?? 0;
  const totalLoaded = balance?.total_loaded_liters ?? 0;
  const totalDischarged = balance?.total_discharged_liters ?? 0;
  const discrepancy = balance?.discrepancy_liters ?? 0;

  const fillPercentage = Math.min(
    100,
    Math.max(0, Math.round((physicalLevel / MAX_TANK_CAPACITY) * 100))
  );

  const hasHighDiscrepancy = Math.abs(discrepancy) > 50;

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 shadow-lg">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <Droplets className="h-5 w-5 text-amber-400" />
          <h2 className="text-base font-bold tracking-tight text-slate-100">
            Telemetría Volumétrica en Tiempo Real (SQL Aggregation)
          </h2>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
        >
          <RefreshCcw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Actualizar Balance
        </button>
      </div>

      {/* Barra de nivel físico del tanque */}
      <div className="mb-5 rounded-lg border border-slate-800 bg-slate-950 p-3.5">
        <div className="mb-1.5 flex items-center justify-between text-xs">
          <span className="font-medium text-slate-300">
            Nivel Físico del Tanque Principal (Capacidad: {MAX_TANK_CAPACITY.toLocaleString()} L)
          </span>
          <span className="font-mono font-bold text-amber-400">
            {physicalLevel.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L ({fillPercentage}%)
          </span>
        </div>
        <div className="h-3 w-full overflow-hidden rounded-full bg-slate-800">
          <div
            className="h-full rounded-full bg-gradient-to-r from-amber-500 to-emerald-400 transition-all duration-500"
            style={{ width: `${fillPercentage}%` }}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Total CARGAS (SQL SUM)</span>
            <ArrowUpRight className="h-4 w-4 text-emerald-400" />
          </div>
          <p className="mt-1.5 font-mono text-xl font-bold text-emerald-400">
            +{totalLoaded.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
          </p>
          <p className="mt-1 text-[11px] text-slate-500">
            {balance?.load_transactions_count ?? 0} recepciones registradas
          </p>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Total DESCARGAS (SQL SUM)</span>
            <ArrowDownRight className="h-4 w-4 text-rose-400" />
          </div>
          <p className="mt-1.5 font-mono text-xl font-bold text-rose-400">
            -{totalDischarged.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
          </p>
          <p className="mt-1 text-[11px] text-slate-500">
            {balance?.discharge_transactions_count ?? 0} despachos registrados
          </p>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Balance Teórico Neto</span>
            <Activity className="h-4 w-4 text-sky-400" />
          </div>
          <p className="mt-1.5 font-mono text-xl font-bold text-sky-400">
            {theoreticalLevel.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
          </p>
          <p className="mt-1 text-[11px] text-slate-500">
            Total operaciones: {balance?.total_transactions_count ?? 0}
          </p>
        </div>

        <div
          className={`rounded-lg border p-3.5 ${
            hasHighDiscrepancy
              ? "border-amber-500/40 bg-amber-500/10"
              : "border-slate-800 bg-slate-950/70"
          }`}
        >
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Varianza (Físico vs Teórico)</span>
            <AlertTriangle
              className={`h-4 w-4 ${
                hasHighDiscrepancy ? "text-amber-400" : "text-slate-500"
              }`}
            />
          </div>
          <p
            className={`mt-1.5 font-mono text-xl font-bold ${
              hasHighDiscrepancy ? "text-amber-300" : "text-slate-200"
            }`}
          >
            {discrepancy >= 0 ? "+" : ""}
            {discrepancy.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
          </p>
          <p className="mt-1 text-[11px] text-slate-400">
            {hasHighDiscrepancy
              ? "Revisar calibración o evaporación en tanque"
              : "Dentro de tolerancia volumétrica"}
          </p>
        </div>
      </div>
    </section>
  );
}

