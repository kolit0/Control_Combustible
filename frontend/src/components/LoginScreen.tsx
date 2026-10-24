"use client";

/**
 * Pantalla Corporativa de Inicio de Sesión de Telemetría Gasoil (Zero-Trust RS256).
 *
 * Entorno de Producción Empresarial:
 * - Sin credenciales de prueba expuestas ni botones demo.
 * - Validación estricta de credenciales en servidor.
 * - Soporte para operadores de patio, choferes y administradores generales.
 */

import React, { useState } from "react";
import {
  AlertCircle,
  Eye,
  EyeOff,
  Fuel,
  Gauge,
  Loader2,
  Lock,
  LogIn,
  ShieldCheck,
  User,
  Users,
} from "lucide-react";
import { loginOperatorSession } from "@/lib/api-client";
import type { OperatorProfileDTO } from "@/types/fuel";

interface LoginScreenProps {
  onLoginSuccess: (profile: OperatorProfileDTO) => void;
}

export function LoginScreen({ onLoginSuccess }: LoginScreenProps) {
  const [portalType, setPortalType] = useState<"PATIO" | "ADMIN">("PATIO");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) {
      setErrorMessage("Por favor introduzca su usuario y contraseña.");
      return;
    }

    setLoading(true);
    setErrorMessage(null);

    try {
      const profile = await loginOperatorSession(username.trim(), password);
      onLoginSuccess(profile);
    } catch (err) {
      if (err instanceof Error) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage(
          "Error de comunicación con el servicio central de autenticación."
        );
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-[92vh] flex-col items-center justify-center px-4 py-8">
      <div className="w-full max-w-md space-y-6">
        {/* Cabecera Corporativa */}
        <div className="text-center space-y-3">
          <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-amber-500 to-amber-600 text-slate-950 shadow-xl shadow-amber-500/25">
            <Gauge className="h-9 w-9" />
          </div>
          <div>
            <h1 className="text-2xl font-black tracking-tight text-slate-100 sm:text-3xl">
              Sistema de Control de Gasoil
            </h1>
            <p className="mt-1 text-sm text-slate-400">
              Plataforma Corporativa de Telemetría e Inventario Volumétrico
            </p>
          </div>
          <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-1 text-xs font-medium text-emerald-400">
            <ShieldCheck className="h-3.5 w-3.5" />
            Autenticación Segura • Zero-Trust RS256
          </div>
        </div>

        {/* Tarjeta de Autenticación */}
        <div className="rounded-2xl border border-slate-800 bg-slate-900/95 p-6 sm:p-8 shadow-2xl backdrop-blur-md">
          {/* Selector de Perfil / Portal */}
          <div className="grid grid-cols-2 gap-2 rounded-xl bg-slate-950 p-1 mb-6 border border-slate-800">
            <button
              type="button"
              onClick={() => {
                setPortalType("PATIO");
                setErrorMessage(null);
              }}
              className={`flex items-center justify-center gap-2 rounded-lg py-2 text-xs font-semibold transition-all ${
                portalType === "PATIO"
                  ? "bg-amber-500 text-slate-950 shadow"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Fuel className="h-3.5 w-3.5" />
              Operador / Chofer
            </button>
            <button
              type="button"
              onClick={() => {
                setPortalType("ADMIN");
                setErrorMessage(null);
              }}
              className={`flex items-center justify-center gap-2 rounded-lg py-2 text-xs font-semibold transition-all ${
                portalType === "ADMIN"
                  ? "bg-amber-500 text-slate-950 shadow"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Users className="h-3.5 w-3.5" />
              Administración
            </button>
          </div>

          <div className="mb-5 space-y-1 text-left">
            <h2 className="text-base font-bold text-slate-100">
              {portalType === "PATIO"
                ? "Acceso a Operaciones de Patio"
                : "Portal de Supervisión y Auditoría"}
            </h2>
            <p className="text-xs text-slate-400">
              {portalType === "PATIO"
                ? "Ingrese con su cuenta asignada para registrar maniobras de combustible."
                : "Acceso reservado a supervisores para gestión de cuentas y auditoría de evidencias."}
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {errorMessage && (
              <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300 animate-in fade-in">
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-400 mt-0.5" />
                <span className="leading-relaxed">{errorMessage}</span>
              </div>
            )}

            {/* Input Usuario */}
            <div className="space-y-1.5">
              <label
                htmlFor="login-username"
                className="text-xs font-medium text-slate-300 flex items-center gap-1.5"
              >
                <User className="h-3.5 w-3.5 text-slate-400" />
                Nombre de Usuario
              </label>
              <input
                id="login-username"
                type="text"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder={portalType === "PATIO" ? "ej. op_gonzalez" : "ej. admin_general"}
                disabled={loading}
                className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 shadow-inner focus:border-amber-500 focus:outline-none focus:ring-1 focus:ring-amber-500 disabled:opacity-50"
                required
              />
            </div>

            {/* Input Contraseña */}
            <div className="space-y-1.5">
              <label
                htmlFor="login-password"
                className="text-xs font-medium text-slate-300 flex items-center gap-1.5"
              >
                <Lock className="h-3.5 w-3.5 text-slate-400" />
                Contraseña
              </label>
              <div className="relative">
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••••••"
                  disabled={loading}
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 pr-10 text-sm text-slate-100 placeholder-slate-500 shadow-inner focus:border-amber-500 focus:outline-none focus:ring-1 focus:ring-amber-500 disabled:opacity-50"
                  required
                />
                <button
                  type="button"
                  tabIndex={-1}
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="absolute inset-y-0 right-0 flex items-center px-3 text-slate-400 hover:text-slate-200"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" />
                  ) : (
                    <Eye className="h-4 w-4" />
                  )}
                </button>
              </div>
            </div>

            {/* Botón de Acceso */}
            <button
              type="submit"
              disabled={loading}
              className="mt-2 flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-amber-500 to-amber-600 px-4 py-2.5 text-sm font-bold text-slate-950 shadow-lg shadow-amber-500/20 hover:from-amber-400 hover:to-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/50 disabled:opacity-50 transition-all"
            >
              {loading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>Autenticando...</span>
                </>
              ) : (
                <>
                  <LogIn className="h-4 w-4" />
                  <span>Ingresar a la Plataforma</span>
                </>
              )}
            </button>
          </form>
        </div>

        {/* Nota de Seguridad Corporativa */}
        <p className="text-center text-xs text-slate-500">
          Sesiones protegidas con tokens asimétricos RS256 en Cookies HttpOnly SameSite=Strict • Cumplimiento OWASP Top 10
        </p>
      </div>
    </div>
  );
}
