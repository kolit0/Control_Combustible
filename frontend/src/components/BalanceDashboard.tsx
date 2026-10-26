"use client";

/**
 * Panel Corporativo de Estado del Inventario de Gasoil.
 */

import React from "react";
import {
  Activity,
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
  const totalLoaded = balance?.total_loaded_liters ?? 0;
  const totalDischarged = balance?.total_discharged_liters ?? 0;
  const totalCount = balance?.total_transactions_count ?? 0;

  const fillPercentage = Math.min(
    100,
    Math.max(0, Math.round((physicalLevel / MAX_TANK_CAPACITY) * 100))
  );

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#E31B23]/10 text-[#E31B23]">
            <Droplets className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold tracking-tight text-slate-900">
              Estado Actual del Inventario de Gasoil
            </h2>
            <p className="text-xs text-slate-500">
              Disponibilidad en tanque principal y resumen acumulado de operaciones
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 transition"
        >
          <RefreshCcw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Actualizar Inventario
        </button>
      </div>

      {/* Indicador de Nivel de Tanque */}
      <div className="mb-5 rounded-xl border border-slate-200 bg-slate-50 p-4">
        <div className="mb-2 flex items-center justify-between text-xs">
          <span className="font-semibold text-slate-700">
            Disponibilidad en Tanque Principal (Capacidad Máx: {MAX_TANK_CAPACITY.toLocaleString("es-ES")} L)
          </span>
          <span className="font-bold text-sm text-[#E31B23]">
            {physicalLevel.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L ({fillPercentage}%)
          </span>
        </div>
        <div className="h-3.5 w-full overflow-hidden rounded-full bg-slate-200">
          <div
            className="h-full rounded-full bg-gradient-to-r from-[#E31B23] to-red-500 transition-all duration-500"
            style={{ width: `${fillPercentage}%` }}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>Nivel Disponible en Tanque</span>
            <Activity className="h-4 w-4 text-[#E31B23]" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">
            {physicalLevel.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {totalCount} movimientos registrados en total
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>Total Ingresos (Cargas)</span>
            <ArrowUpRight className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-emerald-700">
            +{totalLoaded.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {balance?.load_transactions_count ?? 0} recepciones de combustible
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>Total Retiros (Despachos)</span>
            <ArrowDownRight className="h-4 w-4 text-[#E31B23]" />
          </div>
          <p className="mt-2 text-2xl font-bold text-[#E31B23]">
            -{totalDischarged.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {balance?.discharge_transactions_count ?? 0} despachos a unidades
          </p>
        </div>
      </div>
    </section>
  );
}
