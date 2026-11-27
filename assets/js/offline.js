/**
 * Motor Offline-First, UUIDv7, Compresión Edge WebP e IndexedDB
 * Vencatalyst - Control de Combustible (cPanel Static Architecture)
 */
(function (global) {
  "use strict";

  const DB_NAME = "GasoilTelemetryOfflineDB";
  const DB_VERSION = 1;
  const STORE_SYNC_QUEUE = "sync_queue";
  const STORE_TRANSACTIONS = "cached_transactions";
  const STORE_BALANCE = "cached_balance";

  const MAX_TARGET_BYTES = 500 * 1024; // < 500 KB objetivo en borde
  const MAX_DIMENSION_PX = 1600;
  const BASE_BACKOFF_MS = 2000;
  const MAX_BACKOFF_MS = 5 * 60 * 1000;
  const MAX_RETRY_ATTEMPTS = 8;

  // =========================================================================
  // 1. Generador Monotónico UUIDv7 (RFC 9562) en Cliente
  // =========================================================================
  let _lastMs = 0;
  let _seqCounter = 0;

  function generateUUIDv7() {
    let nowMs = Date.now();
    const rand = new Uint8Array(10);
    if (global.crypto && typeof global.crypto.getRandomValues === "function") {
      global.crypto.getRandomValues(rand);
    } else {
      for (let i = 0; i < 10; i++) {
        rand[i] = Math.floor(Math.random() * 256);
      }
    }

    if (nowMs === _lastMs) {
      _seqCounter = (_seqCounter + 1) & 0x0fff;
      if (_seqCounter === 0) {
        nowMs = _lastMs + 1;
      }
    } else {
      if (nowMs < _lastMs) {
        nowMs = _lastMs;
        _seqCounter = (_seqCounter + 1) & 0x0fff;
        if (_seqCounter === 0) {
          nowMs = _lastMs + 1;
        }
      } else {
        _seqCounter = ((rand[0] << 8) | rand[1]) & 0x0fff;
      }
    }
    _lastMs = nowMs;

    const bytes = new Uint8Array(16);
    const hi16 = Math.floor(nowMs / 0x100000000);
    const lo32 = nowMs >>> 0;

    bytes[0] = (hi16 >>> 8) & 0xff;
    bytes[1] = hi16 & 0xff;
    bytes[2] = (lo32 >>> 24) & 0xff;
    bytes[3] = (lo32 >>> 16) & 0xff;
    bytes[4] = (lo32 >>> 8) & 0xff;
    bytes[5] = lo32 & 0xff;

    bytes[6] = 0x70 | ((_seqCounter >>> 8) & 0x0f);
    bytes[7] = _seqCounter & 0xff;
    bytes[8] = 0x80 | (rand[2] & 0x3f);
    for (let i = 0; i < 7; i++) {
      bytes[9 + i] = rand[3 + i];
    }

    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    return (
      hex.slice(0, 8) +
      "-" +
      hex.slice(8, 12) +
      "-" +
      hex.slice(12, 16) +
      "-" +
      hex.slice(16, 20) +
      "-" +
      hex.slice(20, 32)
    );
  }

  // =========================================================================
  // 2. Hash SHA-256 y Compresión Fotográfica WebP en el Dispositivo
  // =========================================================================
  async function computeSha256Hex(blob) {
    try {
      if (global.crypto && global.crypto.subtle && typeof blob.arrayBuffer === "function") {
        const buf = await blob.arrayBuffer();
        const hashBuf = await global.crypto.subtle.digest("SHA-256", buf);
        return Array.from(new Uint8Array(hashBuf))
          .map((b) => b.toString(16).padStart(2, "0"))
          .join("");
      }
    } catch (_) {
      // Fallback en contextos HTTP locales sin WebCrypto Subtle
    }
    return "local-edge-" + blob.size + "-" + Date.now().toString(16);
  }

  function loadImageFromFile(file) {
    return new Promise((resolve, reject) => {
      const objectUrl = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(objectUrl);
        resolve(img);
      };
      img.onerror = () => {
        URL.revokeObjectURL(objectUrl);
        reject(new Error("No se pudo decodificar la imagen seleccionada."));
      };
      img.src = objectUrl;
    });
  }

  function canvasToBlob(canvas, mimeType, quality) {
    return new Promise((resolve, reject) => {
      canvas.toBlob(
        (blob) => {
          if (blob) {
            resolve(blob);
          } else {
            reject(new Error("Fallo al comprimir imagen en el navegador."));
          }
        },
        mimeType,
        quality
      );
    });
  }

  async function compressEvidenceToWebP(file) {
    const allowed = ["image/jpeg", "image/jpg", "image/png", "image/webp"];
    const lowerType = (file.type || "").toLowerCase();
    if (lowerType && !allowed.includes(lowerType)) {
      throw new Error("Formato no soportado. Use una fotografía JPEG, PNG o WebP.");
    }
    if (file.size > 25 * 1024 * 1024) {
      throw new Error("La fotografía original supera los 25 MB. Tome una captura estándar.");
    }

    const img = await loadImageFromFile(file);
    let width = img.naturalWidth || img.width;
    let height = img.naturalHeight || img.height;

    if (width > MAX_DIMENSION_PX || height > MAX_DIMENSION_PX) {
      const ratio = Math.min(MAX_DIMENSION_PX / width, MAX_DIMENSION_PX / height);
      width = Math.max(1, Math.round(width * ratio));
      height = Math.max(1, Math.round(height * ratio));
    }

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      throw new Error("El navegador no pudo inicializar el lienzo 2D de compresión.");
    }
    ctx.drawImage(img, 0, 0, width, height);

    let quality = 0.82;
    let outputMime = "image/webp";
    let blob = await canvasToBlob(canvas, outputMime, quality);

    // En navegadores antiguos que no soporten exportar WebP, usar JPEG
    if (!blob || (blob.type && blob.type !== "image/webp")) {
      outputMime = "image/jpeg";
      blob = await canvasToBlob(canvas, outputMime, quality);
    }

    while (blob.size > MAX_TARGET_BYTES && quality > 0.42) {
      quality = Math.round((quality - 0.1) * 100) / 100;
      blob = await canvasToBlob(canvas, outputMime, quality);
    }

    const sha256Hex = await computeSha256Hex(blob);
    const ext = outputMime === "image/webp" ? "webp" : "jpg";
    const baseName = (file.name || "evidencia").replace(/\.[^/.]+$/, "").replace(/[^a-zA-Z0-9_-]/g, "_");

    return {
      blob,
      fileName: (baseName || "evidencia") + "." + ext,
      mimeType: blob.type || outputMime,
      originalBytes: file.size,
      compressedBytes: blob.size,
      width,
      height,
      sha256Hex,
    };
  }

  // =========================================================================
  // 3. Almacén Nativo IndexedDB (Cero dependencias externas)
  // =========================================================================
  let _dbPromise = null;

  function openOfflineDB() {
    if (!("indexedDB" in global)) {
      return Promise.reject(new Error("IndexedDB no disponible en este navegador."));
    }
    if (_dbPromise) {
      return _dbPromise;
    }

    _dbPromise = new Promise((resolve, reject) => {
      const req = global.indexedDB.open(DB_NAME, DB_VERSION);

      req.onupgradeneeded = (event) => {
        const db = event.target.result;
        if (!db.objectStoreNames.contains(STORE_SYNC_QUEUE)) {
          const sq = db.createObjectStore(STORE_SYNC_QUEUE, { keyPath: "idempotency_key" });
          sq.createIndex("status", "status", { unique: false });
          sq.createIndex("created_at_ms", "created_at_ms", { unique: false });
        }
        if (!db.objectStoreNames.contains(STORE_TRANSACTIONS)) {
          const txStore = db.createObjectStore(STORE_TRANSACTIONS, { keyPath: "id" });
          txStore.createIndex("timestamp", "timestamp", { unique: false });
        }
        if (!db.objectStoreNames.contains(STORE_BALANCE)) {
          db.createObjectStore(STORE_BALANCE, { keyPath: "key" });
        }
      };

      req.onsuccess = () => resolve(req.result);
      req.onerror = () => {
        _dbPromise = null;
        reject(req.error || new Error("Error al abrir IndexedDB."));
      };
    });

    return _dbPromise;
  }

  async function cacheBalanceSnapshot(balance) {
    try {
      const db = await openOfflineDB();
      await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_BALANCE, "readwrite");
        tx.objectStore(STORE_BALANCE).put({
          key: "latest_balance",
          data: balance,
          updated_at_ms: Date.now(),
        });
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    } catch (_) {
      // Silencioso en modo navegación privada restringida
    }
  }

  async function getCachedBalanceSnapshot() {
    try {
      const db = await openOfflineDB();
      return await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_BALANCE, "readonly");
        const req = tx.objectStore(STORE_BALANCE).get("latest_balance");
        req.onsuccess = () => resolve(req.result ? req.result.data : null);
        req.onerror = () => reject(req.error);
      });
    } catch (_) {
      return null;
    }
  }

  async function cacheTransactionsList(items) {
    if (!Array.isArray(items) || items.length === 0) return;
    try {
      const db = await openOfflineDB();
      await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_TRANSACTIONS, "readwrite");
        const store = tx.objectStore(STORE_TRANSACTIONS);
        for (const item of items) {
          if (item && item.id) {
            store.put(item);
          }
        }
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    } catch (_) {
      // Ignorar si almacenamiento local está bloqueado
    }
  }

  async function getCachedTransactionsList(limit) {
    try {
      const db = await openOfflineDB();
      const all = await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_TRANSACTIONS, "readonly");
        const req = tx.objectStore(STORE_TRANSACTIONS).getAll();
        req.onsuccess = () => resolve(req.result || []);
        req.onerror = () => reject(req.error);
      });
      all.sort((a, b) => String(b.timestamp || "").localeCompare(String(a.timestamp || "")));
      return all.slice(0, limit || 20);
    } catch (_) {
      return [];
    }
  }

  // =========================================================================
  // 4. Cola FIFO Offline y Sincronización con Exponential Backoff + Jitter
  // =========================================================================
  const _listeners = new Set();
  let _isDraining = false;
  let _scheduledTimer = null;

  function subscribeQueue(listener) {
    _listeners.add(listener);
    notifyListeners();
    return () => _listeners.delete(listener);
  }

  async function getAllQueueItems() {
    try {
      const db = await openOfflineDB();
      const items = await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_SYNC_QUEUE, "readonly");
        const req = tx.objectStore(STORE_SYNC_QUEUE).getAll();
        req.onsuccess = () => resolve(req.result || []);
        req.onerror = () => reject(req.error);
      });
      items.sort((a, b) => (a.created_at_ms || 0) - (b.created_at_ms || 0));
      return items;
    } catch (_) {
      return [];
    }
  }

  async function getQueueSummary() {
    const items = await getAllQueueItems();
    let pending = 0;
    let syncing = 0;
    let deadLetter = 0;
    for (const item of items) {
      if (item.status === "DEAD_LETTER") deadLetter++;
      else if (item.status === "SYNCING") syncing++;
      else pending++;
    }
    return {
      total: items.length,
      pending,
      syncing,
      deadLetter,
      isDraining: _isDraining,
      items,
    };
  }

  async function notifyListeners() {
    const summary = await getQueueSummary();
    for (const fn of _listeners) {
      try {
        fn(summary);
      } catch (_) {
        // Aislar errores de UI
      }
    }
  }

  async function putQueueItem(record) {
    const db = await openOfflineDB();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_SYNC_QUEUE, "readwrite");
      tx.objectStore(STORE_SYNC_QUEUE).put(record);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    await notifyListeners();
  }

  async function removeQueueItem(idempotencyKey) {
    const db = await openOfflineDB();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_SYNC_QUEUE, "readwrite");
      tx.objectStore(STORE_SYNC_QUEUE).delete(idempotencyKey);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    await notifyListeners();
  }

  async function enqueueOfflineTransaction(dto, photoBlob, fileName, idempotencyKey) {
    const key = idempotencyKey || generateUUIDv7();
    const now = Date.now();
    const record = {
      idempotency_key: key,
      dto: Object.assign({}, dto, {
        client_timestamp: dto.client_timestamp || new Date(now).toISOString(),
      }),
      photo_blob: photoBlob,
      file_name: fileName || "evidencia.webp",
      status: "PENDING",
      attempts: 0,
      next_retry_at_ms: now,
      last_error: null,
      created_at_ms: now,
    };
    await putQueueItem(record);

    if ("serviceWorker" in navigator && "SyncManager" in global) {
      navigator.serviceWorker.ready
        .then((reg) => reg.sync.register("fuel-sync-queue"))
        .catch(() => undefined);
    }
    return record;
  }

  function computeBackoffMs(attempts) {
    const exp = Math.min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * Math.pow(2, Math.max(0, attempts - 1)));
    const jitter = Math.floor(Math.random() * 600);
    return exp + jitter;
  }

  function isPermanentValidationError(status) {
    return status === 400 || status === 413 || status === 415 || status === 422;
  }

  async function drainSyncQueue(submitFn, onSyncedCallback) {
    if (_isDraining) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) return;
    if (!submitFn) return;

    _isDraining = true;
    if (_scheduledTimer) {
      clearTimeout(_scheduledTimer);
      _scheduledTimer = null;
    }
    await notifyListeners();

    try {
      const items = await getAllQueueItems();
      const now = Date.now();
      let earliestNextRetry = null;

      for (const item of items) {
        if (item.status === "DEAD_LETTER") continue;
        if ((item.next_retry_at_ms || 0) > now) {
          if (earliestNextRetry === null || item.next_retry_at_ms < earliestNextRetry) {
            earliestNextRetry = item.next_retry_at_ms;
          }
          continue;
        }

        item.status = "SYNCING";
        await putQueueItem(item);

        try {
          const savedTx = await submitFn(
            item.dto,
            item.photo_blob,
            item.idempotency_key,
            item.file_name
          );
          await removeQueueItem(item.idempotency_key);
          if (savedTx && savedTx.id) {
            await cacheTransactionsList([savedTx]);
          }
          if (typeof onSyncedCallback === "function") {
            onSyncedCallback(savedTx);
          }
        } catch (err) {
          const status = err && typeof err.status === "number" ? err.status : 0;
          const errMsg = (err && err.message) || "Fallo de red durante sincronización.";
          item.attempts = (item.attempts || 0) + 1;
          item.last_error = errMsg;

          if (status === 401) {
            item.status = "PENDING";
            item.next_retry_at_ms = Date.now() + 15000;
            await putQueueItem(item);
            break;
          } else if (isPermanentValidationError(status) || item.attempts >= MAX_RETRY_ATTEMPTS) {
            item.status = "DEAD_LETTER";
            await putQueueItem(item);
          } else {
            const delay = computeBackoffMs(item.attempts);
            item.status = "PENDING";
            item.next_retry_at_ms = Date.now() + delay;
            await putQueueItem(item);
            if (earliestNextRetry === null || item.next_retry_at_ms < earliestNextRetry) {
              earliestNextRetry = item.next_retry_at_ms;
            }
          }
        }
      }

      if (earliestNextRetry !== null) {
        const waitMs = Math.max(1500, earliestNextRetry - Date.now());
        _scheduledTimer = setTimeout(() => {
          drainSyncQueue(submitFn, onSyncedCallback);
        }, waitMs);
      }
    } finally {
      _isDraining = false;
      await notifyListeners();
    }
  }

  async function retryDeadLetterItem(idempotencyKey, submitFn, onSyncedCallback) {
    const items = await getAllQueueItems();
    const target = items.find((i) => i.idempotency_key === idempotencyKey);
    if (!target) return;
    target.status = "PENDING";
    target.attempts = 0;
    target.last_error = null;
    target.next_retry_at_ms = Date.now();
    await putQueueItem(target);
    await drainSyncQueue(submitFn, onSyncedCallback);
  }

  global.GasoilOffline = {
    generateUUIDv7,
    compressEvidenceToWebP,
    cacheBalanceSnapshot,
    getCachedBalanceSnapshot,
    cacheTransactionsList,
    getCachedTransactionsList,
    enqueueOfflineTransaction,
    drainSyncQueue,
    retryDeadLetterItem,
    removeQueueItem,
    getQueueSummary,
    subscribeQueue,
  };
})(window);

