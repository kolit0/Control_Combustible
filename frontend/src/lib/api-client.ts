/**
 * Cliente HTTP Corporativo con propagación de Trace ID, Idempotency-Key y Silent Refresh.
 *
 * - Sin almacenamiento de tokens en `localStorage` o `sessionStorage`.
 * - Todas las llamadas usan `credentials: "include"` para enviar las cookies `HttpOnly`.
 * - Ante un HTTP 401 por expiración del Access Token, invoca automáticamente
 *   `POST /api/v1/auth/refresh` y reintenta la operación de forma transparente.
 */

import { generateUuidV7 } from "@/lib/uuid7";
import type {
  CursorPaginatedTransactionsDTO,
  FuelTransactionDTO,
  OperatorAccountListItemDTO,
  OperatorCreateRequestDTO,
  OperatorProfileDTO,
  OperatorType,
  OperatorUpdateRequestDTO,
  TransactionType,
  VolumetricBalanceDTO,
} from "@/types/fuel";

function getApiBaseUrl(): string {
  if (process.env.NEXT_PUBLIC_API_BASE_URL) {
    return process.env.NEXT_PUBLIC_API_BASE_URL;
  }
  if (typeof window !== "undefined") {
    return `${window.location.protocol}//${window.location.hostname}:8000/api/v1`;
  }
  return "http://localhost:8000/api/v1";
}

export class ApiClientError extends Error {
  public readonly statusCode: number;
  public readonly code: string;
  public readonly traceId: string;

  constructor(
    message: string,
    statusCode: number,
    code = "API_ERROR",
    traceId = ""
  ) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
    this.code = code;
    this.traceId = traceId;
  }
}

let silentRefreshPromise: Promise<boolean> | null = null;

/**
 * Ejecuta el protocolo de Silent Refresh contra `/api/v1/auth/refresh` usando la cookie HttpOnly.
 */
export async function triggerSilentRefresh(): Promise<boolean> {
  if (silentRefreshPromise) {
    return silentRefreshPromise;
  }

  silentRefreshPromise = (async () => {
    try {
      const traceId = generateUuidV7();
      const response = await fetch(`${getApiBaseUrl()}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: {
          Accept: "application/json",
          "X-Trace-ID": traceId,
        },
      });
      return response.ok;
    } catch {
      return false;
    } finally {
      silentRefreshPromise = null;
    }
  })();

  return silentRefreshPromise;
}

/**
 * Wrapper de `fetch` con inyección de `X-Trace-ID`, cookies HttpOnly y Silent Refresh.
 */
async function fetchWithZeroTrust(
  endpoint: string,
  options: RequestInit = {},
  allowSilentRefresh = true
): Promise<Response> {
  const traceId =
    (options.headers as Record<string, string> | undefined)?.["X-Trace-ID"] ??
    generateUuidV7();

  const headers = new Headers(options.headers);
  headers.set("X-Trace-ID", traceId);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }

  const response = await fetch(`${getApiBaseUrl()}${endpoint}`, {
    ...options,
    credentials: "include",
    headers,
  });

  if (
    response.status === 401 &&
    allowSilentRefresh &&
    !endpoint.startsWith("/auth/login") &&
    !endpoint.startsWith("/auth/refresh")
  ) {
    const refreshed = await triggerSilentRefresh();
    if (refreshed) {
      return fetchWithZeroTrust(endpoint, options, false);
    }
  }

  return response;
}

async function parseJsonOrThrow<T>(response: Response): Promise<T> {
  const traceId = response.headers.get("X-Trace-ID") ?? "";
  if (!response.ok) {
    let errorMessage = `Error HTTP ${response.status}`;
    let errorCode = "HTTP_ERROR";
    try {
      const errorJson = await response.json();
      const detail = errorJson?.detail ?? errorJson;
      errorMessage = detail?.message ?? errorMessage;
      errorCode = detail?.code ?? errorCode;
    } catch {
      // Cuerpo no JSON
    }
    throw new ApiClientError(errorMessage, response.status, errorCode, traceId);
  }
  return (await response.json()) as T;
}

export interface SubmitTransactionMultipartInput {
  idempotency_key: string;
  trace_id: string;
  transaction_type: TransactionType;
  operator_type: OperatorType;
  operator_name: string;
  vehicle_plate: string | null;
  volume_liters: number;
  purpose: string | null;
  tank_final_level?: number | null;
  client_timestamp: string;
  evidence_webp_blob: Blob;
}

/**
 * Envía una transacción `multipart/form-data` con `X-Idempotency-Key` y `X-Trace-ID`.
 * El nivel final del tanque es calculado automáticamente en el servidor (suma o resta).
 */
export async function submitFuelTransactionMultipart(
  input: SubmitTransactionMultipartInput
): Promise<FuelTransactionDTO> {
  const formData = new FormData();

  const structuredPayload = {
    transaction_type: input.transaction_type,
    operator_type: input.operator_type,
    operator_name: input.operator_name,
    vehicle_plate: input.vehicle_plate,
    volume_liters: input.volume_liters,
    purpose: input.purpose,
    tank_final_level: null,
    idempotency_key: input.idempotency_key,
    client_timestamp: input.client_timestamp,
  };

  formData.append("payload", JSON.stringify(structuredPayload));
  formData.append(
    "evidence_photo",
    input.evidence_webp_blob,
    `${input.idempotency_key}.webp`
  );

  const response = await fetchWithZeroTrust("/transactions", {
    method: "POST",
    headers: {
      "X-Idempotency-Key": input.idempotency_key,
      "X-Trace-ID": input.trace_id,
    },
    body: formData,
  });

  return parseJsonOrThrow<FuelTransactionDTO>(response);
}

export interface ListTransactionsQueryParams {
  cursor?: string | null;
  limit?: number;
  date_from?: string;
  date_to?: string;
  transaction_type?: TransactionType | "";
  operator_type?: OperatorType | "";
  operator_name?: string;
}

/**
 * Obtiene el historial paginado por cursor (`GET /api/v1/transactions`).
 */
export async function fetchCursorPaginatedTransactions(
  params: ListTransactionsQueryParams = {}
): Promise<CursorPaginatedTransactionsDTO> {
  const searchParams = new URLSearchParams();
  if (params.cursor) searchParams.set("cursor", params.cursor);
  if (params.limit) searchParams.set("limit", String(params.limit));
  if (params.date_from) searchParams.set("date_from", params.date_from);
  if (params.date_to) searchParams.set("date_to", params.date_to);
  if (params.transaction_type) {
    searchParams.set("transaction_type", params.transaction_type);
  }
  if (params.operator_type) {
    searchParams.set("operator_type", params.operator_type);
  }
  if (params.operator_name?.trim()) {
    searchParams.set("operator_name", params.operator_name.trim());
  }

  const queryString = searchParams.toString();
  const endpoint = queryString ? `/transactions?${queryString}` : "/transactions";
  const response = await fetchWithZeroTrust(endpoint, { method: "GET" });
  return parseJsonOrThrow<CursorPaginatedTransactionsDTO>(response);
}

/**
 * Obtiene el balance volumétrico en tiempo real (`GET /api/v1/analytics/balance`).
 */
export async function fetchRealtimeVolumetricBalance(): Promise<VolumetricBalanceDTO> {
  const response = await fetchWithZeroTrust("/analytics/balance", {
    method: "GET",
  });
  return parseJsonOrThrow<VolumetricBalanceDTO>(response);
}

/**
 * Inicia sesión con emisión de JWT RS256 en cookies HttpOnly.
 */
export async function loginOperatorSession(
  username: string,
  password: string
): Promise<OperatorProfileDTO> {
  const response = await fetchWithZeroTrust(
    "/auth/login",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    },
    false
  );
  return parseJsonOrThrow<OperatorProfileDTO>(response);
}

/**
 * Obtiene el perfil del operador autenticado si existe cookie HttpOnly válida.
 */
export async function fetchAuthenticatedOperator(): Promise<OperatorProfileDTO | null> {
  try {
    const response = await fetchWithZeroTrust("/auth/me", { method: "GET" });
    if (!response.ok) return null;
    return (await response.json()) as OperatorProfileDTO;
  } catch {
    return null;
  }
}

/**
 * Cierra la sesión destruyendo las cookies HttpOnly.
 */
export async function logoutOperatorSession(): Promise<void> {
  await fetchWithZeroTrust("/auth/logout", { method: "POST" }, false);
}

/**
 * [ADMIN] Obtiene la lista completa de operadores y choferes registrados.
 */
export async function fetchAdminOperators(): Promise<OperatorAccountListItemDTO[]> {
  const response = await fetchWithZeroTrust("/admin/operators", { method: "GET" });
  return parseJsonOrThrow<OperatorAccountListItemDTO[]>(response);
}

/**
 * [ADMIN] Registra un nuevo operador o chofer para acceso Web y CLI.
 */
export async function createAdminOperator(
  payload: OperatorCreateRequestDTO
): Promise<OperatorAccountListItemDTO> {
  const response = await fetchWithZeroTrust("/admin/operators", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<OperatorAccountListItemDTO>(response);
}

/**
 * [ADMIN] Actualiza nombre, rol o contraseña de un usuario.
 */
export async function updateAdminOperator(
  operatorId: string,
  payload: OperatorUpdateRequestDTO
): Promise<OperatorAccountListItemDTO> {
  const response = await fetchWithZeroTrust(`/admin/operators/${operatorId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<OperatorAccountListItemDTO>(response);
}

/**
 * [ADMIN] Elimina la cuenta de un usuario.
 */
export async function deleteAdminOperator(operatorId: string): Promise<void> {
  const response = await fetchWithZeroTrust(`/admin/operators/${operatorId}`, {
    method: "DELETE",
  });
  if (!response.ok) {
    await parseJsonOrThrow(response);
  }
}

/**
 * [ADMIN] Activa o desactiva la cuenta de un operador / chofer.
 */
export async function toggleAdminOperatorStatus(
  operatorId: string
): Promise<OperatorAccountListItemDTO> {
  const response = await fetchWithZeroTrust(
    `/admin/operators/${operatorId}/toggle-active`,
    { method: "PATCH" }
  );
  return parseJsonOrThrow<OperatorAccountListItemDTO>(response);
}

/**
 * [ADMIN] Obtiene el registro global de transacciones con evidencias completas.
 */
export async function fetchAdminAllTransactions(
  limit = 200
): Promise<FuelTransactionDTO[]> {
  const response = await fetchWithZeroTrust(
    `/admin/transactions/all?limit=${limit}`,
    { method: "GET" }
  );
  return parseJsonOrThrow<FuelTransactionDTO[]>(response);
}

/**
 * Resuelve la URL de la evidencia fotográfica hacia el endpoint del backend (`/api/v1/evidence/...`)
 * garantizando visualización confiable tanto en local como en Docker.
 */
export function resolveEvidenceUrl(url: string | null | undefined): string {
  if (!url) return "";
  const apiBase = getApiBaseUrl();

  if (url.includes("/gasoil-evidence-bucket/")) {
    const objectKey = url.split("/gasoil-evidence-bucket/")[1];
    return `${apiBase}/evidence/${objectKey}`;
  }

  if (url.includes("/evidence/")) {
    const objectKey = url.split("/evidence/")[1];
    return `${apiBase}/evidence/${objectKey}`;
  }

  if (url.startsWith("/api/v1/")) {
    const baseHost = apiBase.replace("/api/v1", "");
    return `${baseHost}${url}`;
  }

  return url;
}
