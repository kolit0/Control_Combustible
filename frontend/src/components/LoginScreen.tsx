"use client";

/**
 * Pantalla Corporativa de Inicio de Sesión — Vencatalyst Control de Combustible.
 */

import React, { useState } from "react";
import {
  AlertCircle,
  Building2,
  Eye,
  EyeOff,
  Fuel,
  Loader2,
  Lock,
  LogIn,
  ShieldCheck,
  User,
} from "lucide-react";
import { loginOperatorSession, logoutOperatorSession } from "@/lib/api-client";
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
      setErrorMessage("Por favor ingrese su usuario y contraseña corporativa.");
      return;
    }

    setLoading(true);
    setErrorMessage(null);

    try {
      const profile = await loginOperatorSession(username.trim(), password);

      if (portalType === "ADMIN" && profile.role !== "ADMINISTRADOR") {
        await logoutOperatorSession();
        setErrorMessage(
          "Acceso denegado: Su cuenta no posee privilegios de Administrador. Por favor ingrese por la pestaña de Operador / Chofer."
        );
        return;
      }

      onLoginSuccess(profile);
    } catch (err) {
      if (err instanceof Error) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage(
          "No fue posible validar las credenciales con el servidor central."
        );
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col justify-between bg-[#f4f6f9]">
      {/* Franja Institucional Superior */}
      <div className="h-2 w-full bg-[#E31B23]" />

      <div className="flex flex-1 flex-col items-center justify-center px-4 py-10">
        <div className="w-full max-w-md">
          {/* Tarjeta Corporativa Principal */}
          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl">
            {/* Encabezado con Logo de Vencatalyst */}
            <div className="border-b border-slate-100 bg-white px-8 pt-8 pb-6 text-center">
              <div className="mx-auto mb-4 flex justify-center">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src="/logo-vencatalyst.png"
                  alt="Vencatalyst"
                  className="h-14 w-auto object-contain"
                />
              </div>
              <h1 className="text-xl font-bold tracking-tight text-slate-900">
                Sistema de Control de Combustible
              </h1>
              <p className="mt-1 text-xs font-medium text-slate-500">
                Gestión Corporativa de Inventario y Despacho de Gasoil
              </p>
            </div>

            <div className="p-6 sm:p-8">
              {/* Selector de Módulo de Acceso */}
              <div className="mb-6 grid grid-cols-2 gap-1.5 rounded-xl bg-slate-100 p-1 border border-slate-200">
                <button
                  type="button"
                  onClick={() => {
                    setPortalType("PATIO");
                    setErrorMessage(null);
                  }}
                  className={`flex items-center justify-center gap-2 rounded-lg py-2 text-xs font-semibold transition-all ${
                    portalType === "PATIO"
                      ? "bg-[#E31B23] text-white shadow-sm"
                      : "text-slate-600 hover:text-slate-900"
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
                      ? "bg-[#E31B23] text-white shadow-sm"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  <Building2 className="h-3.5 w-3.5" />
                  Administración
                </button>
              </div>

              <div className="mb-5">
                <h2 className="text-sm font-bold text-slate-800">
                  {portalType === "PATIO"
                    ? "Ingreso al Módulo de Operaciones"
                    : "Ingreso al Panel de Administración"}
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  {portalType === "PATIO"
                    ? "Inicie sesión con su cuenta para registrar ingresos o retiros de gasoil."
                    : "Acceso exclusivo para supervisión de movimientos, evidencias y gestión de usuarios."}
                </p>
              </div>

              <form onSubmit={handleSubmit} className="space-y-4">
                {errorMessage && (
                  <div className="flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs text-red-700">
                    <AlertCircle className="h-4 w-4 shrink-0 text-[#E31B23] mt-0.5" />
                    <span className="leading-relaxed font-medium">{errorMessage}</span>
                  </div>
                )}

                {/* Usuario */}
                <div className="space-y-1.5">
                  <label
                    htmlFor="login-username"
                    className="flex items-center gap-1.5 text-xs font-semibold text-slate-700"
                  >
                    <User className="h-3.5 w-3.5 text-slate-400" />
                    Usuario
                  </label>
                  <input
                    id="login-username"
                    type="text"
                    autoComplete="username"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder={
                      portalType === "PATIO"
                        ? "Ingrese su usuario asignado"
                        : "Ingrese usuario administrador"
                    }
                    disabled={loading}
                    className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 transition focus:border-[#E31B23] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#E31B23]/15 disabled:opacity-50"
                    required
                  />
                </div>

                {/* Contraseña */}
                <div className="space-y-1.5">
                  <label
                    htmlFor="login-password"
                    className="flex items-center gap-1.5 text-xs font-semibold text-slate-700"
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
                      className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2.5 pr-10 text-sm text-slate-900 placeholder-slate-400 transition focus:border-[#E31B23] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#E31B23]/15 disabled:opacity-50"
                      required
                    />
                    <button
                      type="button"
                      tabIndex={-1}
                      onClick={() => setShowPassword((prev) => !prev)}
                      className="absolute inset-y-0 right-0 flex items-center px-3 text-slate-400 hover:text-slate-600"
                    >
                      {showPassword ? (
                        <EyeOff className="h-4 w-4" />
                      ) : (
                        <Eye className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                </div>

                {/* Botón de Ingreso */}
                <button
                  type="submit"
                  disabled={loading}
                  className="mt-2 flex w-full items-center justify-center gap-2 rounded-xl bg-[#E31B23] px-4 py-3 text-sm font-bold text-white shadow-md shadow-[#E31B23]/20 transition-all hover:bg-[#c8102e] focus:outline-none focus:ring-2 focus:ring-[#E31B23]/40 disabled:opacity-50"
                >
                  {loading ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      <span>Verificando credenciales...</span>
                    </>
                  ) : (
                    <>
                      <LogIn className="h-4 w-4" />
                      <span>Iniciar Sesión</span>
                    </>
                  )}
                </button>
              </form>
            </div>

            {/* Pie de Tarjeta */}
            <div className="flex items-center justify-center gap-2 border-t border-slate-100 bg-slate-50 px-6 py-3.5 text-xs text-slate-500">
              <ShieldCheck className="h-4 w-4 text-[#E31B23]" />
              <span>Acceso restringido a personal autorizado de Vencatalyst</span>
            </div>
          </div>
        </div>
      </div>

      {/* Pie de Página Institucional */}
      <footer className="border-t border-slate-200 bg-white py-4 text-center text-xs text-slate-500">
        © {new Date().getFullYear()} Vencatalyst • Sistema Corporativo de Control de Combustible
      </footer>
    </div>
  );
}
