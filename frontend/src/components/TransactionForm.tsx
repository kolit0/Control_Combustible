"use client";

/**
 * Formulario Corporativo Vencatalyst de Registro de Movimientos de Gasoil.
 *
 * Características:
 * 1. El operario o chofer NO ingresa la cantidad final en el tanque; el sistema
 *    realiza la suma (CARGA) o resta (DESCARGA) automáticamente.
 * 2. Campos dinámicos según rol (Placa obligatoria para CHOFER) y operación
 *    (Motivo/Destino obligatorio para DESCARGA).
 * 3. Captura y optimización automática de fotografía de respaldo.
 */

import React, { useEffect, useRef, useState } from "react";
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
  const fileInputRef = useRef<HTMLInputElement | null>(null);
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
      operator_name: defaultOperatorName ?? "",
      vehicle_plate: "",
      volume_liters: undefined,
      purpose: "",
      tank_final_level: 0,
    },
  });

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

  // Cálculo automático de vista previa: Suma en CARGA, Resta en DESCARGA
  const calculatedTankLevel = React.useMemo(() => {
    const vol = Number(watchedVolume) || 0;
    if (watchedTransactionType === "CARGA") {
      return Number((baseLevel + vol).toFixed(2));
    } else {
      return Number(Math.max(0, baseLevel - vol).toFixed(2));
    }
  }, [baseLevel, watchedVolume, watchedTransactionType]);

  useEffect(() => {
    setValue("tank_final_level", calculatedTankLevel, { shouldValidate: false });
  }, [calculatedTankLevel, setValue]);

  useEffect(() => {
    if (watchedOperatorType !== "CHOFER") {
      setValue("vehicle_plate", "", { shouldValidate: false });
    }
  }, [watchedOperatorType, setValue]);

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
          : "No se pudo procesar la fotografía de respaldo."
      );
    } finally {
      setCompressing(false);
    }
  };

  const resetFormKeepOperator = (
    txType: "CARGA" | "DESCARGA",
    opType: "OPERADOR_INTERNO" | "CHOFER"
  ) => {
    reset({
      transaction_type: txType,
      operator_type: opType,
      operator_name: defaultOperatorName ?? "",
      vehicle_plate: "",
      volume_liters: undefined,
      purpose: "",
      tank_final_level: calculatedTankLevel,
    });
    setCompressedImage(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const onSubmit = async (values: FuelTransactionFormValues) => {
    setSubmitBanner(null);

    if (!compressedImage) {
      setImageError(
        "Debe adjuntar o capturar una fotografía de respaldo del medidor o unidad."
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

    if (!isOnline) {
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
        tank_final_level: null,
        evidence_webp_blob: compressedImage.webpBlob,
        evidence_size_bytes: compressedImage.compressedSizeBytes,
        evidence_sha256_preview: compressedImage.sha256Hex,
      });

      setSubmitBanner({
        type: "offline",
        text: "Operación guardada localmente sin conexión. Se enviará automáticamente al restablecer la red.",
      });
      resetFormKeepOperator(values.transaction_type, values.operator_type);
      onTransactionSaved();
      return;
    }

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
        tank_final_level: null,
        client_timestamp: nowIso,
        evidence_webp_blob: compressedImage.webpBlob,
      });

      await offlineDb.cached_transactions.put(created);

      setSubmitBanner({
        type: "success",
        text: `Movimiento registrado correctamente. Nuevo nivel del tanque: ${created.tank_final_level.toLocaleString("es-ES", { minimumFractionDigits: 2 })} L.`,
      });
      resetFormKeepOperator(values.transaction_type, values.operator_type);
      onTransactionSaved();
    } catch (err) {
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
          tank_final_level: null,
          evidence_webp_blob: compressedImage.webpBlob,
          evidence_size_bytes: compressedImage.compressedSizeBytes,
          evidence_sha256_preview: compressedImage.sha256Hex,
        });
        setSubmitBanner({
          type: "offline",
          text: "Pérdida de conexión detectada: el registro fue almacenado de forma segura y se sincronizará automáticamente.",
        });
        resetFormKeepOperator(values.transaction_type, values.operator_type);
        onTransactionSaved();
        return;
      }

      setSubmitBanner({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : "Error al registrar el movimiento en el servidor.",
      });
    }
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-5 flex items-center gap-2.5 border-b border-slate-100 pb-3.5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#E31B23]/10 text-[#E31B23]">
          <Fuel className="h-4 w-4" />
        </div>
        <div>
          <h2 className="text-base font-bold text-slate-900">
            Registrar Ingreso o Retiro de Gasoil
          </h2>
          <p className="text-xs text-slate-500">
            Complete los datos de la operación y adjunte la fotografía de respaldo
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
        {/* Selección de Tipo de Operación y Rol */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1.5 block text-xs font-bold uppercase tracking-wider text-slate-600">
              Tipo de Movimiento *
            </label>
            <div className="grid grid-cols-2 gap-2">
              {(["CARGA", "DESCARGA"] as const).map((type) => (
                <button
                  key={type}
                  type="button"
                  onClick={() =>
                    setValue("transaction_type", type, { shouldValidate: true })
                  }
                  className={`flex items-center justify-center gap-1.5 rounded-xl border py-2.5 text-xs font-bold transition ${
                    watchedTransactionType === type
                      ? type === "CARGA"
                        ? "border-emerald-600 bg-emerald-600 text-white shadow-sm"
                        : "border-[#E31B23] bg-[#E31B23] text-white shadow-sm"
                      : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {type === "CARGA" ? "➕ INGRESO (CARGA)" : "➖ RETIRO (DESCARGA)"}
                </button>
              ))}
            </div>
            {errors.transaction_type && (
              <p className="mt-1 text-xs text-red-600">
                {errors.transaction_type.message}
              </p>
            )}
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-bold uppercase tracking-wider text-slate-600">
              Cargo del Responsable *
            </label>
            <div className="grid grid-cols-2 gap-2">
              {(["OPERADOR_INTERNO", "CHOFER"] as const).map((opType) => (
                <button
                  key={opType}
                  type="button"
                  onClick={() =>
                    setValue("operator_type", opType, { shouldValidate: true })
                  }
                  className={`flex items-center justify-center gap-1.5 rounded-xl border py-2.5 text-xs font-bold transition ${
                    watchedOperatorType === opType
                      ? "border-slate-900 bg-slate-900 text-white shadow-sm"
                      : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {opType === "OPERADOR_INTERNO" ? (
                    <>
                      <UserCheck className="h-3.5 w-3.5" />
                      OPERADOR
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
              <p className="mt-1 text-xs text-red-600">
                {errors.operator_type.message}
              </p>
            )}
          </div>
        </div>

        {/* Nombre del Operador y Placa (Condicional) */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="operator_name"
              className="mb-1 block text-xs font-semibold text-slate-700"
            >
              Nombre del Responsable *
            </label>
            <input
              id="operator_name"
              type="text"
              placeholder="Ej. Roberto Gómez"
              {...register("operator_name")}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-[#E31B23] focus:bg-white focus:outline-none"
            />
            {errors.operator_name && (
              <p className="mt-1 text-xs text-red-600">
                {errors.operator_name.message}
              </p>
            )}
          </div>

          {watchedOperatorType === "CHOFER" && (
            <div>
              <label
                htmlFor="vehicle_plate"
                className="mb-1 block text-xs font-semibold text-slate-700"
              >
                Placa del Vehículo / Unidad *
              </label>
              <input
                id="vehicle_plate"
                type="text"
                placeholder="Ej. A89-BC1G"
                {...register("vehicle_plate")}
                className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 font-mono text-sm uppercase text-slate-900 placeholder-slate-400 focus:border-[#E31B23] focus:bg-white focus:outline-none"
              />
              {errors.vehicle_plate && (
                <p className="mt-1 text-xs text-red-600">
                  {errors.vehicle_plate.message}
                </p>
              )}
            </div>
          )}
        </div>

        {/* Cantidad en Litros + Cálculo Automático de Tanque */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="volume_liters"
              className="mb-1 block text-xs font-semibold text-slate-700"
            >
              Cantidad de Gasoil (Litros) *
            </label>
            <input
              id="volume_liters"
              type="number"
              step="0.01"
              min="0.01"
              placeholder="Ej. 450.50"
              {...register("volume_liters")}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 font-mono text-sm text-slate-900 placeholder-slate-400 focus:border-[#E31B23] focus:bg-white focus:outline-none"
            />
            {errors.volume_liters && (
              <p className="mt-1 text-xs text-red-600">
                {errors.volume_liters.message}
              </p>
            )}
          </div>

          <div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-1">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-600">
                  <Calculator className="h-3.5 w-3.5 text-[#E31B23]" />
                  Cálculo Automático en Tanque
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                    watchedTransactionType === "CARGA"
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-red-100 text-red-800"
                  }`}
                >
                  {watchedTransactionType === "CARGA"
                    ? "+ Suma Automática"
                    : "- Resta Automática"}
                </span>
              </div>
              <div className="flex items-baseline justify-between pt-1">
                <div className="text-[11px] text-slate-500">
                  <span>
                    {baseLevel.toLocaleString("es-ES", {
                      minimumFractionDigits: 2,
                    })}{" "}
                    L
                  </span>
                  <span className="mx-1 font-bold text-slate-700">
                    {watchedTransactionType === "CARGA" ? "+" : "-"}
                  </span>
                  <span className="font-semibold text-slate-700">
                    {(Number(watchedVolume) || 0).toLocaleString("es-ES", {
                      minimumFractionDigits: 2,
                    })}{" "}
                    L
                  </span>
                </div>
                <div className="text-base font-bold text-slate-900">
                  {calculatedTankLevel.toLocaleString("es-ES", {
                    minimumFractionDigits: 2,
                  })}{" "}
                  L
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Motivo / Destino (Condicional en DESCARGA) */}
        {watchedTransactionType === "DESCARGA" && (
          <div>
            <label
              htmlFor="purpose"
              className="mb-1 block text-xs font-semibold text-slate-700"
            >
              Motivo del Retiro / Unidad Destino *
            </label>
            <input
              id="purpose"
              type="text"
              placeholder="Ej. Abastecimiento Camión Cisterna #14 - Ruta Centro"
              {...register("purpose")}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-[#E31B23] focus:bg-white focus:outline-none"
            />
            {errors.purpose && (
              <p className="mt-1 text-xs text-red-600">
                {errors.purpose.message}
              </p>
            )}
          </div>
        )}

        {/* Fotografía de Evidencia */}
        <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4">
          <label
            htmlFor="evidence_photo_input"
            className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <Camera className="h-4 w-4 text-[#E31B23]" />
            <span>Fotografía de Respaldo (Medidor / Unidad) *</span>
          </label>

          <input
            ref={fileInputRef}
            id="evidence_photo_input"
            type="file"
            accept="image/*"
            capture="environment"
            onChange={handlePhotoChange}
            className="block w-full text-xs text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-[#E31B23]/10 file:px-3.5 file:py-2 file:text-xs file:font-semibold file:text-[#E31B23] hover:file:bg-[#E31B23]/20"
          />

          {compressing && (
            <div className="mt-2 flex items-center gap-2 text-xs text-slate-600">
              <Loader2 className="h-4 w-4 animate-spin text-[#E31B23]" />
              <span>Procesando y optimizando fotografía...</span>
            </div>
          )}

          {compressedImage && (
            <div className="mt-3 flex flex-col gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3 sm:flex-row sm:items-center">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={compressedImage.previewDataUrl}
                alt="Vista previa de respaldo"
                className="h-20 w-20 rounded-lg object-cover border border-slate-200 bg-white"
              />
              <div className="space-y-1 text-xs">
                <div className="flex items-center gap-1.5 font-bold text-emerald-800">
                  <FileCheck2 className="h-4 w-4 text-emerald-600" />
                  <span>
                    Fotografía lista ({(compressedImage.compressedSizeBytes / 1024).toFixed(1)} KB)
                  </span>
                </div>
                <p className="text-[11px] text-slate-600">
                  Dimensiones: {compressedImage.width}x{compressedImage.height} px
                </p>
              </div>
            </div>
          )}

          {imageError && (
            <p className="mt-2 text-xs font-medium text-red-600">{imageError}</p>
          )}
        </div>

        {/* Botón de Registro */}
        <button
          type="submit"
          disabled={isSubmitting || compressing}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#E31B23] px-4 py-3 text-sm font-bold text-white shadow-md shadow-[#E31B23]/20 transition hover:bg-[#c8102e] disabled:opacity-50"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Registrando Operación...
            </>
          ) : isOnline ? (
            <>
              <Send className="h-4 w-4" />
              Registrar Movimiento
            </>
          ) : (
            <>
              <CloudOff className="h-4 w-4" />
              Guardar Operación (Sin Conexión)
            </>
          )}
        </button>

        {submitBanner && (
          <div
            className={`flex items-start gap-2 rounded-xl border p-3.5 text-xs font-medium ${
              submitBanner.type === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : submitBanner.type === "offline"
                  ? "border-amber-200 bg-amber-50 text-amber-800"
                  : "border-red-200 bg-red-50 text-red-800"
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
