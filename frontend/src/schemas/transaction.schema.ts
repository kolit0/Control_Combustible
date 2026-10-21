/**
 * Esquema estricto de validación en cliente mediante Zod (Fase 3).
 *
 * Sincronizado 1:1 con las invariantes de `FuelTransactionCreateDTO` (Pydantic v2):
 * - Si `operator_type === 'CHOFER'`, `vehicle_plate` es obligatorio.
 * - Si `transaction_type === 'DESCARGA'`, `purpose` es obligatorio.
 * - `volume_liters` > 0 y `tank_final_level` >= 0.
 */

import { z } from "zod";

const PLATE_PATTERN = /^[A-Z0-9\- ]{3,20}$/i;

export const TransactionTypeEnum = z.enum(["CARGA", "DESCARGA"], {
  required_error: "Seleccione el tipo de transacción (CARGA o DESCARGA).",
});

export const OperatorTypeEnum = z.enum(["OPERADOR_INTERNO", "CHOFER"], {
  required_error: "Seleccione el rol del operador.",
});

export const fuelTransactionFormSchema = z
  .object({
    transaction_type: TransactionTypeEnum,
    operator_type: OperatorTypeEnum,
    operator_name: z
      .string({ required_error: "El nombre del operador o chofer es obligatorio." })
      .trim()
      .min(2, "El nombre debe contener al menos 2 caracteres.")
      .max(100, "El nombre no puede exceder los 100 caracteres."),
    vehicle_plate: z
      .string()
      .trim()
      .max(20, "La placa no puede exceder los 20 caracteres.")
      .optional()
      .or(z.literal("")),
    volume_liters: z.coerce
      .number({
        required_error: "Ingrese el volumen en litros.",
        invalid_type_error: "Ingrese un número decimal válido para los litros.",
      })
      .positive("El volumen en litros debe ser estrictamente mayor a 0.")
      .max(99999999.99, "El volumen excede la capacidad máxima permitida."),
    purpose: z
      .string()
      .trim()
      .max(255, "El motivo de uso no puede exceder los 255 caracteres.")
      .optional()
      .or(z.literal("")),
    tank_final_level: z.coerce
      .number({
        required_error: "Ingrese el nivel físico final del tanque.",
        invalid_type_error: "Ingrese un número decimal válido para el nivel del tanque.",
      })
      .min(0, "El nivel final del tanque no puede ser negativo.")
      .max(99999999.99, "El nivel excede la escala máxima permitida."),
  })
  .superRefine((data, ctx) => {
    // Regla 1: Placa del camión obligatoria si el rol es CHOFER
    if (data.operator_type === "CHOFER") {
      const normalizedPlate = (data.vehicle_plate ?? "").trim().toUpperCase();
      if (!normalizedPlate) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["vehicle_plate"],
          message: "La placa del camión es obligatoria cuando el operador es CHOFER.",
        });
      } else if (!PLATE_PATTERN.test(normalizedPlate)) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["vehicle_plate"],
          message: "Formato de placa inválido (3 a 20 caracteres alfanuméricos o guiones).",
        });
      }
    }

    // Regla 2: Motivo de uso obligatorio si la acción es DESCARGA
    if (data.transaction_type === "DESCARGA") {
      const cleanedPurpose = (data.purpose ?? "").trim();
      if (cleanedPurpose.length < 3) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          path: ["purpose"],
          message:
            "El motivo de uso es obligatorio (mínimo 3 caracteres) para toda operación de DESCARGA.",
        });
      }
    }
  });

export type FuelTransactionFormValues = z.infer<typeof fuelTransactionFormSchema>;
