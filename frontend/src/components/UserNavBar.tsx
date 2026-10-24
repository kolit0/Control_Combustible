"use client";

/**
 * Barra Superior de Navegación y Sesión del Operador Autenticado.
 *
 * Muestra la identidad del operador validado con JWT RS256,
 * botón para Silent Refresh manual y botón para Cerrar Sesión (destruir cookies HttpOnly).
 */

import React, { useState } from "react";
import {
  Gauge,
  Layers,
  LogOut,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  Users,
} from "lucide-react";
import { logoutOperatorSession, triggerSilentRefresh, fetchAuthenticatedOperator } from "@/lib/api-client";
import type { OperatorProfileDTO } from "@/types/fuel";

interface UserNavBarProps {
  operator: OperatorProfileDTO;
  onLogout: () => void;
  onProfileUpdated?: (updated: OperatorProfileDTO) => void;
  currentView?: "PATIO" | "ADMIN";
  onViewChange?: (view: "PATIO" | "ADMIN") => void;
}

export function UserNavBar({
  operator,
  onLogout,
  onProfileUpdated,
  currentView = "PATIO",
  onViewChange,
}: UserNavBarProps) {
  const [refreshing, setRefreshing] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const isAdmin = operator.role === "ADMINISTRADOR";

  const handleSilentRefresh = async () => {
    setRefreshing(true);
    setFeedback(null);
    try {
      const ok = await triggerSilentRefresh();
      if (ok) {
        const updated = await fetchAuthenticatedOperator();
        if (updated && onProfileUpdated) {
          onProfileUpdated(updated);
        }
        setFeedback("Sesión RS256 rotada exitosamente.");
        setTimeout(() => setFeedback(null), 3000);
      } else {
        setFeedback("No se pudo rotar el token. Inicie sesión de nuevo.");
      }
    } finally {
      setRefreshing(false);
    }
  };

  const handleLogout = async () => {
    try {
      await logoutOperatorSession();
    } catch {
      // Ignorar error de red al salir
    } finally {
      onLogout();
    }
  };

  return (
    <header className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4 shadow-xl backdrop-blur-md">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {/* Identidad del Sistema */}
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-amber-500 to-amber-600 text-slate-950 shadow-lg shadow-amber-500/20">
            <Gauge className="h-6 w-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-extrabold tracking-tight text-slate-100 sm:text-xl">
                Sistema de Control de Gasoil
              </h1>
              <span className="hidden sm:inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] font-mono text-emerald-400 border border-emerald-500/25">
                <ShieldCheck className="h-3 w-3" />
                RS256 Autenticado
              </span>
            </div>
            <p className="text-xs text-slate-400">
              Telemetría de Patio • Evidencia S3 WebP • Offline-First IndexedDB
            </p>
          </div>
        </div>

        {/* Datos del Operador y Acciones */}
        <div className="flex flex-wrap items-center gap-2.5">
          {/* Conmutador de Vistas para Administradores */}
          {isAdmin && onViewChange && (
            <div className="flex items-center rounded-xl bg-slate-950 p-1 border border-slate-800">
              <button
                type="button"
                onClick={() => onViewChange("PATIO")}
                className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                  currentView === "PATIO"
                    ? "bg-amber-500 text-slate-950 shadow"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Layers className="h-3.5 w-3.5" />
                Patio
              </button>
              <button
                type="button"
                onClick={() => onViewChange("ADMIN")}
                className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                  currentView === "ADMIN"
                    ? "bg-amber-500 text-slate-950 shadow"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Users className="h-3.5 w-3.5" />
                Panel Admin
              </button>
            </div>
          )}

          {/* Badge del Operador */}
          <div className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/80 px-3 py-1.5">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-amber-500/15 text-amber-400">
              <UserCheck className="h-4 w-4" />
            </div>
            <div className="text-left">
              <div className="text-xs font-semibold text-slate-200">
                {operator.full_name}
              </div>
              <div className="text-[10px] font-mono text-slate-400">
                @{operator.username} •{" "}
                <span className="text-amber-400">{operator.role}</span>
              </div>
            </div>
          </div>

          {/* Botón Silent Refresh */}
          <button
            type="button"
            onClick={handleSilentRefresh}
            disabled={refreshing}
            title="Rotar silent refresh token RS256"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/80 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 hover:text-white transition-all disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
            />
            <span className="hidden md:inline">Rotar Token</span>
          </button>

          {/* Botón Cerrar Sesión */}
          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs font-semibold text-rose-300 hover:bg-rose-500/20 hover:text-rose-200 transition-all"
          >
            <LogOut className="h-3.5 w-3.5" />
            <span>Cerrar Sesión</span>
          </button>
        </div>
      </div>

      {feedback && (
        <div className="mt-2 text-right text-[11px] font-mono text-emerald-400 animate-in fade-in">
          {feedback}
        </div>
      )}
    </header>
  );
}

