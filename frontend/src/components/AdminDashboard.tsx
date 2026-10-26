"use client";

/**
 * Panel de Administración Corporativa Vencatalyst.
 *
 * Funcionalidades:
 * 1. Supervisión global de todos los movimientos de gasoil registrados, KPIs de inventario
 *    y visor de imágenes de respaldo en alta definición.
 * 2. Gestión integral de usuarios (Crear, Editar nombre/rol/contraseña, Activar/Desactivar y Eliminar).
 */

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Edit3,
  ExternalLink,
  Eye,
  Image as ImageIcon,
  Layers,
  RefreshCw,
  Search,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import {
  createAdminOperator,
  deleteAdminOperator,
  fetchAdminAllTransactions,
  fetchAdminOperators,
  fetchRealtimeVolumetricBalance,
  resolveEvidenceUrl,
  toggleAdminOperatorStatus,
  updateAdminOperator,
} from "@/lib/api-client";
import type {
  FuelTransactionDTO,
  OperatorAccountListItemDTO,
  OperatorType,
  VolumetricBalanceDTO,
} from "@/types/fuel";

interface AdminDashboardProps {
  currentAdminId?: string;
}

export function AdminDashboard({ currentAdminId }: AdminDashboardProps) {
  const [activeTab, setActiveTab] = useState<"TRANSACTIONS" | "USERS">(
    "TRANSACTIONS"
  );

  // Estados de Movimientos y Balance
  const [transactions, setTransactions] = useState<FuelTransactionDTO[]>([]);
  const [balance, setBalance] = useState<VolumetricBalanceDTO | null>(null);
  const [loadingTx, setLoadingTx] = useState(false);
  const [searchFilter, setSearchFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState<string>("");

  // Modal de Evidencia Fotográfica
  const [selectedTx, setSelectedTx] = useState<FuelTransactionDTO | null>(null);
  const [modalImgError, setModalImgError] = useState(false);

  // Estados de Gestión de Usuarios
  const [operators, setOperators] = useState<OperatorAccountListItemDTO[]>([]);
  const [loadingUsers, setLoadingUsers] = useState(false);
  const [userError, setUserError] = useState<string | null>(null);
  const [userSuccess, setUserSuccess] = useState<string | null>(null);

  // Formulario de Nuevo Usuario
  const [newFullName, setNewFullName] = useState("");
  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState<OperatorType>("OPERADOR_INTERNO");
  const [creatingUser, setCreatingUser] = useState(false);

  // Modal de Edición de Usuario
  const [editingUser, setEditingUser] =
    useState<OperatorAccountListItemDTO | null>(null);
  const [editFullName, setEditFullName] = useState("");
  const [editRole, setEditRole] = useState<OperatorType>("OPERADOR_INTERNO");
  const [editPassword, setEditPassword] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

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
      console.error("Error cargando datos administrativos:", err);
    } finally {
      setLoadingTx(false);
      setLoadingUsers(false);
    }
  }, []);

  useEffect(() => {
    void loadAdminData();
  }, [loadAdminData]);

  const handleCreateOperator = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFullName.trim() || !newUsername.trim() || !newPassword) {
      setUserError("Por favor complete todos los campos obligatorios.");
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
        `Usuario @${created.username} (${created.full_name}) registrado exitosamente.`
      );
      setNewFullName("");
      setNewUsername("");
      setNewPassword("");
    } catch (err) {
      setUserError(
        err instanceof Error ? err.message : "Error al registrar el usuario."
      );
    } finally {
      setCreatingUser(false);
    }
  };

  const handleToggleStatus = async (opId: string) => {
    setUserError(null);
    setUserSuccess(null);
    try {
      const updated = await toggleAdminOperatorStatus(opId);
      setOperators((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
      setUserSuccess(
        `Estado de @${updated.username} actualizado a ${updated.is_active ? "Activo" : "Inactivo"}.`
      );
    } catch (err) {
      setUserError(
        err instanceof Error ? err.message : "Error al cambiar el estado."
      );
    }
  };

  const openEditModal = (op: OperatorAccountListItemDTO) => {
    setEditingUser(op);
    setEditFullName(op.full_name);
    setEditRole(op.role);
    setEditPassword("");
    setUserError(null);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingUser) return;
    setSavingEdit(true);
    setUserError(null);
    setUserSuccess(null);
    try {
      const payload: {
        full_name?: string;
        role?: OperatorType;
        password?: string;
      } = {
        full_name: editFullName.trim(),
        role: editRole,
      };
      if (editPassword.trim()) {
        payload.password = editPassword.trim();
      }
      const updated = await updateAdminOperator(editingUser.id, payload);
      setOperators((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
      setUserSuccess(
        `Datos del usuario @${updated.username} actualizados correctamente.`
      );
      setEditingUser(null);
    } catch (err) {
      setUserError(
        err instanceof Error ? err.message : "No se pudo actualizar el usuario."
      );
    } finally {
      setSavingEdit(false);
    }
  };

  const handleDeleteOperator = async (op: OperatorAccountListItemDTO) => {
    if (
      !window.confirm(
        `¿Está seguro que desea eliminar la cuenta de ${op.full_name} (@${op.username})?`
      )
    ) {
      return;
    }
    setUserError(null);
    setUserSuccess(null);
    try {
      await deleteAdminOperator(op.id);
      setOperators((prev) => prev.filter((item) => item.id !== op.id));
      setUserSuccess(`Cuenta @${op.username} eliminada del sistema.`);
    } catch (err) {
      setUserError(
        err instanceof Error ? err.message : "No se pudo eliminar la cuenta."
      );
    }
  };

  const filteredTransactions = transactions.filter((tx) => {
    const matchesSearch =
      tx.operator_name.toLowerCase().includes(searchFilter.toLowerCase()) ||
      (tx.vehicle_plate &&
        tx.vehicle_plate.toLowerCase().includes(searchFilter.toLowerCase())) ||
      (tx.purpose &&
        tx.purpose.toLowerCase().includes(searchFilter.toLowerCase()));
    const matchesType =
      typeFilter === "" || tx.transaction_type === typeFilter;
    return matchesSearch && matchesType;
  });

  const formatRoleBadge = (role: OperatorType) => {
    if (role === "ADMINISTRADOR") {
      return (
        <span className="rounded-full bg-slate-900 px-2.5 py-0.5 text-[10px] font-bold text-white">
          Administrador
        </span>
      );
    }
    if (role === "CHOFER") {
      return (
        <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[10px] font-bold text-amber-800">
          Chofer
        </span>
      );
    }
    return (
      <span className="rounded-full bg-blue-100 px-2.5 py-0.5 text-[10px] font-bold text-blue-800">
        Operador Interno
      </span>
    );
  };

  return (
    <div className="space-y-6">
      {/* Barra de Navegación del Panel Admin */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2 rounded-xl bg-slate-100 p-1 border border-slate-200">
          <button
            type="button"
            onClick={() => setActiveTab("TRANSACTIONS")}
            className={`flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition-all ${
              activeTab === "TRANSACTIONS"
                ? "bg-[#E31B23] text-white shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Layers className="h-4 w-4" />
            Movimientos y Evidencias ({transactions.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("USERS")}
            className={`flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition-all ${
              activeTab === "USERS"
                ? "bg-[#E31B23] text-white shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Users className="h-4 w-4" />
            Gestión de Usuarios ({operators.length})
          </button>
        </div>

        <button
          type="button"
          onClick={() => void loadAdminData()}
          disabled={loadingTx || loadingUsers}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 transition disabled:opacity-50"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${
              loadingTx || loadingUsers ? "animate-spin" : ""
            }`}
          />
          Actualizar Datos
        </button>
      </div>

      {/* ========================================================================= */}
      {/* PESTAÑA 1: SUPERVISIÓN DE MOVIMIENTOS Y EVIDENCIAS                        */}
      {/* ========================================================================= */}
      {activeTab === "TRANSACTIONS" && (
        <div className="space-y-6">
          {/* Resumen Ejecutivo */}
          {balance && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                <span className="text-xs font-semibold text-slate-500">
                  Disponible en Tanque Principal
                </span>
                <div className="mt-1.5 text-2xl font-bold text-slate-900">
                  {balance.last_reported_tank_level_liters.toLocaleString(
                    "es-ES",
                    { minimumFractionDigits: 2 }
                  )}{" "}
                  L
                </div>
                <span className="text-[11px] text-slate-400">
                  Inventario actual calculado
                </span>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                <span className="text-xs font-semibold text-slate-500">
                  Total Ingresos (Cargas)
                </span>
                <div className="mt-1.5 text-2xl font-bold text-emerald-700">
                  +{balance.total_loaded_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
                <span className="text-[11px] text-slate-400">
                  {balance.load_transactions_count} operaciones de carga
                </span>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                <span className="text-xs font-semibold text-slate-500">
                  Total Retiros (Despachos)
                </span>
                <div className="mt-1.5 text-2xl font-bold text-[#E31B23]">
                  -{balance.total_discharged_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
                <span className="text-[11px] text-slate-400">
                  {balance.discharge_transactions_count} operaciones de retiro
                </span>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                <span className="text-xs font-semibold text-slate-500">
                  Total Movimientos Auditados
                </span>
                <div className="mt-1.5 text-2xl font-bold text-slate-900">
                  {balance.total_transactions_count}
                </div>
                <span className="text-[11px] text-slate-400">
                  Con respaldo fotográfico
                </span>
              </div>
            </div>
          )}

          {/* Filtros de Búsqueda */}
          <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between">
            <div className="relative flex-1">
              <Search className="absolute left-3.5 top-2.5 h-4 w-4 text-slate-400" />
              <input
                type="text"
                value={searchFilter}
                onChange={(e) => setSearchFilter(e.target.value)}
                placeholder="Buscar por nombre del responsable, placa del vehículo o motivo..."
                className="w-full rounded-xl border border-slate-300 bg-slate-50 py-2 pl-10 pr-4 text-xs text-slate-900 placeholder-slate-400 focus:border-[#E31B23] focus:bg-white focus:outline-none"
              />
            </div>
            <div className="flex items-center gap-2">
              <select
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
                aria-label="Filtrar por tipo de operación"
                className="rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs font-medium text-slate-700 focus:border-[#E31B23] focus:bg-white focus:outline-none"
              >
                <option value="">Todos los Movimientos</option>
                <option value="CARGA">Solo Ingresos (CARGA)</option>
                <option value="DESCARGA">Solo Retiros (DESCARGA)</option>
              </select>
            </div>
          </div>

          {/* Tabla de Movimientos */}
          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-700">
                <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-3.5">Fecha y Hora</th>
                    <th className="px-4 py-3.5">Operación</th>
                    <th className="px-4 py-3.5">Responsable</th>
                    <th className="px-4 py-3.5">Placa Vehículo</th>
                    <th className="px-4 py-3.5 text-right">Cantidad (L)</th>
                    <th className="px-4 py-3.5 text-right">Nivel Tanque (L)</th>
                    <th className="px-4 py-3.5">Motivo / Destino</th>
                    <th className="px-4 py-3.5 text-center">Respaldo Fotográfico</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredTransactions.length === 0 ? (
                    <tr>
                      <td
                        colSpan={8}
                        className="px-4 py-10 text-center text-slate-400"
                      >
                        No se encontraron registros de movimientos.
                      </td>
                    </tr>
                  ) : (
                    filteredTransactions.map((tx) => (
                      <tr key={tx.id} className="hover:bg-slate-50 transition">
                        <td className="px-4 py-3.5 font-medium text-slate-700 whitespace-nowrap">
                          {new Date(tx.timestamp).toLocaleString("es-ES")}
                        </td>
                        <td className="px-4 py-3.5 whitespace-nowrap">
                          <span
                            className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                              tx.transaction_type === "CARGA"
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-red-100 text-red-800"
                            }`}
                          >
                            {tx.transaction_type}
                          </span>
                        </td>
                        <td className="px-4 py-3.5">
                          <div className="font-bold text-slate-900">
                            {tx.operator_name}
                          </div>
                          <div className="text-[11px] text-slate-500">
                            {tx.operator_type === "CHOFER"
                              ? "Chofer"
                              : "Operador Interno"}
                          </div>
                        </td>
                        <td className="px-4 py-3.5 font-mono">
                          {tx.vehicle_plate ? (
                            <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-bold text-slate-800 border border-slate-200">
                              {tx.vehicle_plate}
                            </span>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                        <td
                          className={`px-4 py-3.5 text-right font-mono font-bold whitespace-nowrap ${
                            tx.transaction_type === "CARGA"
                              ? "text-emerald-700"
                              : "text-[#E31B23]"
                          }`}
                        >
                          {tx.transaction_type === "CARGA" ? "+" : "-"}
                          {tx.volume_liters.toLocaleString("es-ES", {
                            minimumFractionDigits: 2,
                          })}{" "}
                          L
                        </td>
                        <td className="px-4 py-3.5 text-right font-mono font-semibold text-slate-800 whitespace-nowrap">
                          {tx.tank_final_level.toLocaleString("es-ES", {
                            minimumFractionDigits: 2,
                          })}{" "}
                          L
                        </td>
                        <td className="px-4 py-3.5 text-slate-700 max-w-xs truncate">
                          {tx.purpose ?? (
                            <span className="text-slate-400">
                              Ingreso a tanque principal
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3.5 text-center whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => {
                              setModalImgError(false);
                              setSelectedTx(tx);
                            }}
                            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-[#E31B23] hover:border-red-200 hover:bg-red-50 transition"
                          >
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img
                              src={resolveEvidenceUrl(tx.evidence_photo_url)}
                              alt="Miniatura"
                              className="h-6 w-6 rounded object-cover border border-slate-200 bg-white"
                              onError={(e) => {
                                (e.currentTarget as HTMLElement).style.display =
                                  "none";
                              }}
                            />
                            <Eye className="h-3.5 w-3.5" />
                            <span>Ver Imagen</span>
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
      {/* PESTAÑA 2: GESTIÓN DE USUARIOS                                            */}
      {/* ========================================================================= */}
      {activeTab === "USERS" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Formulario de Alta de Usuario */}
          <div className="lg:col-span-5">
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3.5 mb-5">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#E31B23]/10 text-[#E31B23]">
                  <UserPlus className="h-4 w-4" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">
                    Registrar Nuevo Usuario
                  </h3>
                  <p className="text-xs text-slate-500">
                    Crear credenciales para Operadores, Choferes o Administradores
                  </p>
                </div>
              </div>

              {userError && (
                <div className="mb-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-medium text-red-700">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-[#E31B23]" />
                  <span>{userError}</span>
                </div>
              )}

              {userSuccess && (
                <div className="mb-4 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs font-medium text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-600" />
                  <span>{userSuccess}</span>
                </div>
              )}

              <form onSubmit={handleCreateOperator} className="space-y-4">
                <div className="space-y-1.5">
                  <label
                    htmlFor="create-fullname"
                    className="text-xs font-semibold text-slate-700"
                  >
                    Nombre y Apellido *
                  </label>
                  <input
                    id="create-fullname"
                    type="text"
                    value={newFullName}
                    onChange={(e) => setNewFullName(e.target.value)}
                    placeholder="Ej. Manuel Rojas"
                    className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs text-slate-900 focus:border-[#E31B23] focus:bg-white focus:outline-none"
                    required
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="create-username"
                    className="text-xs font-semibold text-slate-700"
                  >
                    Nombre de Usuario *
                  </label>
                  <input
                    id="create-username"
                    type="text"
                    value={newUsername}
                    onChange={(e) => setNewUsername(e.target.value)}
                    placeholder="Ej. mrojas"
                    className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs text-slate-900 font-mono focus:border-[#E31B23] focus:bg-white focus:outline-none"
                    required
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="create-password"
                    className="text-xs font-semibold text-slate-700"
                  >
                    Contraseña de Acceso *
                  </label>
                  <input
                    id="create-password"
                    type="password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Mínimo 8 caracteres"
                    className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs text-slate-900 focus:border-[#E31B23] focus:bg-white focus:outline-none"
                    required
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="create-role"
                    className="text-xs font-semibold text-slate-700"
                  >
                    Rol en el Sistema *
                  </label>
                  <select
                    id="create-role"
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value as OperatorType)}
                    className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs text-slate-900 focus:border-[#E31B23] focus:bg-white focus:outline-none"
                  >
                    <option value="OPERADOR_INTERNO">
                      Operador Interno (Gestión de Tanques)
                    </option>
                    <option value="CHOFER">
                      Chofer (Transporte / Despacho con Placa)
                    </option>
                    <option value="ADMINISTRADOR">
                      Administrador (Control Total)
                    </option>
                  </select>
                </div>

                <button
                  type="submit"
                  disabled={creatingUser}
                  className="w-full flex items-center justify-center gap-2 rounded-xl bg-[#E31B23] px-4 py-2.5 text-xs font-bold text-white shadow-md shadow-[#E31B23]/20 hover:bg-[#c8102e] disabled:opacity-50 transition"
                >
                  <UserPlus className="h-4 w-4" />
                  {creatingUser ? "Guardando Usuario..." : "Crear Usuario"}
                </button>
              </form>
            </div>
          </div>

          {/* Tabla de Usuarios Registrados */}
          <div className="lg:col-span-7">
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
              <div className="flex items-center justify-between border-b border-slate-100 pb-3.5">
                <div className="flex items-center gap-2">
                  <Users className="h-5 w-5 text-[#E31B23]" />
                  <h3 className="text-base font-bold text-slate-900">
                    Directorio de Usuarios
                  </h3>
                </div>
                <span className="rounded-full bg-slate-100 px-3 py-0.5 text-xs font-semibold text-slate-700">
                  {operators.length} cuentas registradas
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs text-slate-700">
                  <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-3 py-3">Nombre / Usuario</th>
                      <th className="px-3 py-3">Rol</th>
                      <th className="px-3 py-3">Estado</th>
                      <th className="px-3 py-3">Fecha Alta</th>
                      <th className="px-3 py-3 text-right">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {operators.map((op) => {
                      const isSelf = currentAdminId === op.id;
                      return (
                        <tr key={op.id} className="hover:bg-slate-50">
                          <td className="px-3 py-3">
                            <div className="font-bold text-slate-900">
                              {op.full_name}
                            </div>
                            <div className="font-mono text-[11px] text-slate-500">
                              @{op.username}
                            </div>
                          </td>
                          <td className="px-3 py-3">
                            {formatRoleBadge(op.role)}
                          </td>
                          <td className="px-3 py-3">
                            <span
                              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                                op.is_active
                                  ? "bg-emerald-100 text-emerald-800"
                                  : "bg-red-100 text-red-800"
                              }`}
                            >
                              <span
                                className={`h-1.5 w-1.5 rounded-full ${
                                  op.is_active ? "bg-emerald-600" : "bg-red-600"
                                }`}
                              />
                              {op.is_active ? "Activo" : "Inactivo"}
                            </span>
                          </td>
                          <td className="px-3 py-3 text-[11px] text-slate-500">
                            {new Date(op.created_at).toLocaleDateString("es-ES")}
                          </td>
                          <td className="px-3 py-3 text-right">
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => openEditModal(op)}
                                title="Editar usuario o cambiar contraseña"
                                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 transition"
                              >
                                <Edit3 className="h-3.5 w-3.5" />
                                Editar
                              </button>
                              {!isSelf && (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => handleToggleStatus(op.id)}
                                    className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                                      op.is_active
                                        ? "border border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100"
                                        : "border border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                                    }`}
                                  >
                                    {op.is_active ? "Desactivar" : "Activar"}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleDeleteOperator(op)}
                                    title="Eliminar usuario"
                                    className="rounded-lg border border-red-200 bg-red-50 p-1 text-red-600 hover:bg-red-100 transition"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL DE EDICIÓN DE USUARIO                                               */}
      {/* ========================================================================= */}
      {editingUser && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-bold text-slate-900">
                Editar Usuario @{editingUser.username}
              </h3>
              <button
                type="button"
                onClick={() => setEditingUser(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleSaveEdit} className="space-y-4">
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700">
                  Nombre y Apellido
                </label>
                <input
                  type="text"
                  value={editFullName}
                  onChange={(e) => setEditFullName(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs text-slate-900 focus:border-[#E31B23] focus:bg-white focus:outline-none"
                  required
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700">
                  Rol Asignado
                </label>
                <select
                  value={editRole}
                  onChange={(e) => setEditRole(e.target.value as OperatorType)}
                  disabled={currentAdminId === editingUser.id}
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs text-slate-900 focus:border-[#E31B23] focus:bg-white focus:outline-none disabled:opacity-50"
                >
                  <option value="OPERADOR_INTERNO">Operador Interno</option>
                  <option value="CHOFER">Chofer</option>
                  <option value="ADMINISTRADOR">Administrador</option>
                </select>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700">
                  Nueva Contraseña (dejar en blanco para conservar la actual)
                </label>
                <input
                  type="password"
                  value={editPassword}
                  onChange={(e) => setEditPassword(e.target.value)}
                  placeholder="Mínimo 8 caracteres si desea cambiarla"
                  className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs text-slate-900 focus:border-[#E31B23] focus:bg-white focus:outline-none"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditingUser(null)}
                  className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="rounded-xl bg-[#E31B23] px-4 py-2 text-xs font-bold text-white hover:bg-[#c8102e] disabled:opacity-50"
                >
                  {savingEdit ? "Guardando..." : "Guardar Cambios"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL DE VISUALIZACIÓN DE IMAGEN DE RESPALDO                              */}
      {/* ========================================================================= */}
      {selectedTx && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm">
          <div className="relative max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <ImageIcon className="h-5 w-5 text-[#E31B23]" />
                <h3 className="text-base font-bold text-slate-900">
                  Evidencia Fotográfica • Operación de {selectedTx.transaction_type}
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

            <div className="relative flex min-h-[280px] items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-50 p-3">
              {!modalImgError ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={resolveEvidenceUrl(selectedTx.evidence_photo_url)}
                  alt={`Evidencia ${selectedTx.id}`}
                  onError={() => setModalImgError(true)}
                  className="max-h-[440px] w-auto max-w-full object-contain rounded-lg shadow-sm"
                />
              ) : (
                <div className="text-center p-6 space-y-2">
                  <ImageIcon className="mx-auto h-10 w-10 text-slate-300" />
                  <p className="text-xs font-semibold text-slate-600">
                    No se pudo cargar el archivo de imagen para este registro.
                  </p>
                </div>
              )}
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
              <div className="rounded-xl bg-slate-50 p-3 border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-500 uppercase">
                  Cantidad
                </span>
                <div className="font-mono font-bold text-slate-900 mt-0.5">
                  {selectedTx.volume_liters.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3 border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-500 uppercase">
                  Nivel Tanque
                </span>
                <div className="font-mono font-bold text-slate-900 mt-0.5">
                  {selectedTx.tank_final_level.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3 border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-500 uppercase">
                  Responsable
                </span>
                <div className="font-bold text-slate-900 truncate mt-0.5">
                  {selectedTx.operator_name}
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3 border border-slate-200">
                <span className="text-[10px] font-semibold text-slate-500 uppercase">
                  Placa / Fecha
                </span>
                <div className="font-semibold text-slate-800 truncate mt-0.5">
                  {selectedTx.vehicle_plate ??
                    new Date(selectedTx.timestamp).toLocaleDateString("es-ES")}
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
                Ver imagen en tamaño original
              </a>
              <button
                type="button"
                onClick={() => setSelectedTx(null)}
                className="rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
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
