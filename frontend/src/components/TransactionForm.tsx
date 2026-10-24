"use client";

/**
 * Formulario Reactivo de Captura de Telemetría y Evidencia Fotográfica (Fase 3).
 *
 * Características obligatorias implementadas:
 * 1. `react-hook-form` + `zodResolver(fuelTransactionFormSchema)`.
 * 2. Renderizado condicional estricto en el DOM:
 *    - El campo "Placa del camión" (`vehicle_plate`) SOLO existe en el DOM si `operator_type === 'CHOFER'`.
 *    - El campo "Motivo de uso" (`purpose`) SOLO existe en el DOM si `transaction_type === 'DESCARGA'`.
 * 3. Cámara nativa trasera: `<input type="file" accept="image/*" capture="environment">`.
 * 4. Compresión Edge WebP (< 500KB) mediante `<canvas>` antes de guardar en IndexedDB o enviar al API.
 */

import React, { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  Calculator,
  Camera,
  CheckCircle2,
  CloudOff,
  FileCheck2,
  Fuel,
  Loader2,
  Send,
  Truck,
  UserCheck,
} from "lucide-react";
import {
  fuelTransactionFormSchema,
  type FuelTransactionFormValues,
} from "@/schemas/transaction.schema";
import {
  compressEvidenceToWebpEdge,
  type EdgeCompressedImage,
} from "@/lib/image-compression";
import { submitFuelTransactionMultipart } from "@/lib/api-client";
import { enqueueOfflineTransaction } from "@/lib/sync-engine";
import { offlineDb } from "@/lib/db";
import { generateUuidV7 } from "@/lib/uuid7";
import type { OperatorType } from "@/types/fuel";

interface TransactionFormProps {
  isOnline: boolean;
  onTransactionSaved: () => void;
  defaultOperatorName?: string;
  defaultOperatorType?: OperatorType;
  currentTankLevel?: number;
}

export function TransactionForm({
  isOnline,
  onTransactionSaved,
  defaultOperatorName,
  defaultOperatorType,
  currentTankLevel = 0,
}: TransactionFormProps) {
  const [compressedImage, setCompressedImage] =
    useState<EdgeCompressedImage | null>(null);
  const [compressing, setCompressing] = useState(false);
  const [imageError, setImageError] = useState<string | null>(null);
  const [submitBanner, setSubmitBanner] = useState<{
    type: "success" | "offline" | "error";
    text: string;
  } | null>(null);

  const {
    register,
    handleSubmit,
    watch,
    setValue,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FuelTransactionFormValues>({
    resolver: zodResolver(fuelTransactionFormSchema),
    defaultValues: {
      transaction_type: "DESCARGA",
      operator_type: "OPERADOR_INTERNO",
      operator_name: "",
      vehicle_plate: "",
      volume_liters: undefined,
      purpose: "",
      tank_final_level: undefined,
    },
  });

  // Asignar el operador autenticado por defecto si se provee
  useEffect(() => {
    if (defaultOperatorName) {
      setValue("operator_name", defaultOperatorName);
    }
    if (defaultOperatorType) {
      const opRole =
        defaultOperatorType === "CHOFER" ? "CHOFER" : "OPERADOR_INTERNO";
      setValue("operator_type", opRole);
    }
  }, [defaultOperatorName, defaultOperatorType, setValue]);

  const watchedTransactionType = watch("transaction_type");
  const watchedOperatorType = watch("operator_type");
  const watchedVolume = watch("volume_liters");
  const baseLevel = currentTankLevel ?? 0;

  // Cálculo automático del nivel final del tanque: Suma en CARGA, Resta en DESCARGA
  const calculatedTankLevel = React.useMemo(() => {
    const vol = Number(watchedVolume) || 0;
    if (watchedTransactionType === "CARGA") {
      return Number((baseLevel + vol).toFixed(2));
    } else {
      return Number(Math.max(0, baseLevel - vol).toFixed(2));
    }
  }, [baseLevel, watchedVolume, watchedTransactionType]);

  useEffect(() => {
    setValue("tank_final_level", calculatedTankLevel, { shouldValidate: true });
  }, [calculatedTankLevel, setValue]);

  // Limpiar `vehicle_plate` cuando se desmonta del DOM (`operator_type !== 'CHOFER'`)
  useEffect(() => {
    if (watchedOperatorType !== "CHOFER") {
      setValue("vehicle_plate", "", { shouldValidate: false });
    }
  }, [watchedOperatorType, setValue]);

  // Limpiar `purpose` cuando se desmonta del DOM (`transaction_type !== 'DESCARGA'`)
  useEffect(() => {
    if (watchedTransactionType !== "DESCARGA") {
      setValue("purpose", "", { shouldValidate: false });
    }
  }, [watchedTransactionType, setValue]);

  const handlePhotoChange = async (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    const file = event.target.files?.[0];
    if (!file) return;

    setCompressing(true);
    setImageError(null);
    try {
      const processed = await compressEvidenceToWebpEdge(file);
      setCompressedImage(processed);
    } catch (err) {
      setCompressedImage(null);
      setImageError(
        err instanceof Error
          ? err.message
          : "No se pudo comprimir la evidencia fotográfica a WebP."
      );
    } finally {
      setCompressing(false);
    }
  };

  const onSubmit = async (values: FuelTransactionFormValues) => {
    setSubmitBanner(null);

    if (!compressedImage) {
      setImageError(
        "Debe capturar o seleccionar una fotografía de evidencia (medidor/tanque)."
      );
      return;
    }

    const idempotencyKey = generateUuidV7();
    const traceId = generateUuidV7();
    const nowIso = new Date().toISOString();

    const normalizedPlate =
      values.operator_type === "CHOFER" && values.vehicle_plate
        ? values.vehicle_plate.trim().toUpperCase()
        : null;

    const normalizedPurpose =
      values.transaction_type === "DESCARGA" && values.purpose
        ? values.purpose.trim()
        : null;

    const effectiveOnline = isOnline;

    // Si estamos Offline en patio, persistimos directamente en IndexedDB (`sync_queue`)
    if (!effectiveOnline) {
      await enqueueOfflineTransaction({
        idempotency_key: idempotencyKey,
        trace_id: traceId,
        created_at_iso: nowIso,
        transaction_type: values.transaction_type,
        operator_type: values.operator_type,
        operator_name: values.operator_name.trim(),
        vehicle_plate: normalizedPlate,
        volume_liters: Number(values.volume_liters),
        purpose: normalizedPurpose,
        tank_final_level: Number(values.tank_final_level),
        evidence_webp_blob: compressedImage.webpBlob,
        evidence_size_bytes: compressedImage.compressedSizeBytes,
        evidence_sha256_preview: compressedImage.sha256Hex,
      });

      setSubmitBanner({
        type: "offline",
        text: `Guardado en IndexedDB (sync_queue) con clave ${idempotencyKey.slice(0, 12)}... Se sincronizará automáticamente al recuperar señal.`,
      });
      reset({
        transaction_type: values.transaction_type,
        operator_type: values.operator_type,
        operator_name: "",
        vehicle_plate: "",
        volume_liters: undefined,
        purpose: "",
        tank_final_level: values.tank_final_level,
      });
      setCompressedImage(null);
      onTransactionSaved();
      return;
    }

    // Modo Online: enviamos al Backend; si la red cae en pleno vuelo, hacemos fallback a IndexedDB
    try {
      const created = await submitFuelTransactionMultipart({
        idempotency_key: idempotencyKey,
        trace_id: traceId,
        transaction_type: values.transaction_type,
        operator_type: values.operator_type,
        operator_name: values.operator_name.trim(),
        vehicle_plate: normalizedPlate,
        volume_liters: Number(values.volume_liters),
        purpose: normalizedPurpose,
        tank_final_level: Number(values.tank_final_level),
        client_timestamp: nowIso,
        evidence_webp_blob: compressedImage.webpBlob,
      });

      await offlineDb.cached_transactions.put(created);

      setSubmitBanner({
        type: "success",
        text: `Transacción registrada en PostgreSQL + S3 (${created.id.slice(0, 12)}... | SHA-256 verificado).`,
      });
      reset({
        transaction_type: values.transaction_type,
        operator_type: values.operator_type,
        operator_name: "",
        vehicle_plate: "",
        volume_liters: undefined,
        purpose: "",
        tank_final_level: Number(values.tank_final_level),
      });
      setCompressedImage(null);
      onTransactionSaved();
    } catch (err) {
      // Si es un fallo de conectividad (TypeError: Failed to fetch), encolamos en IndexedDB
      if (err instanceof TypeError) {
        await enqueueOfflineTransaction({
          idempotency_key: idempotencyKey,
          trace_id: traceId,
          created_at_iso: nowIso,
          transaction_type: values.transaction_type,
          operator_type: values.operator_type,
          operator_name: values.operator_name.trim(),
          vehicle_plate: normalizedPlate,
          volume_liters: Number(values.volume_liters),
          purpose: normalizedPurpose,
          tank_final_level: Number(values.tank_final_level),
          evidence_webp_blob: compressedImage.webpBlob,
          evidence_size_bytes: compressedImage.compressedSizeBytes,
          evidence_sha256_preview: compressedImage.sha256Hex,
        });
        setSubmitBanner({
          type: "offline",
          text: `Caída de red detectada: Transacción resguardada en IndexedDB (sync_queue) [${idempotencyKey.slice(0, 12)}...].`,
        });
        setCompressedImage(null);
        onTransactionSaved();
        return;
      }

      setSubmitBanner({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : "Error al registrar la transacción en el servidor.",
      });
    }
  };

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 shadow-lg">
      <div className="mb-4 flex items-center gap-2.5 border-b border-slate-800 pb-3">
        <Fuel className="h-5 w-5 text-amber-400" />
        <div>
          <h2 className="text-base font-bold text-slate-100">
            Registro de Movimiento de Gasoil
          </h2>
          <p className="text-xs text-slate-400">
            Validación estricta Zod • Compresión Edge WebP &lt;500KB • Idempotencia UUIDv7
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
        {/* Selección de Tipo de Transacción (CARGA / DESCARGA) */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-slate-300">
              Tipo de Operación *
            </label>
            <div className="grid grid-cols-2 gap-2">
              {(["CARGA", "DESCARGA"] as const).map((type) => (
                <button
                  key={type}
                  type="button"
                  onClick={() =>
                    setValue("transaction_type", type, { shouldValidate: true })
                  }
                  className={`flex items-center justify-center gap-1.5 rounded-lg border py-2.5 text-xs font-bold transition ${
                    watchedTransactionType === type
                      ? type === "CARGA"
                        ? "border-emerald-500 bg-emerald-500/20 text-emerald-300"
                        : "border-rose-500 bg-rose-500/20 text-rose-300"
                      : "border-slate-700 bg-slate-950 text-slate-400 hover:bg-slate-800"
                  }`}
                >
                  {type === "CARGA" ? "➕ CARGA" : "➖ DESCARGA"}
                </button>
              ))}
            </div>
            {errors.transaction_type && (
              <p className="mt-1 text-xs text-rose-400">
                {errors.transaction_type.message}
              </p>
            )}
          </div>

          {/* Selección de Rol de Operador (OPERADOR_INTERNO / CHOFER) */}
          <div>
            <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-slate-300">
              Tipo de Responsable *
            </label>
            <div className="grid grid-cols-2 gap-2">
              {(["OPERADOR_INTERNO", "CHOFER"] as const).map((opType) => (
                <button
                  key={opType}
                  type="button"
                  onClick={() =>
                    setValue("operator_type", opType, { shouldValidate: true })
                  }
                  className={`flex items-center justify-center gap-1.5 rounded-lg border py-2.5 text-xs font-bold transition ${
                    watchedOperatorType === opType
                      ? "border-amber-500 bg-amber-500/20 text-amber-300"
                      : "border-slate-700 bg-slate-950 text-slate-400 hover:bg-slate-800"
                  }`}
                >
                  {opType === "OPERADOR_INTERNO" ? (
                    <>
                      <UserCheck className="h-3.5 w-3.5" />
                      OPERADOR INTERNO
                    </>
                  ) : (
                    <>
                      <Truck className="h-3.5 w-3.5" />
                      CHOFER
                    </>
                  )}
                </button>
              ))}
            </div>
            {errors.operator_type && (
              <p className="mt-1 text-xs text-rose-400">
                {errors.operator_type.message}
              </p>
            )}
          </div>
        </div>

        {/* Nombre del Operador + Renderizado Condicional Estricto de Placa del Camión */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="operator_name"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Nombre del Operador / Chofer *
            </label>
            <input
              id="operator_name"
              type="text"
              placeholder="Ej. Roberto Gómez"
              {...register("operator_name")}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
            />
            {errors.operator_name && (
              <p className="mt-1 text-xs text-rose-400">
                {errors.operator_name.message}
              </p>
            )}
          </div>

          {/* RENDERIZADO CONDICIONAL ESTRICTO: Solo se monta en el DOM si operator_type === 'CHOFER' */}
          {watchedOperatorType === "CHOFER" && (
            <div>
              <label
                htmlFor="vehicle_plate"
                className="mb-1 block text-xs font-medium text-amber-300"
              >
                Placa del camión (Obligatorio para CHOFER) *
              </label>
              <input
                id="vehicle_plate"
                type="text"
                placeholder="Ej. A89-BC1G"
                {...register("vehicle_plate")}
                className="w-full rounded-lg border border-amber-500/50 bg-slate-950 px-3 py-2 font-mono text-sm uppercase text-slate-100 placeholder-slate-500 focus:border-amber-400 focus:outline-none"
              />
              {errors.vehicle_plate && (
                <p className="mt-1 text-xs text-rose-400">
                  {errors.vehicle_plate.message}
                </p>
              )}
            </div>
          )}
        </div>

        {/* Volumen en Litros y Lectura Física Final del Tanque */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="volume_liters"
              className="mb-1 block text-xs font-medium text-slate-300"
            >
              Volumen Trasegado (Litros) *
            </label>
            <input
              id="volume_liters"
              type="number"
              step="0.01"
              min="0.01"
              placeholder="Ej. 450.50"
              {...register("volume_liters")}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
            />
            {errors.volume_liters && (
              <p className="mt-1 text-xs text-rose-400">
                {errors.volume_liters.message}
              </p>
            )}
          </div>

          <div>
            <input type="hidden" {...register("tank_final_level")} />
            <div className="rounded-lg border border-slate-700/80 bg-slate-950 p-2.5 shadow-inner space-y-1">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-300">
                  <Calculator className="h-3.5 w-3.5 text-amber-400" />
                  Nivel Final Calculado
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                    watchedTransactionType === "CARGA"
                      ? "bg-emerald-500/15 text-emerald-400 border border-emerald-500/30"
                      : "bg-amber-500/15 text-amber-400 border border-amber-500/30"
                  }`}
                >
                  {watchedTransactionType === "CARGA" ? "+ Suma Automática" : "- Resta Automática"}
                </span>
              </div>
              <div className="flex items-baseline justify-between pt-1">
                <div className="text-[11px] font-mono text-slate-400">
                  <span>{baseLevel.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L</span>
                  <span className="mx-1 text-slate-500 font-bold">
                    {watchedTransactionType === "CARGA" ? "+" : "-"}
                  </span>
                  <span className="text-slate-200">
                    {(Number(watchedVolume) || 0).toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
                  </span>
                </div>
                <div className="font-mono text-base font-black text-slate-100">
                  {calculatedTankLevel.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* RENDERIZADO CONDICIONAL ESTRICTO: Solo se monta en el DOM si transaction_type === 'DESCARGA' */}
        {watchedTransactionType === "DESCARGA" && (
          <div>
            <label
              htmlFor="purpose"
              className="mb-1 block text-xs font-medium text-rose-300"
            >
              Motivo de uso / Unidad destino (Obligatorio para DESCARGA) *
            </label>
            <input
              id="purpose"
              type="text"
              placeholder="Ej. Abastecimiento Camión Cisterna #14 - Ruta Norte"
              {...register("purpose")}
              className="w-full rounded-lg border border-rose-500/40 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-rose-400 focus:outline-none"
            />
            {errors.purpose && (
              <p className="mt-1 text-xs text-rose-400">
                {errors.purpose.message}
              </p>
            )}
          </div>
        )}

        {/* Captura de Evidencia Fotográfica + Compresión Edge (<canvas> WebP <500KB) */}
        <div className="rounded-lg border border-dashed border-slate-700 bg-slate-950/80 p-4">
          <label
            htmlFor="evidence_photo_input"
            className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-200 cursor-pointer"
          >
            <Camera className="h-4 w-4 text-amber-400" />
            <span>
              Evidencia Fotográfica del Medidor / Tanque (Compresión Edge WebP &lt;500KB) *
            </span>
          </label>

          <input
            id="evidence_photo_input"
            type="file"
            accept="image/*"
            capture="environment"
            onChange={handlePhotoChange}
            className="block w-full text-xs text-slate-400 file:mr-3 file:rounded-lg file:border-0 file:bg-amber-500/20 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-amber-300 hover:file:bg-amber-500/30"
          />

          {compressing && (
            <div className="mt-2 flex items-center gap-2 text-xs text-amber-300">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>Procesando en &lt;canvas&gt; a formato WebP (&lt;500KB) y calculando SHA-256...</span>
            </div>
          )}

          {compressedImage && (
            <div className="mt-3 flex flex-col gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 sm:flex-row sm:items-center">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={compressedImage.previewDataUrl}
                alt="Vista previa evidencia WebP"
                className="h-20 w-20 rounded-lg object-cover border border-slate-700"
              />
              <div className="space-y-1 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-emerald-300">
                  <FileCheck2 className="h-4 w-4" />
                  <span>
                    Optimizado a WebP: {(compressedImage.compressedSizeBytes / 1024).toFixed(1)} KB{" "}
                    (Original: {(compressedImage.originalSizeBytes / 1024).toFixed(1)} KB)
                  </span>
                </div>
                <p className="font-mono text-[11px] text-slate-300">
                  Resolución: {compressedImage.width}x{compressedImage.height}px • Límite &lt;500KB cumplido
                </p>
                <p className="font-mono text-[10px] text-slate-400 break-all">
                  SHA-256: {compressedImage.sha256Hex}
                </p>
              </div>
            </div>
          )}

          {imageError && (
            <p className="mt-2 text-xs text-rose-400">{imageError}</p>
          )}
        </div>

        {/* Botón de Envío / Encolado Offline */}
        <button
          type="submit"
          disabled={isSubmitting || compressing}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-amber-500 px-4 py-3 text-sm font-bold text-slate-950 shadow-md transition hover:bg-amber-400 disabled:opacity-50"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Procesando Transacción...
            </>
          ) : isOnline ? (
            <>
              <Send className="h-4 w-4" />
              Registrar Movimiento Volumétrico
            </>
          ) : (
            <>
              <CloudOff className="h-4 w-4" />
              Guardar en Cola Offline (IndexedDB sync_queue)
            </>
          )}
        </button>

        {submitBanner && (
          <div
            className={`flex items-start gap-2 rounded-lg border p-3 text-xs ${
              submitBanner.type === "success"
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                : submitBanner.type === "offline"
                  ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                  : "border-rose-500/40 bg-rose-500/10 text-rose-200"
            }`}
          >
            <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
            <span>{submitBanner.text}</span>
          </div>
        )}
      </form>
    </section>
  );
}

