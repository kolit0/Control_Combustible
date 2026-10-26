"use client";

/**
 * Barra Superior Corporativa Vencatalyst.
 */

import React from "react";
import {
  Building2,
  Fuel,
  LogOut,
  UserCheck,
} from "lucide-react";
import { logoutOperatorSession } from "@/lib/api-client";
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
  currentView = "PATIO",
  onViewChange,
}: UserNavBarProps) {
  const isAdmin = operator.role === "ADMINISTRADOR";

  const roleLabel =
    operator.role === "ADMINISTRADOR"
      ? "Administrador"
      : operator.role === "CHOFER"
        ? "Chofer"
        : "Operador Interno";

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
    <header className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="h-1.5 w-full bg-[#E31B23]" />
      <div className="flex flex-col gap-4 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        {/* Identidad Corporativa Vencatalyst */}
        <div className="flex items-center gap-4">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src="/logo-vencatalyst.png"
            alt="Vencatalyst"
            className="h-10 w-auto object-contain"
          />
          <div className="h-8 w-px bg-slate-200 hidden sm:block" />
          <div>
            <h1 className="text-base font-bold tracking-tight text-slate-900 sm:text-lg">
              Control de Combustible (Gasoil)
            </h1>
            <p className="text-xs text-slate-500">
              Plataforma de Gestión de Inventario y Despacho
            </p>
          </div>
        </div>

        {/* Controles de Usuario y Cambio de Vista */}
        <div className="flex flex-wrap items-center gap-3">
          {isAdmin && onViewChange && (
            <div className="flex items-center rounded-xl bg-slate-100 p-1 border border-slate-200">
              <button
                type="button"
                onClick={() => onViewChange("ADMIN")}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  currentView === "ADMIN"
                    ? "bg-[#E31B23] text-white shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Building2 className="h-3.5 w-3.5" />
                Administración
              </button>
              <button
                type="button"
                onClick={() => onViewChange("PATIO")}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  currentView === "PATIO"
                    ? "bg-[#E31B23] text-white shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Fuel className="h-3.5 w-3.5" />
                Operación de Tanques
              </button>
            </div>
          )}

          {/* Credencial del Usuario Activo */}
          <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-1.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#E31B23]/10 text-[#E31B23]">
              <UserCheck className="h-4 w-4" />
            </div>
            <div className="text-left">
              <div className="text-xs font-bold text-slate-800">
                {operator.full_name}
              </div>
              <div className="text-[11px] text-slate-500">
                @{operator.username} •{" "}
                <span className="font-semibold text-[#E31B23]">{roleLabel}</span>
              </div>
            </div>
          </div>

          {/* Botón Cerrar Sesión */}
          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:border-[#E31B23] hover:bg-red-50 hover:text-[#E31B23] transition-all"
          >
            <LogOut className="h-3.5 w-3.5" />
            <span>Cerrar Sesión</span>
          </button>
        </div>
      </div>
    </header>
  );
}
