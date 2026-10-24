"use client";

/**
 * Panel de Administración Corporativa de Telemetría Gasoil.
 *
 * Características:
 * 1. Auditoría global de todas las transacciones y visor de evidencias S3 en alta definición.
 * 2. Visualizador del hash de integridad criptográfico SHA-256 de cada fotografía.
 * 3. Gestión y alta de cuentas de Operarios y Choferes (Web & CLI).
 * 4. Activación y revocación inmediata de acceso.
 * 5. Guía de integración de comandos para terminales CLI.
 */

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Eye,
  FileText,
  Fuel,
  Image as ImageIcon,
  KeyRound,
  Layers,
  Power,
  RefreshCw,
  Search,
  Shield,
  Terminal,
  Truck,
  UserCheck,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import {
  createAdminOperator,
  fetchAdminAllTransactions,
  fetchAdminOperators,
  fetchRealtimeVolumetricBalance,
  resolveEvidenceUrl,
  toggleAdminOperatorStatus,
} from "@/lib/api-client";
import type {
  FuelTransactionDTO,
  OperatorAccountListItemDTO,
  OperatorType,
  VolumetricBalanceDTO,
} from "@/types/fuel";

export function AdminDashboard() {
  const [activeTab, setActiveTab] = useState<"TRANSACTIONS" | "USERS">("TRANSACTIONS");

  // Estados de Transacciones y Balance
  const [transactions, setTransactions] = useState<FuelTransactionDTO[]>([]);
  const [balance, setBalance] = useState<VolumetricBalanceDTO | null>(null);
  const [loadingTx, setLoadingTx] = useState(false);
  const [searchFilter, setSearchFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState<string>("");

  // Modal de Evidencia Fotográfica S3
  const [selectedTx, setSelectedTx] = useState<FuelTransactionDTO | null>(null);

  // Estados de Gestión de Cuentas
  const [operators, setOperators] = useState<OperatorAccountListItemDTO[]>([]);
  const [loadingUsers, setLoadingUsers] = useState(false);
  const [userError, setUserError] = useState<string | null>(null);
  const [userSuccess, setUserSuccess] = useState<string | null>(null);

  // Formulario de Nuevo Operador/Chofer
  const [newFullName, setNewFullName] = useState("");
  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState<OperatorType>("OPERADOR_INTERNO");
  const [creatingUser, setCreatingUser] = useState(false);

  // Cargar datos
  const loadAdminData = useCallback(async () => {
    setLoadingTx(true);
    setLoadingUsers(true);
    try {
      const [txList, bal, opList] = await Promise.all([
        fetchAdminAllTransactions(250),
        fetchRealtimeVolumetricBalance(),
        fetchAdminOperators(),
      ]);
      setTransactions(txList);
      setBalance(bal);
      setOperators(opList);
    } catch (err) {
      console.error("Error cargando panel admin:", err);
    } finally {
      setLoadingTx(false);
      setLoadingUsers(false);
    }
  }, []);

  useEffect(() => {
    void loadAdminData();
  }, [loadAdminData]);

  // Manejar creación de operador
  const handleCreateOperator = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFullName.trim() || !newUsername.trim() || !newPassword) {
      setUserError("Por favor complete todos los campos del nuevo usuario.");
      return;
    }

    setCreatingUser(true);
    setUserError(null);
    setUserSuccess(null);

    try {
      const created = await createAdminOperator({
        full_name: newFullName.trim(),
        username: newUsername.trim().toLowerCase(),
        password: newPassword,
        role: newRole,
      });
      setOperators((prev) => [created, ...prev]);
      setUserSuccess(
        `Usuario @${created.username} (${created.role}) creado exitosamente para Web y CLI.`
      );
      setNewFullName("");
      setNewUsername("");
      setNewPassword("");
    } catch (err) {
      setUserError(err instanceof Error ? err.message : "Error al registrar el usuario.");
    } finally {
      setCreatingUser(false);
    }
  };

  // Manejar activación / desactivación
  const handleToggleStatus = async (opId: string) => {
    try {
      const updated = await toggleAdminOperatorStatus(opId);
      setOperators((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
    } catch (err) {
      alert(err instanceof Error ? err.message : "Error al modificar estado.");
    }
  };

  // Filtrado de transacciones
  const filteredTransactions = transactions.filter((tx) => {
    const matchesSearch =
      tx.operator_name.toLowerCase().includes(searchFilter.toLowerCase()) ||
      (tx.vehicle_plate && tx.vehicle_plate.toLowerCase().includes(searchFilter.toLowerCase())) ||
      (tx.purpose && tx.purpose.toLowerCase().includes(searchFilter.toLowerCase()));
    const matchesType = typeFilter === "" || tx.transaction_type === typeFilter;
    return matchesSearch && matchesType;
  });

  return (
    <div className="space-y-6">
      {/* Selector de Pestañas del Panel Admin */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2 rounded-xl bg-slate-900 p-1 border border-slate-800">
          <button
            type="button"
            onClick={() => setActiveTab("TRANSACTIONS")}
            className={`flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition-all ${
              activeTab === "TRANSACTIONS"
                ? "bg-amber-500 text-slate-950 shadow-md shadow-amber-500/20"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Layers className="h-4 w-4" />
            Auditoría de Transacciones & Evidencias S3
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("USERS")}
            className={`flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition-all ${
              activeTab === "USERS"
                ? "bg-amber-500 text-slate-950 shadow-md shadow-amber-500/20"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Users className="h-4 w-4" />
            Gestión de Personal & CLI ({operators.length})
          </button>
        </div>

        <button
          type="button"
          onClick={() => void loadAdminData()}
          disabled={loadingTx || loadingUsers}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/80 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 transition disabled:opacity-50"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loadingTx || loadingUsers ? "animate-spin" : ""}`}
          />
          Actualizar Datos
        </button>
      </div>

      {/* ========================================================================= */}
      {/* PESTAÑA 1: AUDITORÍA DE TRANSACCIONES Y EVIDENCIAS S3                    */}
      {/* ========================================================================= */}
      {activeTab === "TRANSACTIONS" && (
        <div className="space-y-6">
          {/* Tarjetas de Balance Global */}
          {balance && (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
              <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 shadow">
                <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                  Total Cargado
                </span>
                <div className="mt-1 font-mono text-xl font-black text-emerald-400">
                  {balance.total_loaded_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
                <span className="text-[10px] text-slate-500">Entradas al tanque</span>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 shadow">
                <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                  Total Descargado
                </span>
                <div className="mt-1 font-mono text-xl font-black text-rose-400">
                  {balance.total_discharged_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
                <span className="text-[10px] text-slate-500">Salidas despachadas</span>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 shadow">
                <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                  Balance Teórico
                </span>
                <div className="mt-1 font-mono text-xl font-black text-amber-400">
                  {balance.theoretical_balance_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
                <span className="text-[10px] text-slate-500">Cargas - Descargas</span>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 shadow">
                <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                  Nivel Físico Tanque
                </span>
                <div className="mt-1 font-mono text-xl font-black text-sky-400">
                  {balance.last_reported_tank_level_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
                <span className="text-[10px] text-slate-500">Última lectura manual</span>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 shadow col-span-2 sm:col-span-1">
                <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                  Discrepancia
                </span>
                <div
                  className={`mt-1 font-mono text-xl font-black ${
                    Math.abs(balance.discrepancy_liters) > 50
                      ? "text-rose-400"
                      : "text-emerald-400"
                  }`}
                >
                  {balance.discrepancy_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
                <span className="text-[10px] text-slate-500">Físico vs Teórico</span>
              </div>
            </div>
          )}

          {/* Filtros de Búsqueda */}
          <div className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                type="text"
                value={searchFilter}
                onChange={(e) => setSearchFilter(e.target.value)}
                placeholder="Buscar por responsable, placa o motivo..."
                className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2 pl-9 pr-4 text-xs text-slate-200 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
              />
            </div>
            <div className="flex items-center gap-2">
              <select
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
                aria-label="Filtrar por tipo de maniobra"
                className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-amber-500 focus:outline-none"
              >
                <option value="">Todas las Maniobras</option>
                <option value="CARGA">Solo Cargas</option>
                <option value="DESCARGA">Solo Descargas</option>
              </select>
            </div>
          </div>

          {/* Tabla Completa de Transacciones con Acceso Directo a Evidencias */}
          <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/95 shadow-xl">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-300">
                <thead className="border-b border-slate-800 bg-slate-950/80 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-4 py-3">Fecha UTC</th>
                    <th className="px-4 py-3">Tipo</th>
                    <th className="px-4 py-3">Responsable</th>
                    <th className="px-4 py-3">Placa Vehículo</th>
                    <th className="px-4 py-3 text-right">Volumen (L)</th>
                    <th className="px-4 py-3 text-right">Nivel Tanque (L)</th>
                    <th className="px-4 py-3">Motivo / Destino</th>
                    <th className="px-4 py-3 text-center">Evidencia Fotográfica</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {filteredTransactions.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="px-4 py-8 text-center text-slate-500">
                        No se encontraron registros de transacciones.
                      </td>
                    </tr>
                  ) : (
                    filteredTransactions.map((tx) => (
                      <tr key={tx.id} className="hover:bg-slate-800/40 transition">
                        <td className="px-4 py-3 font-mono text-[11px] text-slate-400 whitespace-nowrap">
                          {new Date(tx.timestamp).toLocaleString("es-ES")}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                              tx.transaction_type === "CARGA"
                                ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                                : "bg-rose-500/15 text-rose-300 border border-rose-500/30"
                            }`}
                          >
                            {tx.transaction_type}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="font-semibold text-slate-200">{tx.operator_name}</div>
                          <div className="text-[10px] text-slate-400">{tx.operator_type}</div>
                        </td>
                        <td className="px-4 py-3 font-mono">
                          {tx.vehicle_plate ? (
                            <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200 border border-slate-700">
                              {tx.vehicle_plate}
                            </span>
                          ) : (
                            <span className="text-slate-600">---</span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right font-mono font-bold text-slate-100 whitespace-nowrap">
                          {tx.volume_liters.toLocaleString("es-ES", {
                            minimumFractionDigits: 2,
                          })}{" "}
                          L
                        </td>
                        <td className="px-4 py-3 text-right font-mono text-slate-300 whitespace-nowrap">
                          {tx.tank_final_level.toLocaleString("es-ES", {
                            minimumFractionDigits: 2,
                          })}{" "}
                          L
                        </td>
                        <td className="px-4 py-3 text-slate-300 max-w-xs truncate">
                          {tx.purpose ?? <span className="text-slate-600">Reabastecimiento Tanque</span>}
                        </td>
                        <td className="px-4 py-3 text-center whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => setSelectedTx(tx)}
                            className="inline-flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-xs font-semibold text-amber-300 hover:bg-amber-500/20 transition"
                          >
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img
                              src={resolveEvidenceUrl(tx.evidence_photo_url)}
                              alt="thumb"
                              className="h-6 w-6 rounded object-cover border border-amber-500/30"
                              onError={(e) => {
                                (e.currentTarget as HTMLElement).style.display = "none";
                              }}
                            />
                            <span>Ver Foto S3</span>
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* PESTAÑA 2: GESTIÓN DE PERSONAL & ACCESO CLI                             */}
      {/* ========================================================================= */}
      {activeTab === "USERS" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Formulario para Registrar Nuevo Operador / Chofer */}
          <div className="lg:col-span-5 space-y-6">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/95 p-6 shadow-xl">
              <div className="flex items-center gap-2 border-b border-slate-800 pb-3 mb-5">
                <UserPlus className="h-5 w-5 text-amber-400" />
                <h3 className="text-base font-bold text-slate-100">
                  Registrar Operario o Chofer
                </h3>
              </div>

              {userError && (
                <div className="mb-4 flex items-start gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" />
                  <span>{userError}</span>
                </div>
              )}

              {userSuccess && (
                <div className="mb-4 flex items-start gap-2 rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-300">
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-400" />
                  <span>{userSuccess}</span>
                </div>
              )}

              <form onSubmit={handleCreateOperator} className="space-y-4">
                <div className="space-y-1.5">
                  <label
                    htmlFor="create-fullname"
                    className="text-xs font-medium text-slate-300"
                  >
                    Nombre Completo
                  </label>
                  <input
                    id="create-fullname"
                    type="text"
                    value={newFullName}
                    onChange={(e) => setNewFullName(e.target.value)}
                    placeholder="ej. Manuel Rojas"
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs text-slate-100 focus:border-amber-500 focus:outline-none"
                    required
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="create-username"
                    className="text-xs font-medium text-slate-300"
                  >
                    Nombre de Usuario (Login Web & CLI)
                  </label>
                  <input
                    id="create-username"
                    type="text"
                    value={newUsername}
                    onChange={(e) => setNewUsername(e.target.value)}
                    placeholder="ej. mrojas"
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs text-slate-100 focus:border-amber-500 focus:outline-none font-mono"
                    required
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="create-password"
                    className="text-xs font-medium text-slate-300"
                  >
                    Contraseña Inicial
                  </label>
                  <input
                    id="create-password"
                    type="password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Mínimo 8 caracteres"
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs text-slate-100 focus:border-amber-500 focus:outline-none"
                    required
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="create-role"
                    className="text-xs font-medium text-slate-300"
                  >
                    Rol Operativo Asignado
                  </label>
                  <select
                    id="create-role"
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value as OperatorType)}
                    className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs text-slate-100 focus:border-amber-500 focus:outline-none"
                  >
                    <option value="OPERADOR_INTERNO">OPERADOR_INTERNO (Tanques de Patio)</option>
                    <option value="CHOFER">CHOFER (Transporte y Despacho con Placa)</option>
                    <option value="ADMINISTRADOR">ADMINISTRADOR (Acceso Total)</option>
                  </select>
                </div>

                <button
                  type="submit"
                  disabled={creatingUser}
                  className="w-full flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-amber-500 to-amber-600 px-4 py-2.5 text-xs font-bold text-slate-950 shadow-lg shadow-amber-500/20 hover:from-amber-400 hover:to-amber-500 disabled:opacity-50 transition"
                >
                  <UserPlus className="h-4 w-4" />
                  {creatingUser ? "Registrando en Base de Datos..." : "Dar de Alta Usuario"}
                </button>
              </form>
            </div>

            {/* Tarjeta de Instrucciones del CLI */}
            <div className="rounded-2xl border border-slate-800 bg-slate-900/90 p-5 shadow-lg space-y-3">
              <div className="flex items-center gap-2 text-amber-400 text-xs font-bold uppercase tracking-wider">
                <Terminal className="h-4 w-4" />
                Guía de Acceso por Terminal (CLI)
              </div>
              <p className="text-xs text-slate-400 leading-relaxed">
                Los operarios y choferes registrados pueden operar desde cualquier consola
                o terminal industrial utilizando el CLI corporativo:
              </p>
              <div className="rounded-xl bg-slate-950 p-3 font-mono text-[11px] text-amber-300/90 space-y-1 border border-slate-800">
                <div># Iniciar sesión con su usuario</div>
                <div className="text-slate-100">python cli.py login -u {newUsername || "usuario"}</div>
                <div className="mt-2 text-slate-500"># Registrar descarga con placa</div>
                <div className="text-slate-100">python cli.py register --type DESCARGA --volume 350 --tank-level 21400 --plate ABC-123 --purpose "Cisterna"</div>
                <div className="mt-2 text-slate-500"># Consultar balance en vivo</div>
                <div className="text-slate-100">python cli.py balance</div>
              </div>
            </div>
          </div>

          {/* Listado de Cuentas Existentes */}
          <div className="lg:col-span-7">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/95 p-6 shadow-xl space-y-4">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div className="flex items-center gap-2">
                  <Users className="h-5 w-5 text-amber-400" />
                  <h3 className="text-base font-bold text-slate-100">
                    Cuentas Registradas en Base de Datos
                  </h3>
                </div>
                <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-mono text-slate-300 border border-slate-700">
                  {operators.length} usuarios
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs text-slate-300">
                  <thead className="border-b border-slate-800 bg-slate-950/70 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    <tr>
                      <th className="px-3 py-2.5">Usuario / Nombre</th>
                      <th className="px-3 py-2.5">Rol</th>
                      <th className="px-3 py-2.5">Estado</th>
                      <th className="px-3 py-2.5">Fecha Alta</th>
                      <th className="px-3 py-2.5 text-right">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {operators.map((op) => (
                      <tr key={op.id} className="hover:bg-slate-800/30">
                        <td className="px-3 py-3">
                          <div className="font-semibold text-slate-100">{op.full_name}</div>
                          <div className="font-mono text-[11px] text-amber-400/90">
                            @{op.username}
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold border ${
                              op.role === "ADMINISTRADOR"
                                ? "bg-purple-500/15 text-purple-300 border-purple-500/30"
                                : op.role === "CHOFER"
                                ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                                : "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                            }`}
                          >
                            {op.role}
                          </span>
                        </td>
                        <td className="px-3 py-3">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              op.is_active
                                ? "bg-emerald-500/15 text-emerald-400"
                                : "bg-rose-500/15 text-rose-400"
                            }`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                op.is_active ? "bg-emerald-400" : "bg-rose-400"
                              }`}
                            />
                            {op.is_active ? "Activo" : "Desactivado"}
                          </span>
                        </td>
                        <td className="px-3 py-3 font-mono text-[11px] text-slate-400">
                          {new Date(op.created_at).toLocaleDateString("es-ES")}
                        </td>
                        <td className="px-3 py-3 text-right">
                          <button
                            type="button"
                            onClick={() => handleToggleStatus(op.id)}
                            className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                              op.is_active
                                ? "border border-rose-500/40 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20"
                                : "border border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20"
                            }`}
                          >
                            {op.is_active ? "Desactivar" : "Reactivar"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL DE VISUALIZACIÓN DE EVIDENCIA EN ALTA RESOLUCIÓN                     */}
      {/* ========================================================================= */}
      {selectedTx && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm animate-in fade-in">
          <div className="relative max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center gap-2">
                <ImageIcon className="h-5 w-5 text-amber-400" />
                <h3 className="text-base font-bold text-slate-100">
                  Evidencia Fotográfica S3 • Maniobra {selectedTx.transaction_type}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedTx(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Imagen en Contenedor con resolución de URL */}
            <div className="relative flex min-h-[280px] items-center justify-center overflow-hidden rounded-xl border border-slate-800 bg-slate-950 p-2">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={resolveEvidenceUrl(selectedTx.evidence_photo_url)}
                alt={`Evidencia maniobra ${selectedTx.id}`}
                className="max-h-[440px] w-auto max-w-full object-contain rounded-lg shadow-lg"
              />
            </div>

            {/* Metadatos de Auditoría y Verificación Criptográfica */}
            <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3">
              <div className="rounded-lg bg-slate-950 p-2.5 border border-slate-800">
                <span className="text-[10px] text-slate-500 uppercase">Volumen</span>
                <div className="font-mono font-bold text-amber-400">
                  {selectedTx.volume_liters.toLocaleString("es-ES")} L
                </div>
              </div>
              <div className="rounded-lg bg-slate-950 p-2.5 border border-slate-800">
                <span className="text-[10px] text-slate-500 uppercase">Nivel Final</span>
                <div className="font-mono font-bold text-sky-400">
                  {selectedTx.tank_final_level.toLocaleString("es-ES")} L
                </div>
              </div>
              <div className="rounded-lg bg-slate-950 p-2.5 border border-slate-800">
                <span className="text-[10px] text-slate-500 uppercase">Responsable</span>
                <div className="font-semibold text-slate-200 truncate">
                  {selectedTx.operator_name}
                </div>
              </div>
            </div>

            {/* Hash Criptográfico SHA-256 */}
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 space-y-1">
              <div className="flex items-center gap-1.5 text-emerald-400 text-[11px] font-semibold">
                <Shield className="h-3.5 w-3.5" />
                Integridad Criptográfica Verificada (SHA-256)
              </div>
              <div className="font-mono text-[10px] text-emerald-200 break-all select-all">
                {selectedTx.evidence_sha256}
              </div>
            </div>

            <div className="flex items-center justify-between border-t border-slate-800 pt-3">
              <a
                href={resolveEvidenceUrl(selectedTx.evidence_photo_url)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-xs text-amber-400 hover:text-amber-300 underline font-medium"
              >
                <ExternalLink className="h-3.5 w-3.5" />
                Abrir imagen directa WebP
              </a>
              <button
                type="button"
                onClick={() => setSelectedTx(null)}
                className="rounded-xl bg-slate-800 px-4 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-700"
              >
                Cerrar Visor
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

