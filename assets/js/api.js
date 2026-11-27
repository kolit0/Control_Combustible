/**
 * Cliente HTTP Corporativo Vencatalyst - Control de Combustible
 * - Rutas relativas por defecto (`/api/v1`) para despliegue limpio en cPanel sin CORS.
 * - Cookies HttpOnly (`credentials: 'include'`) + refresco silencioso en vuelo único ante HTTP 401.
 * - Subrutas POST compatibles con firewalls ModSecurity de cPanel para acciones administrativas.
 */
(function (global) {
  "use strict";

  const API_BASE = (global.__GASOIL_API_BASE__ || "/api/v1").replace(/\/+$/, "");

  class ApiClientError extends Error {
    constructor(status, code, message, traceId, details) {
      super(message || "Error inesperado en la comunicación con el servidor.");
      this.name = "ApiClientError";
      this.status = status || 0;
      this.code = code || "NETWORK_ERROR";
      this.traceId = traceId || null;
      this.details = details || null;
    }
  }

  let _refreshInFlight = null;

  async function trySilentTokenRefresh() {
    if (_refreshInFlight) {
      return _refreshInFlight;
    }
    _refreshInFlight = (async () => {
      try {
        const res = await fetch(API_BASE + "/auth/refresh", {
          method: "POST",
          credentials: "include",
          headers: {
            Accept: "application/json",
            "X-Trace-ID": global.GasoilOffline
              ? global.GasoilOffline.generateUUIDv7()
              : String(Date.now()),
          },
        });
        return res.ok;
      } catch (_) {
        return false;
      } finally {
        _refreshInFlight = null;
      }
    })();
    return _refreshInFlight;
  }

  function extractErrorInfo(status, data, fallbackTraceId) {
    if (data && typeof data === "object") {
      const det = data.detail && typeof data.detail === "object" ? data.detail : null;
      const code = String(data.code || (det && det.code) || "HTTP_" + status);
      let msg =
        data.message ||
        (det && det.message) ||
        (typeof data.detail === "string" ? data.detail : "") ||
        "Error HTTP " + status;
      const traceId = data.trace_id || (det && det.trace_id) || fallbackTraceId || null;
      const details = data.details || (det && det.details) || null;
      return { code, message: String(msg), traceId, details };
    }
    return {
      code: "HTTP_" + status,
      message: "El servidor respondió con estado HTTP " + status + ".",
      traceId: fallbackTraceId || null,
      details: null,
    };
  }

  async function apiRequest(endpoint, options) {
    const opts = Object.assign({ method: "GET" }, options || {});
    const isRetryAfterRefresh = Boolean(opts._retried);
    delete opts._retried;

    const traceId = global.GasoilOffline
      ? global.GasoilOffline.generateUUIDv7()
      : "trace-" + Date.now();

    const headers = new Headers(opts.headers || {});
    if (!headers.has("Accept")) {
      headers.set("Accept", "application/json");
    }
    if (!headers.has("X-Trace-ID")) {
      headers.set("X-Trace-ID", traceId);
    }

    const body = opts.body;
    if (
      body &&
      typeof body === "string" &&
      !headers.has("Content-Type")
    ) {
      headers.set("Content-Type", "application/json");
    }

    const url = endpoint.startsWith("http")
      ? endpoint
      : API_BASE + (endpoint.startsWith("/") ? endpoint : "/" + endpoint);

    let response;
    try {
      response = await fetch(url, {
        method: opts.method,
        headers,
        body,
        credentials: "include",
        cache: "no-store",
      });
    } catch (networkErr) {
      throw new ApiClientError(
        0,
        "NETWORK_OFFLINE",
        "Sin conexión con el servidor. Verifique su red o continúe en modo Offline.",
        traceId,
        String(networkErr)
      );
    }

    const isAuthEndpoint =
      endpoint.indexOf("/auth/login") !== -1 ||
      endpoint.indexOf("/auth/refresh") !== -1 ||
      endpoint.indexOf("/auth/logout") !== -1;

    if (response.status === 401 && !isAuthEndpoint && !isRetryAfterRefresh) {
      const refreshed = await trySilentTokenRefresh();
      if (refreshed) {
        return apiRequest(
          endpoint,
          Object.assign({}, options || {}, { _retried: true })
        );
      }
    }

    if (response.status === 204) {
      return null;
    }

    const respTrace = response.headers.get("X-Trace-ID") || traceId;
    const ctype = (response.headers.get("Content-Type") || "").toLowerCase();
    let parsed = null;

    if (ctype.indexOf("application/json") !== -1) {
      try {
        parsed = await response.json();
      } catch (_) {
        parsed = null;
      }
    } else {
      const rawText = await response.text().catch(() => "");
      try {
        parsed = rawText ? JSON.parse(rawText) : null;
      } catch (_) {
        parsed = rawText ? { message: rawText.slice(0, 240) } : null;
      }
    }

    if (!response.ok) {
      const info = extractErrorInfo(response.status, parsed, respTrace);
      throw new ApiClientError(
        response.status,
        info.code,
        info.message,
        info.traceId,
        info.details
      );
    }

    return parsed;
  }

  // =========================================================================
  // Autenticación
  // =========================================================================
  async function loginOperator(username, password) {
    return apiRequest("/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: String(username || "").trim(),
        password: String(password || ""),
      }),
    });
  }

  async function getCurrentOperator() {
    return apiRequest("/auth/me", { method: "GET" });
  }

  async function logoutOperator() {
    return apiRequest("/auth/logout", { method: "POST" });
  }

  // =========================================================================
  // Analítica Volumétrica y Transacciones
  // =========================================================================
  async function fetchVolumetricBalance() {
    try {
      const data = await apiRequest("/analytics/balance", { method: "GET" });
      if (data && global.GasoilOffline) {
        await global.GasoilOffline.cacheBalanceSnapshot(data);
      }
      return { data, fromCache: false };
    } catch (err) {
      if (err && err.status === 0 && global.GasoilOffline) {
        const cached = await global.GasoilOffline.getCachedBalanceSnapshot();
        if (cached) {
          return { data: cached, fromCache: true };
        }
      }
      throw err;
    }
  }

  async function fetchTransactions(params) {
    const p = params || {};
    const qs = new URLSearchParams();
    qs.set("limit", String(p.limit || 15));
    if (p.cursor) qs.set("cursor", String(p.cursor));
    if (p.transaction_type) qs.set("transaction_type", String(p.transaction_type));
    if (p.operator_type) qs.set("operator_type", String(p.operator_type));
    if (p.operator_name) qs.set("operator_name", String(p.operator_name));
    if (p.tank_id) qs.set("tank_id", String(p.tank_id));
    if (p.date_from) qs.set("date_from", String(p.date_from));
    if (p.date_to) qs.set("date_to", String(p.date_to));

    try {
      const page = await apiRequest("/transactions?" + qs.toString(), {
        method: "GET",
      });
      if (page && Array.isArray(page.items) && !p.cursor && global.GasoilOffline) {
        await global.GasoilOffline.cacheTransactionsList(page.items);
      }
      return Object.assign({}, page, { fromCache: false });
    } catch (err) {
      if (err && err.status === 0 && !p.cursor && global.GasoilOffline) {
        const cachedItems = await global.GasoilOffline.getCachedTransactionsList(
          p.limit || 15
        );
        return {
          items: cachedItems,
          next_cursor: null,
          has_more: false,
          limit: p.limit || 15,
          fromCache: true,
        };
      }
      throw err;
    }
  }

  async function submitTransaction(dto, photoBlob, idempotencyKey, fileName) {
    const key =
      idempotencyKey ||
      (global.GasoilOffline
        ? global.GasoilOffline.generateUUIDv7()
        : String(Date.now()));

    const formData = new FormData();
    formData.append("payload", JSON.stringify(dto));
    formData.append(
      "evidence_photo",
      photoBlob,
      fileName || "evidencia.webp"
    );

    return apiRequest("/transactions", {
      method: "POST",
      headers: {
        "X-Idempotency-Key": key,
      },
      body: formData,
    });
  }

  function resolveEvidenceUrl(rawUrl) {
    const val = String(rawUrl || "").trim();
    if (!val) return "";
    if (
      val.startsWith("http://") ||
      val.startsWith("https://") ||
      val.startsWith("data:") ||
      val.startsWith("blob:")
    ) {
      return val;
    }
    if (val.startsWith("/media/") || val.startsWith("/api/")) {
      return val;
    }
    return API_BASE + "/transactions/evidence/" + val.replace(/^\/+/, "");
  }

  // =========================================================================
  // Administración Corporativa RBAC (Subrutas POST compatibles con ModSecurity)
  // =========================================================================
  async function adminListOperators() {
    return apiRequest("/admin/operators", { method: "GET" });
  }

  async function adminCreateOperator(payload) {
    return apiRequest("/admin/operators", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  async function adminUpdateOperator(operatorId, payload) {
    return apiRequest(
      "/admin/operators/" + encodeURIComponent(operatorId) + "/update",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  }

  async function adminToggleOperator(operatorId) {
    return apiRequest(
      "/admin/operators/" + encodeURIComponent(operatorId) + "/toggle-active",
      {
        method: "POST",
        body: JSON.stringify({}),
      }
    );
  }

  async function adminDeleteOperator(operatorId) {
    return apiRequest(
      "/admin/operators/" + encodeURIComponent(operatorId) + "/delete",
      {
        method: "POST",
        body: JSON.stringify({}),
      }
    );
  }

  async function adminListAllTransactions(limit) {
    const q = limit ? "?limit=" + encodeURIComponent(String(limit)) : "";
    return apiRequest("/admin/transactions/all" + q, { method: "GET" });
  }

  global.GasoilAPI = {
    ApiClientError,
    apiRequest,
    loginOperator,
    getCurrentOperator,
    logoutOperator,
    fetchVolumetricBalance,
    fetchTransactions,
    submitTransaction,
    resolveEvidenceUrl,
    adminListOperators,
    adminCreateOperator,
    adminUpdateOperator,
    adminToggleOperator,
    adminDeleteOperator,
    adminListAllTransactions,
  };
})(window);

