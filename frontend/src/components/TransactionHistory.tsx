"use client";

/**
 * Historial Corporativo de Movimientos de Combustible con Visor de Evidencia Fotográfica.
 */

import React, { useState } from "react";
import {
  ChevronDown,
  ExternalLink,
  Eye,
  Filter,
  History,
  Image as ImageIcon,
  Search,
  X,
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
  const [selectedTx, setSelectedTx] = useState<FuelTransactionDTO | null>(null);
  const [imgError, setImgError] = useState(false);

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-col gap-3 border-b border-slate-100 pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#E31B23]/10 text-[#E31B23]">
            <History className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900">
              Historial de Movimientos de Gasoil
            </h2>
            <p className="text-xs text-slate-500">
              Registro cronológico de ingresos y despachos realizados
            </p>
          </div>
        </div>

        {/* Barra de Filtros */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5">
            <Search className="h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              value={filterOperatorName}
              onChange={(e) => onFilterOperatorNameChange(e.target.value)}
              placeholder="Buscar responsable..."
              aria-label="Filtrar por nombre de operador"
              className="w-36 bg-transparent text-xs text-slate-800 placeholder-slate-400 focus:outline-none"
            />
          </div>

          <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5">
            <Filter className="h-3.5 w-3.5 text-slate-400" />
            <select
              value={filterTransactionType}
              onChange={(e) =>
                onFilterTransactionTypeChange(
                  e.target.value as TransactionType | ""
                )
              }
              aria-label="Filtrar por tipo de operación"
              className="bg-transparent text-xs text-slate-700 focus:outline-none"
            >
              <option value="">Todos los Tipos</option>
              <option value="CARGA">Ingresos (CARGA)</option>
              <option value="DESCARGA">Retiros (DESCARGA)</option>
            </select>
          </div>

          <select
            value={filterOperatorType}
            onChange={(e) =>
              onFilterOperatorTypeChange(e.target.value as OperatorType | "")
            }
            aria-label="Filtrar por rol de responsable"
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700 focus:outline-none"
          >
            <option value="">Todos los Cargos</option>
            <option value="OPERADOR_INTERNO">Operador Interno</option>
            <option value="CHOFER">Chofer</option>
          </select>
        </div>
      </div>

      {/* Tabla Responsiva */}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs text-slate-700">
          <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold uppercase text-slate-500">
            <tr>
              <th className="px-3 py-3">Fecha y Hora</th>
              <th className="px-3 py-3">Operación</th>
              <th className="px-3 py-3">Responsable / Unidad</th>
              <th className="px-3 py-3 text-right">Cantidad (L)</th>
              <th className="px-3 py-3 text-right">Nivel Tanque (L)</th>
              <th className="px-3 py-3">Detalle / Respaldo</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {transactions.length === 0 ? (
              <tr>
                <td
                  colSpan={6}
                  className="px-4 py-8 text-center text-xs text-slate-400"
                >
                  {loading
                    ? "Cargando historial de movimientos..."
                    : "No se encontraron movimientos con los filtros seleccionados."}
                </td>
              </tr>
            ) : (
              transactions.map((tx) => (
                <tr key={tx.id} className="transition hover:bg-slate-50">
                  <td className="px-3 py-3 whitespace-nowrap">
                    <div className="font-medium text-slate-800">
                      {new Date(tx.timestamp).toLocaleString("es-ES")}
                    </div>
                  </td>

                  <td className="px-3 py-3">
                    <span
                      className={`inline-flex rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                        tx.transaction_type === "CARGA"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-red-100 text-red-800"
                      }`}
                    >
                      {tx.transaction_type}
                    </span>
                  </td>

                  <td className="px-3 py-3">
                    <div className="font-semibold text-slate-900">
                      {tx.operator_name}
                    </div>
                    <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
                      <span>
                        {tx.operator_type === "CHOFER"
                          ? "Chofer"
                          : "Operador Interno"}
                      </span>
                      {tx.vehicle_plate && (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-slate-800 border border-slate-200">
                          Placa: {tx.vehicle_plate}
                        </span>
                      )}
                    </div>
                  </td>

                  <td
                    className={`px-3 py-3 text-right font-mono font-bold ${
                      tx.transaction_type === "CARGA"
                        ? "text-emerald-700"
                        : "text-[#E31B23]"
                    }`}
                  >
                    {tx.transaction_type === "CARGA" ? "+" : "-"}
                    {tx.volume_liters.toLocaleString("es-ES", {
                      minimumFractionDigits: 2,
                    })}
                  </td>

                  <td className="px-3 py-3 text-right font-mono font-semibold text-slate-800">
                    {tx.tank_final_level.toLocaleString("es-ES", {
                      minimumFractionDigits: 2,
                    })}
                  </td>

                  <td className="px-3 py-3">
                    <div className="max-w-xs truncate text-slate-700">
                      {tx.purpose ?? "Ingreso a tanque principal"}
                    </div>
                    <div className="mt-1">
                      <button
                        type="button"
                        onClick={() => {
                          setImgError(false);
                          setSelectedTx(tx);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-semibold text-[#E31B23] hover:bg-red-50 hover:border-red-200 transition"
                      >
                        <Eye className="h-3 w-3" />
                        <span>Ver Evidencia</span>
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {hasMore && (
        <div className="mt-4 flex justify-center border-t border-slate-100 pt-3">
          <button
            type="button"
            onClick={onLoadMore}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
          >
            <ChevronDown className="h-4 w-4" />
            {loading ? "Cargando más registros..." : "Ver Más Movimientos"}
          </button>
        </div>
      )}

      {/* Modal de Visualización de Evidencia */}
      {selectedTx && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm">
          <div className="relative max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <ImageIcon className="h-5 w-5 text-[#E31B23]" />
                <h3 className="text-base font-bold text-slate-900">
                  Respaldo Fotográfico • {selectedTx.transaction_type}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedTx(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex min-h-[260px] items-center justify-center rounded-xl border border-slate-200 bg-slate-50 p-3">
              {!imgError ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={resolveEvidenceUrl(selectedTx.evidence_photo_url)}
                  alt={`Evidencia ${selectedTx.id}`}
                  onError={() => setImgError(true)}
                  className="max-h-[420px] w-auto max-w-full rounded-lg object-contain shadow-sm"
                />
              ) : (
                <div className="text-center p-6 space-y-2">
                  <ImageIcon className="mx-auto h-10 w-10 text-slate-300" />
                  <p className="text-xs font-semibold text-slate-600">
                    La imagen de este registro no se encuentra disponible en el almacenamiento local.
                  </p>
                </div>
              )}
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3">
              <div className="rounded-xl bg-slate-50 p-3 border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-500 uppercase">
                  Cantidad
                </span>
                <div className="font-mono text-sm font-bold text-slate-900 mt-0.5">
                  {selectedTx.volume_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3 border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-500 uppercase">
                  Nivel Resultante
                </span>
                <div className="font-mono text-sm font-bold text-slate-900 mt-0.5">
                  {selectedTx.tank_final_level.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3 border border-slate-200 col-span-2 sm:col-span-1">
                <span className="text-[10px] font-semibold text-slate-500 uppercase">
                  Responsable
                </span>
                <div className="font-semibold text-slate-900 truncate mt-0.5">
                  {selectedTx.operator_name}
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between border-t border-slate-100 pt-3">
              <a
                href={resolveEvidenceUrl(selectedTx.evidence_photo_url)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#E31B23] hover:underline"
              >
                <ExternalLink className="h-3.5 w-3.5" />
                Abrir imagen en pestaña nueva
              </a>
              <button
                type="button"
                onClick={() => setSelectedTx(null)}
                className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
