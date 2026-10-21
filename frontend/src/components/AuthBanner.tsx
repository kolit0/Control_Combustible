"use client";

/**
 * Barra de Estado de Autenticación Zero-Trust (RS256 + Cookies HttpOnly + Silent Refresh).
 *
 * Nunca almacena tokens en `localStorage`. Permite iniciar sesión con las credenciales
 * del supervisor de patio, verificar el estado de la cookie HttpOnly y probar la
 * rotación silenciosa de tokens (`POST /api/v1/auth/refresh`).
 */

import React, { useEffect, useState } from "react";
import {
  KeyRound,
  LogIn,
  LogOut,
  RefreshCw,
  ShieldCheck,
  ShieldAlert,
} from "lucide-react";
import {
  fetchAuthenticatedOperator,
  loginOperatorSession,
  logoutOperatorSession,
  triggerSilentRefresh,
} from "@/lib/api-client";
import type { OperatorProfileDTO } from "@/types/fuel";

export function AuthBanner() {
  const [operator, setOperator] = useState<OperatorProfileDTO | null>(null);
  const [username, setUsername] = useState("operador_patio");
  const [password, setPassword] = useState("GasoilPatio#2026!");
  const [loading, setLoading] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  useEffect(() => {
    void fetchAuthenticatedOperator().then((profile) => {
      if (profile) setOperator(profile);
    });
  }, []);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setFeedback(null);
    try {
      const profile = await loginOperatorSession(username, password);
      setOperator(profile);
      setFeedback("Sesión RS256 establecida en Cookie HttpOnly (SameSite=Strict).");
    } catch (err) {
      setFeedback(
        err instanceof Error ? err.message : "Error al autenticar operador."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSilentRefresh = async () => {
    setLoading(true);
    setFeedback(null);
    try {
      const ok = await triggerSilentRefresh();
      if (ok) {
        const updated = await fetchAuthenticatedOperator();
        setOperator(updated);
        setFeedback("Silent Refresh RS256 completado (JTI anterior revocado en Redis).");
      } else {
        setFeedback("No se pudo refrescar la sesión (inicie sesión primero).");
      }
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    setLoading(true);
    try {
      await logoutOperatorSession();
      setOperator(null);
      setFeedback("Cookies HttpOnly destruidas y JTI revocado.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 shadow-lg">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-center gap-3">
          {operator ? (
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
              <ShieldCheck className="h-5 w-5" />
            </div>
          ) : (
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-amber-500/15 text-amber-400 border border-amber-500/30">
              <ShieldAlert className="h-5 w-5" />
            </div>
          )}
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-slate-100">
                {operator
                  ? `${operator.full_name} (${operator.username})`
                  : "Sesión Zero-Trust RS256 (Cookies HttpOnly)"}
              </span>
              <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-[11px] font-mono text-amber-400 border border-slate-700">
                RS256 • HttpOnly • SameSite=Strict
              </span>
            </div>
            <p className="text-xs text-slate-400">
              {operator
                ? `Rol: ${operator.role} • Expira: ${new Date(operator.session_expires_at).toLocaleTimeString()} • Trace: ${operator.trace_id.slice(0, 12)}...`
                : "Sin JWT en localStorage. Autentíquese para vincular su cuenta a las auditorías SQL."}
            </p>
          </div>
        </div>

        {operator ? (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleSilentRefresh}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Silent Refresh
            </button>
            <button
              type="button"
              onClick={handleLogout}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
            >
              <LogOut className="h-3.5 w-3.5" />
              Cerrar Sesión
            </button>
          </div>
        ) : (
          <form onSubmit={handleLogin} className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1">
              <KeyRound className="h-3.5 w-3.5 text-slate-500" />
              <input
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Usuario"
                aria-label="Usuario operador"
                className="w-28 bg-transparent text-xs text-slate-200 focus:outline-none"
              />
            </div>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Contraseña"
              aria-label="Contraseña operador"
              className="w-32 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
            >
              <LogIn className="h-3.5 w-3.5" />
              {loading ? "Validando..." : "Autenticar Patio"}
            </button>
          </form>
        )}
      </div>

      {feedback && (
        <p className="mt-2 text-xs text-amber-300/90 font-mono">{feedback}</p>
      )}
    </div>
  );
}

