"use client";

/**
 * Historial Auditado de Transacciones con Paginación Basada en Cursor (`GET /api/v1/transactions`).
 *
 * Incluye filtros por tipo de movimiento, tipo de operador, búsqueda por nombre
 * y soporte de lectura desde caché local IndexedDB cuando no hay conexión.
 */

import React from "react";
import {
  ChevronDown,
  ExternalLink,
  Filter,
  History,
  Search,
} from "lucide-react";
import { resolveEvidenceUrl } from "@/lib/api-client";
import type {
  FuelTransactionDTO,
  OperatorType,
  TransactionType,
} from "@/types/fuel";

interface TransactionHistoryProps {
  transactions: FuelTransactionDTO[];
  loading: boolean;
  hasMore: boolean;
  filterTransactionType: TransactionType | "";
  filterOperatorType: OperatorType | "";
  filterOperatorName: string;
  onFilterTransactionTypeChange: (val: TransactionType | "") => void;
  onFilterOperatorTypeChange: (val: OperatorType | "") => void;
  onFilterOperatorNameChange: (val: string) => void;
  onLoadMore: () => void;
}

export function TransactionHistory({
  transactions,
  loading,
  hasMore,
  filterTransactionType,
  filterOperatorType,
  filterOperatorName,
  onFilterTransactionTypeChange,
  onFilterOperatorTypeChange,
  onFilterOperatorNameChange,
  onLoadMore,
}: TransactionHistoryProps) {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 shadow-lg">
      <div className="mb-4 flex flex-col gap-3 border-b border-slate-800 pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-center gap-2.5">
          <History className="h-5 w-5 text-amber-400" />
          <div>
            <h2 className="text-base font-bold text-slate-100">
              Bitácora Inmutable de Transacciones (Cursor Pagination)
            </h2>
            <p className="text-xs text-slate-400">
              Ordenamiento temporal UUIDv7 • Índices B-Tree en PostgreSQL 15+
            </p>
          </div>
        </div>

        {/* Barra de Filtros */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5">
            <Search className="h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              value={filterOperatorName}
              onChange={(e) => onFilterOperatorNameChange(e.target.value)}
              placeholder="Filtrar por operador..."
              aria-label="Filtrar por nombre de operador"
              className="w-36 bg-transparent text-xs text-slate-200 focus:outline-none"
            />
          </div>

          <div className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5">
            <Filter className="h-3.5 w-3.5 text-slate-400" />
            <select
              value={filterTransactionType}
              onChange={(e) =>
                onFilterTransactionTypeChange(
                  e.target.value as TransactionType | ""
                )
              }
              aria-label="Filtrar por tipo de operación"
              className="bg-slate-950 text-xs text-slate-200 focus:outline-none"
            >
              <option value="">Todos los Tipos</option>
              <option value="CARGA">CARGA</option>
              <option value="DESCARGA">DESCARGA</option>
            </select>
          </div>

          <select
            value={filterOperatorType}
            onChange={(e) =>
              onFilterOperatorTypeChange(e.target.value as OperatorType | "")
            }
            aria-label="Filtrar por rol de responsable"
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none"
          >
            <option value="">Todos los Roles</option>
            <option value="OPERADOR_INTERNO">OPERADOR_INTERNO</option>
            <option value="CHOFER">CHOFER</option>
          </select>
        </div>
      </div>

      {/* Tabla Responsiva */}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs text-slate-300">
          <thead className="border-b border-slate-800 bg-slate-950/60 text-[11px] uppercase text-slate-400">
            <tr>
              <th className="px-3 py-2.5">Fecha UTC / UUIDv7</th>
              <th className="px-3 py-2.5">Acción</th>
              <th className="px-3 py-2.5">Responsable / Placa</th>
              <th className="px-3 py-2.5 text-right">Volumen (L)</th>
              <th className="px-3 py-2.5 text-right">Nivel Final (L)</th>
              <th className="px-3 py-2.5">Motivo / Evidencia S3</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {transactions.length === 0 ? (
              <tr>
                <td
                  colSpan={6}
                  className="px-4 py-8 text-center text-xs text-slate-500"
                >
                  {loading
                    ? "Consultando transacciones en PostgreSQL..."
                    : "No se encontraron transacciones con los filtros seleccionados."}
                </td>
              </tr>
            ) : (
              transactions.map((tx) => (
                <tr
                  key={tx.id}
                  className="transition hover:bg-slate-800/40"
                >
                  <td className="px-3 py-3 font-mono">
                    <div className="text-slate-200">
                      {new Date(tx.timestamp).toLocaleString("es-ES")}
                    </div>
                    <div className="text-[10px] text-slate-500">
                      ID: {tx.id.slice(0, 13)}...
                    </div>
                  </td>

                  <td className="px-3 py-3">
                    <span
                      className={`inline-flex rounded-md px-2 py-0.5 text-[10px] font-bold ${
                        tx.transaction_type === "CARGA"
                          ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
                          : "bg-rose-500/20 text-rose-300 border border-rose-500/30"
                      }`}
                    >
                      {tx.transaction_type}
                    </span>
                  </td>

                  <td className="px-3 py-3">
                    <div className="font-semibold text-slate-100">
                      {tx.operator_name}
                    </div>
                    <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                      <span>{tx.operator_type}</span>
                      {tx.vehicle_plate && (
                        <span className="rounded bg-amber-500/15 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-amber-300">
                          Placa: {tx.vehicle_plate}
                        </span>
                      )}
                    </div>
                  </td>

                  <td
                    className={`px-3 py-3 text-right font-mono font-bold ${
                      tx.transaction_type === "CARGA"
                        ? "text-emerald-400"
                        : "text-rose-400"
                    }`}
                  >
                    {tx.transaction_type === "CARGA" ? "+" : "-"}
                    {tx.volume_liters.toLocaleString("es-ES", {
                      minimumFractionDigits: 2,
                    })}
                  </td>

                  <td className="px-3 py-3 text-right font-mono text-slate-200">
                    {tx.tank_final_level.toLocaleString("es-ES", {
                      minimumFractionDigits: 2,
                    })}
                  </td>

                  <td className="px-3 py-3">
                    <div className="max-w-xs truncate text-slate-300">
                      {tx.purpose ?? "Recepción en tanque principal"}
                    </div>
                    <div className="mt-0.5 flex items-center gap-2 font-mono text-[10px] text-slate-400">
                      <a
                        href={resolveEvidenceUrl(tx.evidence_photo_url)}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-amber-400 hover:underline"
                      >
                        <span>WebP S3</span>
                        <ExternalLink className="h-2.5 w-2.5" />
                      </a>
                      <span>• SHA256: {tx.evidence_sha256.slice(0, 10)}...</span>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Controles de Paginación por Cursor */}
      {hasMore && (
        <div className="mt-4 flex justify-center border-t border-slate-800 pt-3">
          <button
            type="button"
            onClick={onLoadMore}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            <ChevronDown className="h-4 w-4" />
            {loading
              ? "Cargando siguiente cursor..."
              : "Cargar Más Registros (Cursor Pagination)"}
          </button>
        </div>
      )}
    </section>
  );
}

